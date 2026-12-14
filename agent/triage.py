"""Alarm triage workflow built with LangGraph.

Flow:  load_alarms -> check_kpis -> propose -> report
                                   (no findings: straight to report)

The graph only reads alarms/KPIs and files *proposals* through the API using
the agent role. It never acknowledges, deletes or executes anything; a NOC
engineer still has to approve every proposal (four-eyes rule in the API).

Rules are deterministic on purpose so the workflow is testable and explainable.
An LLM step can be added later as one more node without changing the rest.
"""
from __future__ import annotations

import operator
import os
from typing import Annotated, Protocol, TypedDict

import httpx
from langgraph.graph import END, START, StateGraph

# KPI thresholds for the synthetic lab data (see app/seed.py)
KPI_RULES = {
    "attach_success_rate": ("min", 97.0),
    "session_drop_rate": ("max", 1.5),
    "cpu_util": ("max", 85.0),
}

# Suggested first action per alarm code. Anything unknown goes to manual review.
PLAYBOOK = {
    "S1-LINK-DOWN": "Check SCTP association and S1 transport towards the eNB",
    "ATTACH-FAIL-HIGH": "Review attach reject causes and HSS/S6a reachability",
    "GTPU-PATH-FAIL": "Verify GTP-U echo responses and transport path to the peer",
    "DIAMETER-GX-DOWN": "Check Diameter peer state (CER/CEA, DWR/DWA) towards the PCRF",
    "NRF-REG-FAIL": "Check NF profile and NRF reachability over the SBI",
    "PFCP-HB-TIMEOUT": "Verify PFCP heartbeat and N4 connectivity to the UPF",
    "CPU-HIGH": "Check load distribution and top processes on the node",
}


class NocClient(Protocol):
    def list_alarms(self, severity: str) -> list[dict]: ...
    def get_kpis(self, node: str) -> list[dict]: ...
    def pending_alarm_ids(self) -> set[int]: ...
    def propose(self, alarm_id: int, action: str, reason: str) -> dict: ...


class TriageState(TypedDict, total=False):
    severities: list[str]
    alarms: list[dict]
    findings: list[dict]
    proposals: Annotated[list[dict], operator.add]
    skipped: Annotated[list[str], operator.add]
    report: str


def kpi_breaches(kpis: list[dict]) -> list[str]:
    breaches = []
    for k in kpis:
        rule = KPI_RULES.get(k["name"])
        if rule is None:
            continue
        kind, limit = rule
        if (kind == "min" and k["value"] < limit) or (kind == "max" and k["value"] > limit):
            breaches.append(f"{k['name']}={k['value']} ({kind} {limit})")
    return breaches


def build_graph(client: NocClient):
    def load_alarms(state: TriageState) -> dict:
        alarms = []
        for sev in state.get("severities", ["critical", "major"]):
            alarms += [a for a in client.list_alarms(sev) if not a["acknowledged"]]
        return {"alarms": alarms}

    def check_kpis(state: TriageState) -> dict:
        already = client.pending_alarm_ids()
        findings, skipped = [], []
        for alarm in state["alarms"]:
            if alarm["id"] in already:
                skipped.append(f"alarm {alarm['id']}: proposal already pending")
                continue
            try:
                breaches = kpi_breaches(client.get_kpis(alarm["node"]))
            except LookupError:
                breaches = []
            findings.append({"alarm": alarm, "breaches": breaches})
        return {"findings": findings, "skipped": skipped}

    def route(state: TriageState) -> str:
        return "propose" if state["findings"] else "report"

    def propose(state: TriageState) -> dict:
        created = []
        for f in state["findings"]:
            alarm = f["alarm"]
            action = PLAYBOOK.get(alarm["code"], "Manual review by NOC engineer")
            reason = f"{alarm['severity']} {alarm['code']} on {alarm['node']}: {alarm['text']}"
            if f["breaches"]:
                reason += ". KPI breaches: " + ", ".join(f["breaches"])
            created.append(client.propose(alarm["id"], f"{action} ({alarm['node']})", reason))
        return {"proposals": created}

    def report(state: TriageState) -> dict:
        lines = [f"Alarms reviewed: {len(state.get('alarms', []))}",
                 f"Proposals filed (pending approval): {len(state.get('proposals', []))}"]
        lines += [f"- #{p['id']} alarm {p['alarm_id']}: {p['action']}" for p in state.get("proposals", [])]
        lines += [f"- skipped {s}" for s in state.get("skipped", [])]
        return {"report": "\n".join(lines)}

    g = StateGraph(TriageState)
    g.add_node("load_alarms", load_alarms)
    g.add_node("check_kpis", check_kpis)
    g.add_node("propose", propose)
    g.add_node("report", report)
    g.add_edge(START, "load_alarms")
    g.add_edge("load_alarms", "check_kpis")
    g.add_conditional_edges("check_kpis", route, ["propose", "report"])
    g.add_edge("propose", "report")
    g.add_edge("report", END)
    return g.compile()


class HttpNocClient:
    """Talks to the REST API with the low-privilege agent account."""

    def __init__(self, base_url: str, username: str, password: str, http: httpx.Client | None = None):
        self.base = base_url.rstrip("/")
        self.http = http or httpx.Client(timeout=5)
        r = self.http.post(f"{self.base}/token", data={"username": username, "password": password})
        r.raise_for_status()
        self.headers = {"Authorization": f"Bearer {r.json()['access_token']}"}

    def _get(self, path: str, **params):
        r = self.http.get(f"{self.base}{path}", params=params, headers=self.headers)
        if r.status_code == 404:
            raise LookupError(path)
        r.raise_for_status()
        return r.json()

    def list_alarms(self, severity: str) -> list[dict]:
        return self._get("/alarms", severity=severity, per_page=50)["items"]

    def get_kpis(self, node: str) -> list[dict]:
        return self._get(f"/kpis/{node}")

    def pending_alarm_ids(self) -> set[int]:
        return {p["alarm_id"] for p in self._get("/proposals", status="pending")}

    def propose(self, alarm_id: int, action: str, reason: str) -> dict:
        r = self.http.post(f"{self.base}/proposals", headers=self.headers,
                           json={"alarm_id": alarm_id, "action": action[:200], "reason": reason[:1000]})
        r.raise_for_status()
        return r.json()


def main() -> None:
    password = os.getenv("NOC_AGENT_PASSWORD", "")
    if len(password) < 16:
        raise SystemExit("Set NOC_AGENT_PASSWORD (at least 16 characters).")
    client = HttpNocClient(os.getenv("NOC_API", "http://127.0.0.1:8000/api/v1"),
                           os.getenv("NOC_AGENT_USER", "noc-agent"), password)
    result = build_graph(client).invoke({"severities": ["critical", "major"]})
    print(result["report"])


if __name__ == "__main__":
    main()
