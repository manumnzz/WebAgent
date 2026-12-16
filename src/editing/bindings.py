from enum import StrEnum

from pydantic import Field, model_validator

from editing.models import (
    EditingModel,
    EditableContent,
)


class BindingType(StrEnum):
    TEXT = "text"
    TEL = "tel"
    MAILTO = "mailto"
    WHATSAPP = "whatsapp"


class ContentBinding(EditingModel):
    field_path: str = Field(
        min_length=1,
        max_length=250,
    )

    selector: str = Field(
        min_length=1,
        max_length=500,
    )

    binding_type: BindingType = BindingType.TEXT

    @model_validator(mode="after")
    def validate_binding_type(self):
        allowed_fields = {
            BindingType.TEL: "contact.phone",
            BindingType.MAILTO: "contact.email",
            BindingType.WHATSAPP: "contact.whatsapp",
        }

        expected_field = allowed_fields.get(
            self.binding_type,
        )

        if (
            expected_field is not None
            and self.field_path != expected_field
        ):
            raise ValueError(
                f"{self.binding_type.value} bindings "
                f"require field '{expected_field}'."
            )

        return self


def get_editable_field_paths(
    content: EditableContent,
) -> set[str]:
    paths = {
        "contact.phone",
        "contact.whatsapp",
        "contact.email",
        "contact.address",
    }

    for service in content.services:
        prefix = f"services.{service.id}"

        paths.update({
            f"{prefix}.name",
            f"{prefix}.description",
            f"{prefix}.price",
        })

    for entry in content.opening_hours:
        paths.add(
            f"opening_hours.{entry.day}.hours"
        )

    return paths


class EditingPlan(EditingModel):
    content: EditableContent

    bindings: list[ContentBinding] = Field(
        default_factory=list,
    )

    @model_validator(mode="after")
    def validate_field_paths(self):
        allowed_paths = get_editable_field_paths(
            self.content,
        )

        for binding in self.bindings:
            if binding.field_path not in allowed_paths:
                raise ValueError(
                    "Unknown editable field: "
                    f"{binding.field_path}"
                )

        return self

    @model_validator(mode="after")
    def validate_binding_targets(self):
        targets = set()

        for binding in self.bindings:
            attribute = (
                "text"
                if binding.binding_type == BindingType.TEXT
                else "href"
            )

            target = (
                binding.selector,
                attribute,
            )

            if target in targets:
                raise ValueError(
                    "Duplicate binding target: "
                    f"{binding.selector} ({attribute})"
                )

            targets.add(target)

        return self