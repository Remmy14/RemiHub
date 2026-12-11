"""Client-neutral contracts for the shared Drink Tracker V2 journal."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Generic, Literal, TypeVar
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

T = TypeVar('T')

class Envelope(BaseModel, Generic[T]):
    success: bool = True
    data: T

class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    limit: int
    offset: int

class Input(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra='forbid')

    @field_validator('consumed_at', 'occurred_at', 'onset_at', check_fields=False)
    @classmethod
    def timezone_required(cls, value):
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError('Timestamp must include a time zone offset')
        return value

    @field_validator('ingredients', 'mixers', 'body_areas', check_fields=False)
    @classmethod
    def bounded_items(cls, values):
        if len(values) > 30 or any(not value.strip() or len(value) > 200 for value in values):
            raise ValueError('Use at most 30 non-empty items of up to 200 characters')
        return [value.strip() for value in values]

    @field_validator('symptom_ids', 'consumption_ids', check_fields=False)
    @classmethod
    def unique_ids(cls, values):
        if len(values) != len(set(values)):
            raise ValueError('Duplicate IDs are not allowed')
        return values

class DrinkCreate(Input):
    name: str = Field(min_length=1, max_length=200)
    brand: str | None = Field(None, max_length=200)
    drink_type: str | None = Field(None, max_length=100)
    abv: Decimal | None = Field(None, ge=0, le=100, max_digits=5, decimal_places=2)
    ingredients: list[str] = Field(default_factory=list)
    mixers: list[str] = Field(default_factory=list)
    notes: str | None = Field(None, max_length=10000)

class DrinkPatch(DrinkCreate):
    name: str | None = Field(None, min_length=1, max_length=200)

    @field_validator('name')
    @classmethod
    def name_required(cls, value):
        if value is None:
            raise ValueError('Name cannot be null')
        return value

class DrinkOut(DrinkCreate):
    id: UUID
    archived_at: datetime | None
    created_at: datetime
    updated_at: datetime

class ConsumptionCreate(Input):
    drink_id: UUID
    consumed_at: datetime
    quantity: Decimal = Field(Decimal('1'), gt=0, le=10000, max_digits=10, decimal_places=2)
    quantity_unit: Literal['serving', 'ml', 'oz'] = 'serving'
    notes: str | None = Field(None, max_length=10000)

class ConsumptionPatch(Input):
    consumed_at: datetime | None = None
    quantity: Decimal | None = Field(None, gt=0, le=10000, max_digits=10, decimal_places=2)
    quantity_unit: Literal['serving', 'ml', 'oz'] | None = None
    notes: str | None = Field(None, max_length=10000)

    @field_validator('consumed_at', 'quantity', 'quantity_unit')
    @classmethod
    def nonnullable(cls, value):
        if value is None:
            raise ValueError('Required field cannot be null')
        return value

class ConsumptionOut(ConsumptionCreate):
    id: UUID
    drink_snapshot: dict
    reaction_state: Literal['not_recorded', 'no_reaction', 'reaction']
    reaction_count: int
    created_at: datetime
    updated_at: datetime

class SymptomCreate(Input):
    name: str = Field(min_length=1, max_length=200)

class SymptomOut(SymptomCreate):
    id: UUID

class ReactionCreate(Input):
    occurred_at: datetime
    severity: int = Field(ge=0, le=10)
    onset_at: datetime | None = None
    duration_minutes: int | None = Field(None, ge=0, le=525600)
    body_areas: list[str] = Field(default_factory=list)
    treatment: str | None = Field(None, max_length=10000)
    notes: str | None = Field(None, max_length=10000)
    symptom_ids: list[UUID] = Field(default_factory=list, max_length=30)
    consumption_ids: list[UUID] = Field(default_factory=list, max_length=50)

class ReactionPatch(Input):
    occurred_at: datetime | None = None
    severity: int | None = Field(None, ge=0, le=10)
    onset_at: datetime | None = None
    duration_minutes: int | None = Field(None, ge=0, le=525600)
    body_areas: list[str] | None = None
    treatment: str | None = Field(None, max_length=10000)
    notes: str | None = Field(None, max_length=10000)
    symptom_ids: list[UUID] | None = Field(None, max_length=30)
    consumption_ids: list[UUID] | None = Field(None, max_length=50)

    @field_validator('occurred_at', 'severity', 'body_areas', 'symptom_ids', 'consumption_ids')
    @classmethod
    def required_fields(cls, value):
        if value is None:
            raise ValueError('Required field cannot be null')
        return value

class ReactionOut(ReactionCreate):
    id: UUID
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
    maximum_recorded_severity: int | None
