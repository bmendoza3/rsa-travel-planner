import re
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, ValidationInfo, field_validator, model_validator

MAX_BUDGET = Decimal("9999999999.99")
_BUDGET_RE = re.compile(r"^(0|[1-9][0-9]*)(\.[0-9]{1,2})?$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _parse_date(value: str) -> date:
    if not _DATE_RE.match(value):
        raise ValueError("must be a date in YYYY-MM-DD format")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("must be a valid calendar date") from exc


class LoginRequest(BaseModel):
    email: str = Field(min_length=1, max_length=254)
    password: str = Field(min_length=1, max_length=256)


class TripCreate(BaseModel):
    name: str
    destinations: list[str] = Field(min_length=1, max_length=10)
    startsOn: str  # noqa: N815
    endsOn: str  # noqa: N815
    budget: str

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = v.strip()
        if not 1 <= len(v) <= 120:
            raise ValueError("must be between 1 and 120 characters")
        return v

    @field_validator("destinations")
    @classmethod
    def _destinations(cls, v: list[str]) -> list[str]:
        cleaned = [d.strip() for d in v]
        if any(not d or len(d) > 200 for d in cleaned):
            raise ValueError("each destination must be 1-200 non-blank characters")
        return cleaned

    @field_validator("startsOn")
    @classmethod
    def _starts(cls, v: str) -> str:
        _parse_date(v)
        return v

    @field_validator("endsOn")
    @classmethod
    def _ends(cls, v: str, info: ValidationInfo) -> str:
        end = _parse_date(v)
        start_raw = info.data.get("startsOn")
        if start_raw is not None and end < _parse_date(start_raw):
            raise ValueError("must be on or after startsOn")
        return v

    @field_validator("budget")
    @classmethod
    def _budget(cls, v: str) -> str:
        if not _BUDGET_RE.match(v):
            raise ValueError(
                "must be a non-negative USD amount with at most 2 decimals, e.g. 1500.00"
            )
        if Decimal(v) > MAX_BUDGET:
            raise ValueError("exceeds the maximum supported budget (9999999999.99)")
        return v


class TripUpdate(BaseModel):
    """Partial update; every provided field is validated exactly like on creation."""

    name: str | None = None
    destinations: list[str] | None = Field(default=None, min_length=1, max_length=10)
    startsOn: str | None = None  # noqa: N815
    endsOn: str | None = None  # noqa: N815
    budget: str | None = None

    @model_validator(mode="after")
    def _not_empty(self) -> "TripUpdate":
        if not self.model_fields_set:
            raise ValueError("provide at least one field to update")
        if any(getattr(self, f) is None for f in self.model_fields_set):
            raise ValueError("null is not allowed")
        return self

    @field_validator("name")
    @classmethod
    def _name(cls, v: str | None) -> str | None:
        return None if v is None else TripCreate._name(v)

    @field_validator("destinations")
    @classmethod
    def _destinations(cls, v: list[str] | None) -> list[str] | None:
        return None if v is None else TripCreate._destinations(v)

    @field_validator("startsOn")
    @classmethod
    def _starts(cls, v: str | None) -> str | None:
        if v is not None:
            _parse_date(v)
        return v

    @field_validator("endsOn")
    @classmethod
    def _ends(cls, v: str | None, info: ValidationInfo) -> str | None:
        if v is None:
            return v
        end = _parse_date(v)
        start_raw = info.data.get("startsOn")
        if start_raw is not None and end < _parse_date(start_raw):
            raise ValueError("must be on or after startsOn")
        return v

    @field_validator("budget")
    @classmethod
    def _budget(cls, v: str | None) -> str | None:
        return None if v is None else TripCreate._budget(v)


class MemberAdd(BaseModel):
    email: str = Field(min_length=1, max_length=254)
    role: Literal["editor", "viewer"]


class MemberRoleUpdate(BaseModel):
    role: Literal["editor", "viewer"]
