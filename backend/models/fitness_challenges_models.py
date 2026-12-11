from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator


class Request(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)


class ChallengeCreate(Request):
    name: str = Field(min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=4000)
    challenge_type: Literal["cumulative_distance", "weekly_workouts", "percentage_weight_loss", "cumulative_steps"]
    activity: str | None = Field(default=None, min_length=1, max_length=100)
    activity_description: str | None = Field(default=None, max_length=4000)
    start_date: date
    deadline: date
    target_distance_miles: Decimal | None = Field(default=None, gt=0, le=100000, decimal_places=2)
    required_workouts_per_week: int | None = Field(default=None, ge=1, le=1000)
    weekly_checkin_day: int | None = Field(default=None, ge=0, le=6)
    target_weight_loss_percent: Decimal | None = Field(default=None, gt=0, le=100, decimal_places=2)
    competition_mode: Literal["most_steps", "first_to_goal"] | None = None
    target_steps: StrictInt | None = Field(default=None, ge=1, le=2147483647)
    participant_ids: list[UUID] = Field(min_length=1)

    @model_validator(mode="after")
    def dates_valid(self):
        if self.deadline < self.start_date:
            raise ValueError("Deadline must be on or after start date")
        if self.challenge_type == "cumulative_distance":
            if self.activity is None or self.target_distance_miles is None or self.required_workouts_per_week is not None or self.activity_description is not None or self.weekly_checkin_day is not None or self.target_weight_loss_percent is not None or self.competition_mode is not None or self.target_steps is not None:
                raise ValueError("Distance challenges require activity and target distance only")
        elif self.challenge_type == "weekly_workouts":
            if self.target_distance_miles is not None or self.required_workouts_per_week is None or self.activity is not None or self.weekly_checkin_day is not None or self.target_weight_loss_percent is not None or self.competition_mode is not None or self.target_steps is not None:
                raise ValueError("Weekly workouts require a weekly goal and optional activity description")
        elif self.challenge_type == "cumulative_steps":
            if (self.competition_mode is None or (self.competition_mode == "first_to_goal" and self.target_steps is None)
                    or self.activity is not None or self.activity_description is not None or self.target_distance_miles is not None
                    or self.required_workouts_per_week is not None or self.weekly_checkin_day is not None
                    or self.target_weight_loss_percent is not None):
                raise ValueError("Steps challenges require a competition mode and a goal for first to goal")
        elif (self.weekly_checkin_day is None or self.activity is not None or self.activity_description is not None
              or self.target_distance_miles is not None or self.required_workouts_per_week is not None
              or self.competition_mode is not None or self.target_steps is not None):
            raise ValueError("Weight challenges require a weekly check-in day and optional percentage goal")
        return self


class ChallengeUpdate(Request):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=4000)
    activity: str | None = Field(default=None, min_length=1, max_length=100)
    activity_description: str | None = Field(default=None, max_length=4000)
    start_date: date | None = None
    deadline: date | None = None
    target_distance_miles: Decimal | None = Field(default=None, gt=0, le=100000, decimal_places=2)
    required_workouts_per_week: int | None = Field(default=None, ge=1, le=1000)
    weekly_checkin_day: int | None = Field(default=None, ge=0, le=6)
    target_weight_loss_percent: Decimal | None = Field(default=None, gt=0, le=100, decimal_places=2)
    competition_mode: Literal["most_steps", "first_to_goal"] | None = None
    target_steps: StrictInt | None = Field(default=None, ge=1, le=2147483647)


class ParticipantsReplace(Request):
    participant_ids: list[UUID] = Field(min_length=1)


class EntryCreate(Request):
    activity_date: date
    distance_miles: Decimal | None = Field(default=None, gt=0, le=100000, decimal_places=2)
    step_count: StrictInt | None = Field(default=None, ge=0, le=2147483647)
    workout_details: str | None = Field(default=None, max_length=4000)
    duration_seconds: int | None = Field(default=None, gt=0, le=864000)
    notes: str | None = Field(default=None, max_length=4000)


class EntryUpdate(Request):
    activity_date: date | None = None
    distance_miles: Decimal | None = Field(default=None, gt=0, le=100000, decimal_places=2)
    step_count: StrictInt | None = Field(default=None, ge=0, le=2147483647)
    workout_details: str | None = Field(default=None, max_length=4000)
    duration_seconds: int | None = Field(default=None, gt=0, le=864000)
    notes: str | None = Field(default=None, max_length=4000)


class WeighinCreate(Request):
    checkin_date: date
    weight_lb: Decimal = Field(gt=0, le=1000, decimal_places=2)


class WeighinUpdate(Request):
    checkin_date: date | None = None
    weight_lb: Decimal | None = Field(default=None, gt=0, le=1000, decimal_places=2)


class WeightConsent(Request):
    share_percentage: bool
    share_current_weight: bool = False
    share_absolute_change: bool = False


class WeightPhotoSharing(Request):
    share_photo: bool
