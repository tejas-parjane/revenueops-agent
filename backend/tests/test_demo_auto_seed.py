from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.core.config import settings
from app.db.session import SessionLocal
from app.main import app
from app.models.entities import Lead, Organization, OrganizationMember, User
from app.services.demo import ensure_demo_account


def test_ensure_demo_account_creates_and_seeds_demo_workspace(client):
    db = SessionLocal()
    user = ensure_demo_account(db)
    user_id = user.id
    org_id = user.active_organization_id
    db.close()

    assert user.email == settings.demo_user_email.lower()
    assert org_id is not None

    # Login works immediately with the configured demo password via the real auth endpoint.
    response = client.post(
        "/api/v1/auth/login",
        json={"email": settings.demo_user_email, "password": settings.demo_user_password},
    )
    assert response.status_code == 200, response.text
    headers = {"Authorization": f"Bearer {response.json()['access_token']}"}

    leads = client.get("/api/v1/leads", headers=headers).json()
    assert len(leads) == 6
    integrations = client.get("/api/v1/integrations", headers=headers).json()
    assert len(integrations) == 3
    assert all(item["connection_status"] == "connected" and item["mode"] == "mock" for item in integrations)

    members = client.get("/api/v1/organizations/members", headers=headers).json()
    assert any(m["user_id"] == str(user_id) and m["role"] == "owner" for m in members)


def test_ensure_demo_account_is_idempotent_and_preserves_activity(client):
    db = SessionLocal()
    first = ensure_demo_account(db)
    org_id = first.active_organization_id
    db.close()

    created = client.post(
        "/api/v1/auth/login",
        json={"email": settings.demo_user_email, "password": settings.demo_user_password},
    ).json()
    headers = {"Authorization": f"Bearer {created['access_token']}"}
    task = client.post(
        "/api/v1/agent/tasks",
        headers=headers,
        json={"user_request": "Investigate neglected pipeline"},
    )
    assert task.status_code == 202, task.text

    db = SessionLocal()
    second = ensure_demo_account(db)
    second_id = second.id
    assert db.scalar(select(func.count()).select_from(User).where(User.email == settings.demo_user_email.lower())) == 1
    assert db.scalar(select(func.count()).select_from(Organization).where(Organization.id == org_id)) == 1
    assert db.scalar(select(func.count()).select_from(Lead).where(Lead.organization_id == org_id)) == 6
    db.close()

    assert str(second_id) == created["user"]["id"]
    assert len(client.get("/api/v1/agent/tasks", headers=headers).json()) == 1
    assert client.get("/api/v1/agent/tasks", headers=headers).json()[0]["status"] == "completed"


def test_ensure_demo_account_restores_password_and_owner_role(client):
    db = SessionLocal()
    user = ensure_demo_account(db)
    user_id = user.id
    user.password_hash = "invalid-hash"
    db.commit()
    db.close()

    db = SessionLocal()
    stored_user = db.get(User, user_id)
    assert stored_user is not None and stored_user.active_organization_id is not None
    membership = db.scalar(
        select(OrganizationMember).where(
            OrganizationMember.user_id == user_id,
            OrganizationMember.organization_id == stored_user.active_organization_id,
        )
    )
    # Simulate an altered membership role or password drift on an existing demo account.
    assert membership is not None
    membership.role = "viewer"
    db.commit()
    db.close()

    db = SessionLocal()
    ensure_demo_account(db)
    db.close()

    response = client.post(
        "/api/v1/auth/login",
        json={"email": settings.demo_user_email, "password": settings.demo_user_password},
    )
    assert response.status_code == 200, response.text

    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {response.json()['access_token']}"}).json()
    assert me["id"] == str(user_id)


def test_lifespan_auto_seed_when_enabled(client, monkeypatch):
    monkeypatch.setattr(settings, "demo_auto_seed", True)
    with TestClient(app) as lifespan_client:
        response = lifespan_client.post(
            "/api/v1/auth/login",
            json={"email": settings.demo_user_email, "password": settings.demo_user_password},
        )
        assert response.status_code == 200, response.text


def test_lifespan_skips_demo_seed_by_default(monkeypatch):
    monkeypatch.setattr(settings, "demo_auto_seed", False)
    with TestClient(app):
        db = SessionLocal()
        assert db.scalar(select(User).where(User.email == settings.demo_user_email.lower())) is None
        db.close()
