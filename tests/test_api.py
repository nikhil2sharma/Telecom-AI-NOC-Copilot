def test_health(client):
    assert client.get("/health/live").json() == {"status": "ok"}
    assert client.get("/health/ready").status_code == 200


def test_login_wrong_password(client):
    r = client.post("/api/v1/token", data={"username": "engineer1", "password": "nope"})
    assert r.status_code == 401


def test_alarms_require_token(client):
    assert client.get("/api/v1/alarms").status_code == 401


def test_list_filter_paginate(client, agent):
    r = client.get("/api/v1/alarms", params={"severity": "critical"}, headers=agent)
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 2 and all(a["severity"] == "critical" for a in body["items"])

    r = client.get("/api/v1/alarms", params={"per_page": 3, "page": 2}, headers=agent)
    assert r.json()["page"] == 2 and len(r.json()["items"]) == 3


def test_search_and_sort_whitelist(client, agent):
    r = client.get("/api/v1/alarms", params={"q": "gtp"}, headers=agent)
    assert r.json()["total"] == 1
    assert client.get("/api/v1/alarms", params={"sort": "password"}, headers=agent).status_code == 422


def test_page_size_is_capped(client, agent):
    r = client.get("/api/v1/alarms", params={"per_page": 10_000}, headers=agent)
    assert r.json()["per_page"] == 200


def test_validation_error(client, engineer):
    r = client.post("/api/v1/alarms", json={"node": "X", "node_type": "BTS", "code": "C",
                                            "severity": "major", "text": "t"}, headers=engineer)
    assert r.status_code == 422


def test_agent_cannot_ack_or_create(client, agent):
    assert client.patch("/api/v1/alarms/1/ack", headers=agent).status_code == 403
    r = client.post("/api/v1/alarms", json={"node": "N", "node_type": "MME", "code": "C",
                                            "severity": "minor", "text": "t"}, headers=agent)
    assert r.status_code == 403


def test_engineer_ack_and_soft_delete(client, engineer):
    r = client.patch("/api/v1/alarms/1/ack", headers=engineer)
    assert r.status_code == 200 and r.json()["acked_by"] == "engineer1"
    assert client.delete("/api/v1/alarms/1", headers=engineer).status_code == 204
    assert client.get("/api/v1/alarms/1", headers=engineer).status_code == 404


def test_kpis(client, agent):
    r = client.get("/api/v1/kpis/MME-LAB-01", headers=agent)
    assert r.status_code == 200
    assert {k["name"] for k in r.json()} == {"attach_success_rate", "session_drop_rate", "cpu_util"}
    assert client.get("/api/v1/kpis/UNKNOWN", headers=agent).status_code == 404


def test_human_in_the_loop_flow(client, agent, engineer, engineer2):
    r = client.post("/api/v1/proposals", json={"alarm_id": 1, "action": "Reset S1 link",
                                               "reason": "S1 association lost"}, headers=agent)
    assert r.status_code == 201 and r.json()["status"] == "pending"
    pid = r.json()["id"]

    assert client.post(f"/api/v1/proposals/{pid}/approve", headers=agent).status_code == 403
    r = client.post(f"/api/v1/proposals/{pid}/approve", headers=engineer)
    assert r.status_code == 200 and r.json()["decided_by"] == "engineer1"
    assert client.post(f"/api/v1/proposals/{pid}/reject", headers=engineer2).status_code == 409


def test_four_eyes_rule(client, engineer, engineer2):
    pid = client.post("/api/v1/proposals", json={"alarm_id": 2, "action": "Check attach KPIs",
                                                 "reason": "attach failures"}, headers=engineer).json()["id"]
    assert client.post(f"/api/v1/proposals/{pid}/approve", headers=engineer).status_code == 403
    assert client.post(f"/api/v1/proposals/{pid}/approve", headers=engineer2).status_code == 200


def test_correlation_id_echoed(client):
    r = client.get("/health/live", headers={"X-Correlation-ID": "abc-123"})
    assert r.headers["X-Correlation-ID"] == "abc-123"
