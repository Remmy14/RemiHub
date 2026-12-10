"""Input contract for the shared Christmas Planner."""
from __future__ import annotations

from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


Money = Decimal
GiftStatus = Literal["Idea", "Purchased", "Delivered", "Wrapped"]


class Input(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class YearCreate(Input):
    year: int = Field(ge=1900, le=9999)
    copy_from_year: int | None = Field(None, ge=1900, le=9999)


class RecipientCreate(Input):
    name: str = Field(min_length=1, max_length=200)
    is_child: bool = False
    sort_order: int = 0


class RecipientPatch(Input):
    name: str | None = Field(None, min_length=1, max_length=200)
    is_child: bool | None = None
    is_complete: bool | None = None
    sort_order: int | None = None

    @model_validator(mode="after")
    def nonnull_columns(self):
        if any(getattr(self, key) is None for key in self.model_fields_set):
            raise ValueError("Recipient fields cannot be null")
        return self


class SectionCreate(Input):
    name: str = Field(min_length=1, max_length=120)
    budget: Money = Field(Decimal("0"), ge=0, max_digits=12, decimal_places=2)
    sort_order: int = 0


class SectionPatch(Input):
    name: str | None = Field(None, min_length=1, max_length=120)
    budget: Money | None = Field(None, ge=0, max_digits=12, decimal_places=2)
    sort_order: int | None = None

    @model_validator(mode="after")
    def nonnull_columns(self):
        if any(getattr(self, key) is None for key in self.model_fields_set):
            raise ValueError("Section fields cannot be null")
        return self


class GiftCreate(Input):
    section_id: UUID
    name: str = Field(min_length=1, max_length=300)
    status: GiftStatus = "Idea"
    estimated_cost: Money | None = Field(None, ge=0, max_digits=12, decimal_places=2)
    actual_cost: Money | None = Field(None, ge=0, max_digits=12, decimal_places=2)
    product_link: str | None = Field(None, max_length=2048)
    retailer: str | None = Field(None, max_length=200)
    notes: str | None = Field(None, max_length=20000)
    hiding_location: str | None = Field(None, max_length=500)
    purchased_by_user_id: UUID | None = None


class GiftPatch(Input):
    recipient_id: UUID | None = None
    section_id: UUID | None = None
    name: str | None = Field(None, min_length=1, max_length=300)
    status: GiftStatus | None = None
    estimated_cost: Money | None = Field(None, ge=0, max_digits=12, decimal_places=2)
    actual_cost: Money | None = Field(None, ge=0, max_digits=12, decimal_places=2)
    product_link: str | None = Field(None, max_length=2048)
    retailer: str | None = Field(None, max_length=200)
    notes: str | None = Field(None, max_length=20000)
    hiding_location: str | None = Field(None, max_length=500)
    purchased_by_user_id: UUID | None = None

    @model_validator(mode="after")
    def nonnull_columns(self):
        required = {"recipient_id", "section_id", "name", "status"}
        if any(getattr(self, key) is None for key in self.model_fields_set & required):
            raise ValueError("Gift identity, name and status cannot be null")
        return self
