"""Create demo users + synthetic alarms/KPIs: uv run python -m app.seed.

Set SEED_ENGINEER_PASSWORD and SEED_AGENT_PASSWORD before running.
No built-in or fallback credentials are provided.
"""
import os
import random
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.db import Base, SessionLocal, engine
from app.models import Alarm, Kpi, User
from app.security import hash_password

MOCK_ALARMS = [
    ("MME-LAB-01", "MME", "S1-LINK-DOWN", "critical", "S1-MME association lost towards eNB-LAB-07"),
    ("MME-LAB-01", "MME", "ATTACH-FAIL-HIGH", "major", "Attach failure rate above threshold"),
    ("SGW-LAB-02", "SGW", "GTPU-PATH-FAIL", "major", "GTP-U path failure to peer"),
    ("PGW-LAB-01", "PGW", "DIAMETER-GX-DOWN", "critical", "Gx peer unreachable (PCRF-LAB)"),
    ("AMF-LAB-01", "AMF", "NRF-REG-FAIL", "major", "NF registration with NRF failing"),
    ("SMF-LAB-01", "SMF", "PFCP-HB-TIMEOUT", "minor", "PFCP heartbeat timeout to UPF-LAB-01"),
    ("UPF-LAB-01", "UPF", "CPU-HIGH", "warning", "CPU utilisation above 85%"),
]
KPIS = {"attach_success_rate": (95, 99.9), "session_drop_rate": (0.1, 2.0), "cpu_util": (20, 90)}


def _required_password(name: str) -> str:
    value = os.getenv(name, "")
    if len(value) < 16 or value.startswith("REPLACE_"):
        raise RuntimeError(f"{name} must be set to a unique password of at least 16 characters.")
    return value


def run() -> None:
    engineer_password = _required_password("SEED_ENGINEER_PASSWORD")
    agent_password = _required_password("SEED_AGENT_PASSWORD")
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        for name, role, password in (
            ("engineer1", "noc_engineer", engineer_password),
            ("engineer2", "noc_engineer", engineer_password),
            ("noc-agent", "agent", agent_password),
        ):
            if not db.scalar(select(User).where(User.username == name)):
                db.add(User(username=name, role=role, password_hash=hash_password(password)))
        if not db.scalar(select(Alarm).limit(1)):
            now = datetime.now(UTC)
            for i, (node, ntype, code, sev, txt) in enumerate(MOCK_ALARMS):
                db.add(Alarm(node=node, node_type=ntype, code=code, severity=sev, text=txt,
                             raised_at=now - timedelta(minutes=5 * i)))
            for node in {a[0] for a in MOCK_ALARMS}:
                for name, (lo, hi) in KPIS.items():
                    for m in range(3):
                        db.add(Kpi(node=node, name=name, value=round(random.uniform(lo, hi), 2),
                                   measured_at=now - timedelta(minutes=15 * m)))
        db.commit()
    print("Seeded demo users and synthetic alarms/KPIs.")


if __name__ == "__main__":
    run()
