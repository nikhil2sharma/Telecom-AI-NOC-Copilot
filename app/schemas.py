"""Pydantic models = request validation + response serialization + OpenAPI docs."""
from datetime import datetime
from enum import Enum
from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


class Severity(str, Enum):
    critical = "critical"
    major = "major"
    minor = "minor"
    warning = "warning"


class NodeType(str, Enum):
    MME = "MME"
    SGW = "SGW"
    PGW = "PGW"
    AMF = "AMF"
    SMF = "SMF"
    UPF = "UPF"


class Page(BaseModel, Generic[T]):
    items: list[T]
    page: int
    per_page: int
    total: int


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class AlarmIn(BaseModel):
    node: str = Field(min_length=1, max_length=64, examples=["MME-LAB-01"])
    node_type: NodeType
    code: str = Field(min_length=1, max_length=32, examples=["S1-LINK-DOWN"])
    severity: Severity
    text: str = Field(min_length=1, max_length=500)


class AlarmOut(AlarmIn):
    model_config = ConfigDict(from_attributes=True)
    id: int
    raised_at: datetime
    acknowledged: bool
    acked_by: str | None = None


class KpiOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    node: str
    name: str
    value: float
    measured_at: datetime


class ProposalIn(BaseModel):
    alarm_id: int
    action: str = Field(min_length=3, max_length=200, examples=["Restart S1 link on MME-LAB-01"])
    reason: str = Field(min_length=3, max_length=1000)


class ProposalOut(ProposalIn):
    model_config = ConfigDict(from_attributes=True)
    id: int
    status: str
    proposed_by: str
    decided_by: str | None = None
    created_at: datetime
