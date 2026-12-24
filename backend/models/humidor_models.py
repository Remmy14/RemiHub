"""Shared Humidor API input contracts."""
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, field_validator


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
    appearance: Decimal = Field(ge=0, le=10)
    construction: Decimal = Field(ge=0, le=10)
    draw: Decimal = Field(ge=0, le=10)
    burn: Decimal = Field(ge=0, le=10)
    flavor: Decimal = Field(ge=0, le=10)
    overall_experience: Decimal = Field(ge=0, le=10)

    @field_validator('appearance', 'construction', 'draw', 'burn', 'flavor', 'overall_experience')
    @classmethod
    def half_step(cls, value: Decimal) -> Decimal:
        if not value.is_finite() or value * 2 != (value * 2).to_integral_value():
            raise ValueError('Use a 0.5 increment')
        return value
    tasting_notes: str | None = Field(None, max_length=10000)
    flavors: list[str] = Field(default_factory=list, max_length=30)
    other_notes: str | None = Field(None, max_length=10000)
