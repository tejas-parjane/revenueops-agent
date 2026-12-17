from datetime import timedelta
from uuid import UUID

from sqlalchemy import select

from app.core.config import settings
from app.core.time import utcnow
from app.db.session import SessionLocal
from app.models.entities import ActionExecution, Approval, Recommendation, User
from app.services import execution as execution_service
from app.services import integration as integration_service
from tests.conftest import add_member, create_task, register


def test_duplicate_approval_write_returns_existing_execution(client):
    _, headers = register(client)
    create_task(client, headers)
    approval = client.get("/api/v1/approvals", headers=headers).json()[0]
    first = client.post(f"/api/v1/approvals/{approval['id']}/approve", headers=headers, json={})
    assert first.status_code == 200, first.text
    execution_id = first.json()["id"]

    # Simulate a second request that read `pending` before the first one committed.
    db = SessionLocal()
    try:
        row = db.scalar(select(Approval).where(Approval.id == UUID(approval["id"])))
        row.status = "pending"
        db.commit()
    finally:
        db.close()

    second = client.post(f"/api/v1/approvals/{approval['id']}/approve", headers=headers, json={})
    assert second.status_code == 200, second.text
    assert second.json()["id"] == execution_id
    assert len(client.get("/api/v1/executions", headers=headers).json()) == 1


def test_live_oauth_reconnect_reuses_integration(client, monkeypatch):
    monkeypatch.setattr(settings, "hubspot_client_id", "hubspot-client")
    monkeypatch.setattr(settings, "hubspot_client_secret", "hubspot-secret")
    monkeypatch.setattr(settings, "hubspot_redirect_uri", "https://example.com/oauth/callback")
    monkeypatch.setattr(
        integration_service,
        "exchange_code",
        lambda provider, code, redirect_uri: {"access_token": f"token-{code}", "expires_in": 3600},
    )
    _, headers = register(client)

    for code in ("first-account", "second-account"):
        state = client.get("/api/v1/integrations/hubspot/connect", headers=headers).json()["state"]
        response = client.get(
            f"/api/v1/integrations/hubspot/oauth/callback?state={state}&code={code}"
        )
        assert response.status_code == 200, response.text

    integrations = client.get("/api/v1/integrations", headers=headers).json()
    live_hubspot = [
        row for row in integrations if row["provider"] == "hubspot" and row["mode"] == "live"
    ]
    assert len(live_hubspot) == 1
    assert live_hubspot[0]["external_account_id"].startswith("oauth-hubspot-")


def test_stale_running_execution_is_recovered_and_retryable(client, monkeypatch):
    monkeypatch.setattr(settings, "stale_execution_timeout_seconds", 60)
    _, headers = register(client)
    create_task(client, headers)
    approval = client.get("/api/v1/approvals", headers=headers).json()[0]
    approved = client.post(
        f"/api/v1/approvals/{approval['id']}/approve",
        headers=headers,
        json={"expected_hash": approval["action_hash"]},
    )
    assert approved.status_code == 200, approved.text
    execution_id = UUID(approved.json()["id"])

    db = SessionLocal()
    try:
        execution = db.scalar(select(ActionExecution).where(ActionExecution.id == execution_id))
        execution.status = "running"
        execution.created_at = utcnow() - timedelta(hours=1)
        recommendation = db.scalar(
            select(Recommendation).where(Recommendation.id == execution.recommendation_id)
        )
        recommendation.status = "running"
        db.commit()
        recommendation_id = recommendation.id
    finally:
        db.close()

    db = SessionLocal()
    try:
        assert execution_id in execution_service.recover_stale_executions(db)
        execution = db.scalar(select(ActionExecution).where(ActionExecution.id == execution_id))
        assert execution.status == "failed"
        recommendation = db.scalar(select(Recommendation).where(Recommendation.id == recommendation_id))
        assert recommendation.status == "failed"
        assert execution_service.recover_stale_executions(db) == []
    finally:
        db.close()

    retry = client.post(f"/api/v1/executions/{execution_id}/retry", headers=headers, json={})
    assert retry.status_code == 200, retry.text


def test_member_cannot_start_integration_connect(client):
    _, headers = register(client)
    _, member_headers = add_member(client, headers)

    denied = client.get("/api/v1/integrations/hubspot/connect", headers=member_headers)
    assert denied.status_code == 403
    allowed = client.get("/api/v1/integrations/hubspot/connect", headers=headers)
    assert allowed.status_code == 200


def test_activity_actor_uses_membership_not_active_org(client):
    _, headers = register(client)
    member, member_headers = add_member(client, headers)
    create_task(client, member_headers)
    other_headers = register(client)[1]
    other_org = client.get("/api/v1/organizations/current", headers=other_headers).json()

    db = SessionLocal()
    try:
        user = db.scalar(select(User).where(User.id == UUID(member["user"]["id"])))
        user.active_organization_id = UUID(other_org["id"])
        db.commit()
    finally:
        db.close()

    activity = client.get("/api/v1/dashboard/activity", headers=headers).json()
    assert any(
        item["type"] == "agent_task" and item["actor"] == member["user"]["full_name"]
        for item in activity
    )
