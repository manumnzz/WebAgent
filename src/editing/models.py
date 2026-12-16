from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)


class EditingModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
        validate_assignment=True,
    )


class EditableService(EditingModel):
    id: str = Field(
        min_length=1,
        max_length=100,
        pattern=r"^[a-zA-Z0-9_-]+$",
        frozen=True,
    )
    name: str = Field(min_length=1, max_length=150)
    description: str | None = Field(
        default=None,
        max_length=1000,
    )
    price: str | None = Field(
        default=None,
        max_length=100,
    )


class EditableContact(EditingModel):
    phone: str | None = Field(
        default=None,
        max_length=50,
    )
    whatsapp: str | None = Field(
        default=None,
        max_length=50,
    )
    email: str | None = Field(
        default=None,
        max_length=254,
    )
    address: str | None = Field(
        default=None,
        max_length=500,
    )


class OpeningHoursEntry(EditingModel):
    day: Literal[
        "monday",
        "tuesday",
        "wednesday",
        "thursday",
        "friday",
        "saturday",
        "sunday",
    ]

    hours: str = Field(
        min_length=1,
        max_length=150,
    )


class EditableContent(EditingModel):
    schema_version: Literal["1.0"] = "1.0"

    services: list[EditableService] = Field(
        default_factory=list,
    )

    contact: EditableContact = Field(
        default_factory=EditableContact,
    )

    opening_hours: list[OpeningHoursEntry] = Field(
        default_factory=list,
    )

    @model_validator(mode="after")
    def validate_unique_service_ids(self):
        service_ids = [
            service.id
            for service in self.services
        ]

        if len(service_ids) != len(set(service_ids)):
            raise ValueError(
                "Service IDs must be unique."
            )

        return self

    @model_validator(mode="after")
    def validate_unique_opening_days(self):
        days = [
            entry.day
            for entry in self.opening_hours
        ]

        if len(days) != len(set(days)):
            raise ValueError(
                "Opening hours days must be unique."
            )

        return self