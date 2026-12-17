from datetime import timedelta
from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.agent.graph import build_graph
from app.agent.state import AgentState
from app.core.config import settings
from app.core.time import utcnow
from app.db.session import SessionLocal
from app.models.entities import AgentTask, AgentTaskEvent, Recommendation
from app.schemas.agent import (
    AgentEventSchema,
    AgentTaskDetailSchema,
    FindingSchema,
    RecommendationSchema,
)
from app.services import audit
from app.workers.dispatch import dispatch_agent_task

STALE_TASK_STATUSES = {"pending", "running"}


def create_task(db: Session, organization_id: UUID, user_id: UUID, user_request: str) -> AgentTask:
    task = AgentTask(
        organization_id=organization_id,
        initiated_by=user_id,
        user_request=user_request,
        task_type="pipeline_investigation",
        status="pending",
        intent=None,
        input_data={"request": user_request},
        created_at=utcnow(),
    )
    db.add(task)
    db.flush()
    db.add(
        AgentTaskEvent(
            organization_id=organization_id,
            task_id=task.id,
            step="queued",
            status="pending",
            message="Agent task queued for investigation.",
            event_metadata={},
            created_at=utcnow(),
        )
    )
    audit.log_event(
        db,
        organization_id,
        user_id,
        "agent_task.created",
        "agent_task",
        task.id,
        {"user_request": user_request},
    )
    db.commit()
    db.refresh(task)
    dispatch_agent_task(task.id)
    db.refresh(task)
    return task


def get_task(db: Session, organization_id: UUID, task_id: UUID) -> AgentTask:
    task = db.scalar(
        select(AgentTask).where(
            AgentTask.id == task_id,
            AgentTask.organization_id == organization_id,
        )
    )
    if not task:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent task not found")
    return task


def list_tasks(db: Session, organization_id: UUID) -> list[AgentTask]:
    return list(
        db.scalars(
            select(AgentTask)
            .where(AgentTask.organization_id == organization_id)
            .order_by(AgentTask.created_at.desc())
        ).all()
    )


def get_events(db: Session, organization_id: UUID, task_id: UUID) -> list[AgentEventSchema]:
    get_task(db, organization_id, task_id)
    events = db.scalars(
        select(AgentTaskEvent)
        .where(
            AgentTaskEvent.task_id == task_id,
            AgentTaskEvent.organization_id == organization_id,
        )
        .order_by(AgentTaskEvent.created_at)
    ).all()
    return [
        AgentEventSchema(
            id=event.id,
            step=event.step,
            status=event.status,
            message=event.message,
            metadata=event.event_metadata,
            created_at=event.created_at,
        )
        for event in events
    ]


def get_task_detail(db: Session, organization_id: UUID, task_id: UUID) -> AgentTaskDetailSchema:
    task = get_task(db, organization_id, task_id)
    recommendations = list(
        db.scalars(
            select(Recommendation)
            .where(
                Recommendation.task_id == task_id,
                Recommendation.organization_id == organization_id,
            )
            .order_by(Recommendation.created_at)
        ).all()
    )
    result: dict[str, Any] = task.result or {}
    findings = [
        FindingSchema(
            id=item.id,
            lead_id=item.lead_id,
            type=item.finding_type,
            priority=item.priority,
            title=item.title,
            description=item.explanation,
            evidence=item.evidence,
            created_at=item.created_at,
        )
        for item in recommendations
    ]
    return AgentTaskDetailSchema(
        id=task.id,
        organization_id=task.organization_id,
        initiated_by=task.initiated_by,
        user_request=task.user_request,
        task_type=task.task_type,
        status=task.status,
        intent=task.intent,
        error=task.error,
        created_at=task.created_at,
        completed_at=task.completed_at,
        reasoning_summary=result.get("reasoning_summary"),
        data_sources=result.get("data_sources", []),
        result=result,
        findings=findings,
        recommendations=[RecommendationSchema.model_validate(item) for item in recommendations],
        events=get_events(db, organization_id, task_id),
    )


def recover_stale_tasks(
    db: Session,
    timeout_seconds: int | None = None,
    dispatch: bool = True,
) -> list[UUID]:
    """Requeue agent tasks stranded by a broker outage or a process crash."""
    timeout = timeout_seconds if timeout_seconds is not None else settings.stale_agent_task_timeout_seconds
    cutoff = utcnow() - timedelta(seconds=timeout)
    rows = db.scalars(
        select(AgentTask).where(
            AgentTask.status.in_(STALE_TASK_STATUSES),
            AgentTask.created_at < cutoff,
        )
    ).all()
    recovered: list[UUID] = []
    for task in rows:
        previous_status = task.status
        task.status = "pending"
        task.error = None
        task.completed_at = None
        db.add(
            AgentTaskEvent(
                organization_id=task.organization_id,
                task_id=task.id,
                step="recovered",
                status="pending",
                message="Agent task recovered and requeued.",
                event_metadata={"from_status": previous_status},
                created_at=utcnow(),
            )
        )
        recovered.append(task.id)
    if recovered:
        db.commit()
    if dispatch:
        for task_id in recovered:
            dispatch_agent_task(task_id)
    return recovered


def run_task_sync(task_id: str) -> None:
    db = SessionLocal()
    try:
        task_uuid = UUID(task_id)
        # Claim atomically so a Celery delivery and an inline fallback cannot
        # both execute the same task.
        claimed = (
            db.execute(
                update(AgentTask)
                .where(
                    AgentTask.id == task_uuid,
                    AgentTask.status.in_({"pending", "failed"}),
                )
                .values(status="running", error=None, completed_at=None)
            ).rowcount
            == 1
        )
        db.commit()
        if not claimed:
            return
        task = db.scalar(select(AgentTask).where(AgentTask.id == task_uuid))
        state: AgentState = {
            "db": db,
            "organization_id": task.organization_id,
            "user_id": task.initiated_by,
            "task_id": task.id,
            "user_request": task.user_request,
            "events": [],
            "records": [],
            "findings": [],
            "recommendations": [],
            "data_sources": [],
            "agent_mode": settings.agent_mode,
            "model": settings.llm_model if settings.agent_mode == "llm" else None,
            "tool_trace": [],
        }
        build_graph().invoke(state)
        db.commit()
    except Exception as exc:
        db.rollback()
        task = db.scalar(select(AgentTask).where(AgentTask.id == UUID(task_id)))
        if task:
            task.status = "failed"
            task.error = str(exc)
            task.completed_at = utcnow()
            db.add(
                AgentTaskEvent(
                    organization_id=task.organization_id,
                    task_id=task.id,
                    step="error",
                    status="failed",
                    message="Agent task failed.",
                    event_metadata={"error": str(exc)},
                    created_at=utcnow(),
                )
            )
            db.commit()
    finally:
        db.close()
