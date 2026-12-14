from agent.triage import HttpNocClient, build_graph, kpi_breaches
from tests.conftest import TEST_PASSWORDS


class FakeClient:
    def __init__(self, alarms, kpis, pending=()):
        self.alarms, self.kpis, self.pending = alarms, kpis, set(pending)
        self.filed = []

    def list_alarms(self, severity):
        return [a for a in self.alarms if a["severity"] == severity]

    def get_kpis(self, node):
        if node not in self.kpis:
            raise LookupError(node)
        return self.kpis[node]

    def pending_alarm_ids(self):
        return self.pending

    def propose(self, alarm_id, action, reason):
        p = {"id": len(self.filed) + 1, "alarm_id": alarm_id, "action": action, "reason": reason}
        self.filed.append(p)
        return p


def _alarm(i, code="S1-LINK-DOWN", severity="critical", acked=False):
    return {"id": i, "node": "MME-LAB-01", "code": code, "severity": severity,
            "text": "test", "acknowledged": acked}


def test_kpi_breaches():
    kpis = [{"name": "attach_success_rate", "value": 95.0}, {"name": "cpu_util", "value": 40.0},
            {"name": "unknown_kpi", "value": 1.0}]
    assert kpi_breaches(kpis) == ["attach_success_rate=95.0 (min 97.0)"]


def test_graph_files_proposal_with_kpi_context():
    client = FakeClient([_alarm(1)], {"MME-LAB-01": [{"name": "session_drop_rate", "value": 1.9}]})
    out = build_graph(client).invoke({"severities": ["critical"]})
    assert len(client.filed) == 1
    assert "SCTP" in client.filed[0]["action"]
    assert "session_drop_rate=1.9" in client.filed[0]["reason"]
    assert "Proposals filed (pending approval): 1" in out["report"]


def test_graph_skips_acked_and_already_pending():
    client = FakeClient([_alarm(1, acked=True), _alarm(2)], {}, pending={2})
    out = build_graph(client).invoke({"severities": ["critical"]})
    assert client.filed == []
    assert "proposal already pending" in out["report"]


def test_unknown_code_goes_to_manual_review():
    client = FakeClient([_alarm(3, code="NEW-CODE", severity="major")], {})
    build_graph(client).invoke({"severities": ["major"]})
    assert client.filed[0]["action"].startswith("Manual review")


def test_end_to_end_against_api(client, engineer):
    noc = HttpNocClient("http://testserver/api/v1", "noc-agent", TEST_PASSWORDS["noc-agent"], http=client)
    out = build_graph(noc).invoke({"severities": ["critical"]})
    pending = client.get("/api/v1/proposals", headers=engineer).json()
    assert len(pending) == 2 and all(p["proposed_by"] == "noc-agent" for p in pending)
    assert "Proposals filed (pending approval): 2" in out["report"]

    # running again must not file duplicates
    build_graph(noc).invoke({"severities": ["critical"]})
    assert len(client.get("/api/v1/proposals", headers=engineer).json()) == 2
