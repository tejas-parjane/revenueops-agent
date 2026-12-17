from tests.conftest import add_member, create_task, register


def test_demo_reset_clears_activity_and_reseeds(client):
    _, headers = register(client)
    create_task(client, headers)
    approval = client.get("/api/v1/approvals", headers=headers).json()[0]
    approved = client.post(
        f"/api/v1/approvals/{approval['id']}/approve",
        headers=headers,
        json={"expected_hash": approval["action_hash"]},
    )
    assert approved.status_code == 200, approved.text
    assert client.get("/api/v1/approvals", headers=headers).json()

    response = client.post(
        "/api/v1/organizations/demo/reset",
        headers=headers,
        json={"confirm": True},
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["tasks_deleted"] == 1
    assert result["approvals_deleted"] >= 1
    assert result["executions_deleted"] == 1
    assert result["leads_seeded"] == 6

    assert client.get("/api/v1/agent/tasks", headers=headers).json() == []
    assert client.get("/api/v1/approvals", headers=headers).json() == []
    assert client.get("/api/v1/executions", headers=headers).json() == []
    leads = client.get("/api/v1/leads", headers=headers).json()
    assert len(leads) == 6
    integrations = client.get("/api/v1/integrations", headers=headers).json()
    assert len(integrations) == 3
    assert all(item["mode"] == "mock" and item["connection_status"] == "connected" for item in integrations)

    overview = client.get("/api/v1/dashboard/overview", headers=headers).json()
    assert overview["metrics"]["pending_approvals"] == 0
    assert overview["metrics"]["completed_tasks"] == 0


def test_demo_reset_requires_confirmation_and_owner(client):
    _, headers = register(client)
    _, member_headers = add_member(client, headers)

    denied = client.post(
        "/api/v1/organizations/demo/reset",
        headers=member_headers,
        json={"confirm": True},
    )
    assert denied.status_code == 403

    unconfirmed = client.post(
        "/api/v1/organizations/demo/reset",
        headers=headers,
        json={},
    )
    assert unconfirmed.status_code == 400
