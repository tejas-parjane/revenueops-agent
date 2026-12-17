import time
from datetime import timedelta
from uuid import UUID

from kombu.exceptions import OperationalError
from sqlalchemy import select

from app.core.config import settings
from app.core.time import utcnow
from app.db.session import SessionLocal
from app.models.entities import AgentTask, AgentTaskEvent
from app.services import agent as agent_service
from tests.conftest import create_task, register


def _wait_for_status(client, headers, task_id: str, expected: str, timeout: float = 15.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        detail = client.get(f"/api/v1/agent/tasks/{task_id}", headers=headers).json()
        if detail["status"] == expected:
            return detail
        time.sleep(0.05)
    raise AssertionError(f"task {task_id} never reached {expected}: {detail}")


def _wait_for_execution_status(client, headers, execution_id: str, expected: str, timeout: float = 15.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        execution = client.get(f"/api/v1/executions/{execution_id}", headers=headers).json()
        if execution["status"] == expected:
            return execution
        time.sleep(0.05)
    raise AssertionError(f"execution {execution_id} never reached {expected}: {execution}")


def test_pipeline_investigate_works_when_broker_is_unavailable(client, monkeypatch):
    _, headers = register(client)
    monkeypatch.setattr(settings, "celery_task_always_eager", False)
    monkeypatch.setattr(
        "app.workers.tasks.run_agent_task.delay",
        lambda *args, **kwargs: (_ for _ in ()).throw(OperationalError("broker is down")),
    )

    response = client.post(
        "/api/v1/pipeline/investigate",
        headers=headers,
        json={"request": "Investigate neglected high-value leads."},
    )
    assert response.status_code == 200, response.text
    task_id = response.json()["id"]

    detail = _wait_for_status(client, headers, task_id, "completed")
    assert detail["data_sources"]
    assert any(item["type"] == "neglected_lead" for item in detail["findings"])


def test_approval_works_when_broker_is_unavailable(client, monkeypatch):
    _, headers = register(client)
    create_task(client, headers)
    approval = client.get("/api/v1/approvals", headers=headers).json()[0]

    monkeypatch.setattr(settings, "celery_task_always_eager", False)
    monkeypatch.setattr(
        "app.workers.tasks.execute_action_task.delay",
        lambda *args, **kwargs: (_ for _ in ()).throw(OperationalError("broker is down")),
    )
    response = client.post(
        f"/api/v1/approvals/{approval['id']}/approve",
        headers=headers,
        json={"expected_hash": approval["action_hash"]},
    )
    assert response.status_code == 200, response.text
    execution_id = response.json()["id"]

    execution = _wait_for_execution_status(client, headers, execution_id, "verified")
    assert execution["response_payload"]["verified"] is True


def test_pipeline_persists_recommendations_before_approvals(client):
    _, headers = register(client)
    task = create_task(client, headers)
    detail = client.get(f"/api/v1/agent/tasks/{task['id']}", headers=headers).json()

    approvals = client.get("/api/v1/approvals", headers=headers).json()
    assert detail["status"] == "completed"
    assert len(detail["recommendations"]) >= 1
    assert len(approvals) == len(detail["recommendations"])
    assert {item["recommendation_id"] for item in approvals} == {
        item["id"] for item in detail["recommendations"]
    }


def test_stale_agent_tasks_are_recovered_and_rerun(client):
    _, headers = register(client)
    task = create_task(client, headers)
    task_id = UUID(task["id"])

    db = SessionLocal()
    try:
        row = db.scalar(select(AgentTask).where(AgentTask.id == task_id))
        row.status = "running"
        row.created_at = utcnow() - timedelta(hours=1)
        db.commit()
    finally:
        db.close()

    db = SessionLocal()
    try:
        assert agent_service.recover_stale_tasks(db, timeout_seconds=60) == [task_id]
    finally:
        db.close()

    detail = _wait_for_status(client, headers, str(task_id), "completed")
    assert detail["findings"]
    db = SessionLocal()
    try:
        events = db.scalars(select(AgentTaskEvent).where(AgentTaskEvent.task_id == task_id)).all()
        assert any(event.step == "recovered" for event in events)
    finally:
        db.close()
