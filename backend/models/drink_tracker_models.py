"""Typed, client-neutral contract for shared Drink Tracker records."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Generic, Literal, TypeVar
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

T = TypeVar("T")


class Envelope(BaseModel, Generic[T]):
    success: bool = True
    data: T


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    limit: int
    offset: int


class Input(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    @field_validator("consumed_at", "onset_at", check_fields=False)
    @classmethod
    def timezone_required(cls, value):
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("Timestamp must include a time zone offset")
        return value

    @field_validator("ingredients", "symptoms", "body_areas", "treatments", check_fields=False)
    @classmethod
    def bounded_items(cls, values):
        if len(values) > 30 or any(not value.strip() or len(value) > 200 for value in values):
            raise ValueError("Use at most 30 non-empty items of up to 200 characters")
        return [value.strip() for value in values]


class DrinkCreate(Input):
    name: str = Field(min_length=1, max_length=200)
    consumed_at: datetime
    drink_type: str | None = Field(None, max_length=100)
    brand: str | None = Field(None, max_length=200)
    quantity: Decimal = Field(Decimal("1"), gt=0, le=10000, max_digits=10, decimal_places=2)
    quantity_unit: Literal["serving", "ml", "oz"] = "serving"
    abv: Decimal | None = Field(None, ge=0, le=100, max_digits=5, decimal_places=2)
    ingredients: list[str] = Field(default_factory=list)
    notes: str | None = Field(None, max_length=10000)


class DrinkPatch(DrinkCreate):
    name: str | None = Field(None, min_length=1, max_length=200)
    consumed_at: datetime | None = None
    quantity: Decimal | None = Field(None, gt=0, le=10000, max_digits=10, decimal_places=2)
    quantity_unit: Literal["serving", "ml", "oz"] | None = None

    @field_validator("name", "consumed_at", "quantity", "quantity_unit")
    @classmethod
    def required_fields_cannot_be_cleared(cls, value):
        if value is None:
            raise ValueError("Required drink fields cannot be null")
        return value


class DrinkOut(DrinkCreate):
    id: UUID
    reaction_state: Literal["not_recorded", "no_reaction", "reaction"]
    reaction_count: int
    created_by: UUID | None
    updated_by: UUID | None
    created_at: datetime
    updated_at: datetime


class ReactionCreate(Input):
    severity: int = Field(ge=0, le=10)
    symptoms: list[str] = Field(default_factory=list)
    body_areas: list[str] = Field(default_factory=list)
    onset_at: datetime | None = None
    duration_minutes: int | None = Field(None, ge=0, le=525600)
    timing_relative_minutes: int | None = Field(None, ge=-525600, le=525600)
    treatments: list[str] = Field(default_factory=list)
    notes: str | None = Field(None, max_length=10000)
    drink_ids: list[UUID] = Field(default_factory=list, max_length=50)

    @field_validator("drink_ids")
    @classmethod
    def unique_drinks(cls, values):
        if len(values) != len(set(values)):
            raise ValueError("Duplicate drink IDs are not allowed")
        return values


class ReactionPatch(ReactionCreate):
    severity: int | None = Field(None, ge=0, le=10)

    @field_validator("severity")
    @classmethod
    def severity_cannot_be_cleared(cls, value):
        if value is None:
            raise ValueError("Severity cannot be null")
        return value


class ReactionOut(ReactionCreate):
    id: UUID
    created_by: UUID | None
    updated_by: UUID | None
    created_at: datetime
    updated_at: datetime


class PhotoOut(BaseModel):
    id: UUID
    reaction_id: UUID
    original_filename: str
    content_type: str
    byte_size: int
    uploaded_at: datetime
    original_url: str
    thumbnail_url: str


class Assessment(Input):
    no_reaction: bool


class Summary(BaseModel):
    start_date: str
    end_date: str
    drink_count: int
    drinking_days: int
    reaction_count: int
    drinks_with_reaction: int
    explicit_no_reaction_count: int
    not_recorded_count: int
    average_recorded_severity: float | None
