"""Versioned API (/api/v1): auth, alarms, KPIs, human-approved proposals."""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.models import Alarm, Kpi, Proposal, User
from app.schemas import (
    AlarmIn,
    AlarmOut,
    KpiOut,
    NodeType,
    Page,
    ProposalIn,
    ProposalOut,
    Severity,
    Token,
)
from app.security import (
    CurrentUser,
    create_access_token,
    get_current_user,
    require_role,
    verify_password,
)

router = APIRouter(prefix="/api/v1")
DB = Annotated[Session, Depends(get_db)]
AnyUser = Annotated[CurrentUser, Depends(get_current_user)]
Engineer = Annotated[CurrentUser, Depends(require_role("noc_engineer"))]
AgentOrEngineer = Annotated[CurrentUser, Depends(require_role("agent", "noc_engineer"))]

SORT_FIELDS = {"raised_at": Alarm.raised_at, "severity": Alarm.severity, "node": Alarm.node}  # whitelist


# ---------------------------------------------------------------- auth
@router.post("/token", response_model=Token, tags=["auth"])
def login(form: Annotated[OAuth2PasswordRequestForm, Depends()], db: DB):
    user = db.scalar(select(User).where(User.username == form.username, User.is_active.is_(True)))
    if user is None or not verify_password(form.password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect username or password")
    return Token(access_token=create_access_token(user.username, user.role))


# ---------------------------------------------------------------- alarms
def _get_alarm(db: Session, alarm_id: int) -> Alarm:
    alarm = db.get(Alarm, alarm_id)
    if alarm is None or alarm.is_deleted:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Alarm not found")
    return alarm


@router.get("/alarms", response_model=Page[AlarmOut], tags=["alarms"])
def list_alarms(
    db: DB, _: AnyUser,
    severity: Severity | None = None,
    node_type: NodeType | None = None,
    acknowledged: bool | None = None,
    q: Annotated[str | None, Query(max_length=64, description="search node/code/text")] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    per_page: Annotated[int, Query(ge=1)] = 50,
    sort: Annotated[str, Query(pattern="^(raised_at|severity|node)$")] = "raised_at",
    order: Annotated[str, Query(pattern="^(asc|desc)$")] = "desc",
):
    per_page = min(per_page, get_settings().max_page_size)        # unrestricted consumption guard
    stmt = select(Alarm).where(Alarm.is_deleted.is_(False))
    if severity:
        stmt = stmt.where(Alarm.severity == severity.value)
    if node_type:
        stmt = stmt.where(Alarm.node_type == node_type.value)
    if acknowledged is not None:
        stmt = stmt.where(Alarm.acknowledged.is_(acknowledged))
    if q:
        like = f"%{q}%"
        stmt = stmt.where(Alarm.node.ilike(like) | Alarm.code.ilike(like) | Alarm.text.ilike(like))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    col = SORT_FIELDS[sort]
    stmt = stmt.order_by(col.asc() if order == "asc" else col.desc(), Alarm.id.desc())
    items = db.scalars(stmt.offset((page - 1) * per_page).limit(per_page)).all()
    return Page[AlarmOut](items=items, page=page, per_page=per_page, total=total)


@router.post("/alarms", response_model=AlarmOut, status_code=201, tags=["alarms"])
def raise_alarm(payload: AlarmIn, db: DB, _: Engineer):
    alarm = Alarm(**payload.model_dump(mode="json"))
    db.add(alarm)
    db.commit()
    db.refresh(alarm)
    return alarm


@router.get("/alarms/{alarm_id}", response_model=AlarmOut, tags=["alarms"])
def get_alarm(alarm_id: int, db: DB, _: AnyUser):
    return _get_alarm(db, alarm_id)


@router.patch("/alarms/{alarm_id}/ack", response_model=AlarmOut, tags=["alarms"])
def acknowledge_alarm(alarm_id: int, db: DB, user: Engineer):
    alarm = _get_alarm(db, alarm_id)
    alarm.acknowledged, alarm.acked_by = True, user.sub
    db.commit()
    return alarm


@router.delete("/alarms/{alarm_id}", status_code=204, tags=["alarms"])
def delete_alarm(alarm_id: int, db: DB, _: Engineer):
    _get_alarm(db, alarm_id).is_deleted = True                    # soft delete keeps audit history
    db.commit()


# ---------------------------------------------------------------- KPIs
@router.get("/kpis/{node}", response_model=list[KpiOut], tags=["kpis"])
def latest_kpis(node: str, db: DB, _: AnyUser):
    latest = (select(Kpi.name, func.max(Kpi.measured_at).label("ts"))
              .where(Kpi.node == node).group_by(Kpi.name).subquery())
    rows = db.scalars(select(Kpi).join(latest, (Kpi.name == latest.c.name) & (Kpi.measured_at == latest.c.ts))
                      .where(Kpi.node == node).order_by(Kpi.name)).all()
    if not rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No KPIs for node")
    return rows


# ---------------------------------------------------------------- proposals (human-in-the-loop)
@router.post("/proposals", response_model=ProposalOut, status_code=201, tags=["proposals"])
def propose_action(payload: ProposalIn, db: DB, user: AgentOrEngineer):
    _get_alarm(db, payload.alarm_id)
    proposal = Proposal(**payload.model_dump(), proposed_by=user.sub)
    db.add(proposal)
    db.commit()
    db.refresh(proposal)
    return proposal


@router.get("/proposals", response_model=list[ProposalOut], tags=["proposals"])
def list_proposals(db: DB, _: AnyUser,
                   status_filter: Annotated[str, Query(alias="status", pattern="^(pending|approved|rejected)$")] = "pending"):
    return db.scalars(select(Proposal).where(Proposal.status == status_filter).order_by(Proposal.id)).all()


def _decide(db: Session, proposal_id: int, user: CurrentUser, decision: str) -> Proposal:
    proposal = db.get(Proposal, proposal_id)
    if proposal is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Proposal not found")
    if proposal.status != "pending":
        raise HTTPException(status.HTTP_409_CONFLICT, f"Proposal already {proposal.status}")
    if proposal.proposed_by == user.sub:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Four-eyes rule: cannot decide your own proposal")
    proposal.status, proposal.decided_by = decision, user.sub
    db.commit()
    return proposal


@router.post("/proposals/{proposal_id}/approve", response_model=ProposalOut, tags=["proposals"])
def approve(proposal_id: int, db: DB, user: Engineer):
    return _decide(db, proposal_id, user, "approved")


@router.post("/proposals/{proposal_id}/reject", response_model=ProposalOut, tags=["proposals"])
def reject(proposal_id: int, db: DB, user: Engineer):
    return _decide(db, proposal_id, user, "rejected")
