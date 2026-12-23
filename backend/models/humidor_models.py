"""Shared Humidor API input contracts."""
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class CigarInput(Input):
    brand: str = Field(min_length=1, max_length=200)
    name: str = Field(min_length=1, max_length=200)
    line: str | None = Field(None, max_length=200)
    vitola: str | None = Field(None, max_length=200)
    length: str | None = Field(None, max_length=100)
    ring: int | None = Field(None, ge=1, le=100)
    wrapper: str | None = Field(None, max_length=200)
    binder: str | None = Field(None, max_length=200)
    filler: str | None = Field(None, max_length=200)
    origin: str | None = Field(None, max_length=200)
    strength: str | None = Field(None, max_length=100)
    flavors: list[str] = Field(default_factory=list, max_length=30)
    provider: str | None = None
    source_id: str | None = Field(None, max_length=300)
    source_url: str | None = Field(None, max_length=2048)
    source_edited: bool = False


class LocationInput(Input):
    name: str = Field(min_length=1, max_length=200)
    travel: bool = False
    notes: str | None = Field(None, max_length=10000)


class AddInput(Input):
    cigar_id: UUID
    location_id: UUID
    quantity: int = Field(ge=1, le=100000)
    acquired_on: date
    placed_at: datetime
    notes: str | None = Field(None, max_length=10000)


class MovementInput(Input):
    placement_id: UUID
    quantity: int = Field(ge=1, le=100000)
    occurred_at: datetime
    notes: str | None = Field(None, max_length=10000)


class TransferInput(MovementInput):
    destination_id: UUID


class AdjustInput(Input):
    placement_id: UUID
    delta: int = Field(ge=-100000, le=100000)
    occurred_at: datetime
    notes: str = Field(min_length=1, max_length=10000)


class SmokeInput(Input):
    idempotency_key: UUID
    placement_id: UUID
    smoked_at: datetime
    rating: Decimal = Field(ge=0, le=10, decimal_places=1)
    tasting_notes: str | None = Field(None, max_length=10000)
    flavors: list[str] = Field(default_factory=list, max_length=30)
    other_notes: str | None = Field(None, max_length=10000)
