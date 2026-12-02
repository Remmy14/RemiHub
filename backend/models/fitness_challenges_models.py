from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Request(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)


class ChallengeCreate(Request):
    name: str = Field(min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=4000)
    challenge_type: Literal["cumulative_distance"]
    activity: str = Field(min_length=1, max_length=100)
    start_date: date
    deadline: date
    target_distance_miles: Decimal = Field(gt=0, le=100000, decimal_places=2)
    participant_ids: list[UUID] = Field(min_length=1)

    @model_validator(mode="after")
    def dates_valid(self):
        if self.deadline < self.start_date:
            raise ValueError("Deadline must be on or after start date")
        return self


class ChallengeUpdate(Request):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=4000)
    activity: str | None = Field(default=None, min_length=1, max_length=100)
    start_date: date | None = None
    deadline: date | None = None
    target_distance_miles: Decimal | None = Field(default=None, gt=0, le=100000, decimal_places=2)


class ParticipantsReplace(Request):
    participant_ids: list[UUID] = Field(min_length=1)


class EntryCreate(Request):
    activity_date: date
    distance_miles: Decimal = Field(gt=0, le=100000, decimal_places=2)
    duration_seconds: int | None = Field(default=None, gt=0, le=864000)
    notes: str | None = Field(default=None, max_length=4000)


class EntryUpdate(Request):
    activity_date: date | None = None
    distance_miles: Decimal | None = Field(default=None, gt=0, le=100000, decimal_places=2)
    duration_seconds: int | None = Field(default=None, gt=0, le=864000)
    notes: str | None = Field(default=None, max_length=4000)
