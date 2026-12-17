from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models.entities import (
    ActionExecution,
    AgentTask,
    AgentTaskEvent,
    Approval,
    AuditLog,
    Integration,
    Lead,
    OAuthState,
    Recommendation,
)
from app.schemas.organizations import DemoResetResult
from app.services import audit
from app.services import integration as integration_service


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
