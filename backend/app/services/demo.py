from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import hash_password, verify_password
from app.models.entities import (
    ActionExecution,
    AgentTask,
    AgentTaskEvent,
    Approval,
    AuditLog,
    Integration,
    Lead,
    OAuthState,
    Organization,
    OrganizationMember,
    Recommendation,
    User,
)
from app.schemas.organizations import DemoResetResult
from app.services import audit
from app.services import integration as integration_service


def ensure_demo_account(db: Session) -> User:
    """Idempotently provision the shared demo owner and seeded mock workspace.

    Used at startup when DEMO_AUTO_SEED=true so a live demo stays testable even
    after a fresh database is provisioned. Existing workspace activity is kept
    unless the workspace has no integrations yet.
    """
    email = settings.demo_user_email.lower().strip()
    user = db.scalar(select(User).where(User.email == email))

    if user is None:
        organization = Organization(name=settings.demo_organization_name)
        db.add(organization)
        db.flush()
        user = User(
            email=email,
            password_hash=hash_password(settings.demo_user_password),
            full_name="Demo Admin",
            active_organization_id=organization.id,
        )
        db.add(user)
        db.flush()
        db.add(OrganizationMember(organization_id=organization.id, user_id=user.id, role="owner"))
        db.commit()
        db.refresh(user)
    else:
        organization_id = user.active_organization_id
        if organization_id is None:
            membership = db.scalar(
                select(OrganizationMember)
                .where(OrganizationMember.user_id == user.id)
                .order_by(OrganizationMember.created_at)
            )
            if membership is None:
                organization = Organization(name=settings.demo_organization_name)
                db.add(organization)
                db.flush()
                db.add(OrganizationMember(organization_id=organization.id, user_id=user.id, role="owner"))
                user.active_organization_id = organization.id
            else:
                organization_id = membership.organization_id
                user.active_organization_id = organization_id
                if membership.role != "owner":
                    membership.role = "owner"
        else:
            membership = db.scalar(
                select(OrganizationMember).where(
                    OrganizationMember.organization_id == organization_id,
                    OrganizationMember.user_id == user.id,
                )
            )
            if membership is None:
                db.add(OrganizationMember(organization_id=organization_id, user_id=user.id, role="owner"))
            elif membership.role != "owner":
                membership.role = "owner"
        if not verify_password(settings.demo_user_password, user.password_hash):
            user.password_hash = hash_password(settings.demo_user_password)
        db.commit()
        db.refresh(user)

    organization_id = user.active_organization_id
    if organization_id is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Demo user has no active organization",
        )

    has_integrations = db.scalar(
        select(Integration.id).where(Integration.organization_id == organization_id).limit(1)
    )
    if not has_integrations:
        integrations = integration_service.seed_mock_integrations(db, organization_id)
        hubspot = next((row for row in integrations if row.provider == "hubspot"), None)
        if hubspot is not None:
            integration_service.sync_integration(db, hubspot, user.id)
        audit.log_event(
            db,
            organization_id,
            user.id,
            "demo.auto_seeded",
            "organization",
            organization_id,
            {"email": user.email},
        )
        db.commit()

    return user


def reset_demo_data(db: Session, organization_id: UUID, user_id: UUID) -> DemoResetResult:
    """Clear generated agent activity and restore the original mock demo data.

    The reset is intentionally destructive: it removes agent tasks, findings,
    approvals, executions, OAuth states, leads, and integrations for this
    workspace, then recreates the three connected mock integrations and syncs
    the original HubSpot fixture leads.
    """
    counts = {
        "executions": db.execute(
            delete(ActionExecution).where(ActionExecution.organization_id == organization_id)
        ).rowcount,
        "approvals": db.execute(
            delete(Approval).where(Approval.organization_id == organization_id)
        ).rowcount,
        "recommendations": db.execute(
            delete(Recommendation).where(Recommendation.organization_id == organization_id)
        ).rowcount,
        "task_events": db.execute(
            delete(AgentTaskEvent).where(AgentTaskEvent.organization_id == organization_id)
        ).rowcount,
        "tasks": db.execute(
            delete(AgentTask).where(AgentTask.organization_id == organization_id)
        ).rowcount,
        "audit_logs": db.execute(
            delete(AuditLog).where(AuditLog.organization_id == organization_id)
        ).rowcount,
        "oauth_states": db.execute(
            delete(OAuthState).where(OAuthState.organization_id == organization_id)
        ).rowcount,
        "leads": db.execute(delete(Lead).where(Lead.organization_id == organization_id)).rowcount,
        "integrations": db.execute(
            delete(Integration).where(Integration.organization_id == organization_id)
        ).rowcount,
    }
    db.commit()

    integrations = integration_service.seed_mock_integrations(db, organization_id)
    hubspot = next((row for row in integrations if row.provider == "hubspot"), None)
    if not hubspot:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not restore the mock HubSpot integration",
        )
    result = integration_service.sync_integration(db, hubspot, user_id)
    leads_count = len(
        db.scalars(select(Lead).where(Lead.organization_id == organization_id)).all()
    )
    audit.log_event(
        db,
        organization_id,
        user_id,
        "demo.reset",
        "organization",
        organization_id,
        {**counts, "leads_seeded": leads_count, "mode": result.mode},
    )
    db.commit()
    return DemoResetResult(
        executions_deleted=counts["executions"],
        approvals_deleted=counts["approvals"],
        recommendations_deleted=counts["recommendations"],
        tasks_deleted=counts["tasks"],
        leads_deleted=counts["leads"],
        integrations_reset=counts["integrations"],
        leads_seeded=leads_count,
    )
