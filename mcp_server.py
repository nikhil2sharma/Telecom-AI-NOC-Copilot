"""MCP server exposing the NOC API as tools.

It calls the REST API using the low-privilege agent role. The AI can read and
propose; a NOC engineer must approve. Configure NOC_AGENT_PASSWORD explicitly.
"""
import os

import httpx
from mcp.server.mcpserver import MCPServer

API = os.getenv("NOC_API", "http://127.0.0.1:8000/api/v1")
AGENT_USER = os.getenv("NOC_AGENT_USER", "noc-agent")
AGENT_PASSWORD = os.getenv("NOC_AGENT_PASSWORD")
mcp = MCPServer("telecom-noc")
_token: str | None = None


def _auth_headers() -> dict:
    global _token
    if not AGENT_PASSWORD or len(AGENT_PASSWORD) < 16 or AGENT_PASSWORD.startswith("REPLACE_"):
        raise RuntimeError("Set NOC_AGENT_PASSWORD to the configured agent password (at least 16 characters).")
    if _token is None:
        r = httpx.post(f"{API}/token", timeout=5, data={
            "username": AGENT_USER, "password": AGENT_PASSWORD})
        r.raise_for_status()
        _token = r.json()["access_token"]
    return {"Authorization": f"Bearer {_token}"}


def _call(method: str, path: str, **kwargs) -> dict | list:
    global _token
    r = httpx.request(method, f"{API}{path}", headers=_auth_headers(), timeout=5, **kwargs)
    if r.status_code == 401:
        _token = None
        r = httpx.request(method, f"{API}{path}", headers=_auth_headers(), timeout=5, **kwargs)
    r.raise_for_status()
    return r.json()


@mcp.tool()
def list_alarms(severity: str | None = None, node_type: str | None = None,
                acknowledged: bool | None = None, limit: int = 20) -> dict:
    """List active alarms (newest first). severity: critical|major|minor|warning;
    node_type: MME|SGW|PGW|AMF|SMF|UPF."""
    params = {k: v for k, v in {"severity": severity, "node_type": node_type,
                                "acknowledged": acknowledged, "per_page": limit}.items() if v is not None}
    return _call("GET", "/alarms", params=params)


@mcp.tool()
def get_kpis(node: str) -> list:
    """Latest KPIs for a synthetic lab node, e.g. MME-LAB-01."""
    return _call("GET", f"/kpis/{node}")


@mcp.tool()
def propose_action(alarm_id: int, action: str, reason: str) -> dict:
    """Propose a troubleshooting action. It is not executed; a NOC engineer
    must approve it and cannot approve their own proposal."""
    return _call("POST", "/proposals", json={"alarm_id": alarm_id, "action": action, "reason": reason})


if __name__ == "__main__":
    mcp.run(
        transport="streamable-http",
        host="0.0.0.0",
        port=8003
    )