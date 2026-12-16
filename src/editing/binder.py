import re

from dataclasses import dataclass

from bs4 import BeautifulSoup, Tag, NavigableString
from soupsieve import SelectorSyntaxError

from editing.models import EditableContent

from editing.bindings import (
    BindingType,
    ContentBinding,
    EditingPlan,
)


class BindingError(ValueError):
    pass


PROTECTED_TAGS = {
    "html",
    "head",
    "body",
    "script",
    "style",
    "template",
    "iframe",
    "svg",
    "noscript",
    "form",
    "input",
    "textarea",
    "select",
    "button",
}


@dataclass(frozen=True)
class ResolvedBinding:
    binding: ContentBinding
    element: Tag
    value: str


def get_field_value(
    content: EditableContent,
    field_path: str,
) -> str | None:

    parts = field_path.split(".")

    if len(parts) == 2 and parts[0] == "contact":
        return getattr(content.contact, parts[1])

    if len(parts) == 3 and parts[0] == "services":
        service_id = parts[1]
        field_name = parts[2]

        for service in content.services:
            if service.id == service_id:
                return getattr(service, field_name)

    if (
        len(parts) == 3
        and parts[0] == "opening_hours"
    ):
        day = parts[1]

        for entry in content.opening_hours:
            if entry.day == day:
                return entry.hours

    raise BindingError(
        f"Unknown field: {field_path}"
    )


def normalize_phone(value: str) -> str:
    normalized = re.sub(
        r"[\s().-]",
        "",
        value,
    )

    if not re.fullmatch(
        r"\+?[0-9]{3,15}",
        normalized,
    ):
        raise BindingError(
            "Invalid phone number."
        )

    return normalized


def format_binding_value(
    value: str | None,
    binding_type: BindingType,
) -> str:

    if binding_type == BindingType.TEXT:
        return value or ""

    if not value:
        raise BindingError(
            "Link bindings require a non-empty value."
        )

    if binding_type == BindingType.TEL:
        phone = normalize_phone(value)
        return f"tel:{phone}"

    if binding_type == BindingType.MAILTO:
        if not re.fullmatch(
            r"[A-Za-z0-9.!#$%&'*+/=_`{|}~-]+"
            r"@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",
            value,
        ):
            raise BindingError(
                "Invalid email address."
            )

        return f"mailto:{value}"

    if binding_type == BindingType.WHATSAPP:
        phone = normalize_phone(value)

        if not re.fullmatch(
            r"\+[1-9][0-9]{6,14}",
            phone,
        ):
            raise BindingError(
                "WhatsApp requires an international "
                "phone number with country prefix."
            )

        return f"https://wa.me/{phone[1:]}"

    raise BindingError(
        f"Unsupported binding type: {binding_type}"
    )


class ContentBinder:

    def apply(
        self,
        html: str,
        plan: EditingPlan,
    ) -> str:

        # Revalidate the complete plan, including
        # collections that may have been modified.
        plan = EditingPlan.model_validate(
            plan.model_dump(),
        )

        soup = BeautifulSoup(
            html,
            "html.parser",
        )

        resolved_bindings = self._resolve_bindings(
            soup,
            plan,
        )

        if not resolved_bindings:
            return html

        for resolved in resolved_bindings:
            self._apply_binding(resolved)

        return str(soup)

    def _resolve_bindings(
        self,
        soup: BeautifulSoup,
        plan: EditingPlan,
    ) -> list[ResolvedBinding]:

        resolved = []
        targets = set()

        for binding in plan.bindings:

            element = self._resolve_element(
                soup,
                binding.selector,
            )

            self._validate_element(
                element,
                binding,
            )

            target_type = (
                "text"
                if binding.binding_type == BindingType.TEXT
                else "href"
            )

            target = (
                id(element),
                target_type,
            )

            if target in targets:
                raise BindingError(
                    "Multiple bindings target "
                    "the same element and property."
                )

            targets.add(target)

            raw_value = get_field_value(
                plan.content,
                binding.field_path,
            )

            value = format_binding_value(
                raw_value,
                binding.binding_type,
            )

            resolved.append(
                ResolvedBinding(
                    binding=binding,
                    element=element,
                    value=value,
                )
            )

        return resolved

    def _resolve_element(
        self,
        soup: BeautifulSoup,
        selector: str,
    ) -> Tag:

        try:
            matches = soup.select(selector)

        except SelectorSyntaxError as error:
            raise BindingError(
                f"Invalid selector: {selector}"
            ) from error

        if not matches:
            raise BindingError(
                f"Selector matched no elements: "
                f"{selector}"
            )

        if len(matches) != 1:
            raise BindingError(
                f"Selector matched multiple elements: "
                f"{selector}"
            )

        return matches[0]

    def _validate_element(
        self,
        element: Tag,
        binding: ContentBinding,
    ) -> None:

        if element.name in PROTECTED_TAGS:
            raise BindingError(
                f"Protected element: {element.name}"
            )

        for parent in element.parents:
            if parent.name in {
                "head",
                "script",
                "style",
                "template",
                "iframe",
                "svg",
                "form",
                "noscript",
                "button",
            }:
                raise BindingError(
                    f"Protected ancestor: {parent.name}"
                )

        if binding.binding_type == BindingType.TEXT:

            if element.find(True) is not None:
                raise BindingError(
                    "Text bindings cannot replace "
                    "nested HTML elements."
                )

            return

        if element.name != "a":
            raise BindingError(
                "Link bindings require an anchor element."
            )

        href = element.get("href", "")

        expected_prefix = {
            BindingType.TEL: "tel:",
            BindingType.MAILTO: "mailto:",
            BindingType.WHATSAPP: "https://wa.me/",
        }[binding.binding_type]

        if not href.startswith(expected_prefix):
            raise BindingError(
                "Existing link does not match "
                "the requested binding type."
            )

        # Do not silently remove query parameters
        # used by an existing capability.
        if "?" in href or "#" in href:
            raise BindingError(
                "Links with additional parameters "
                "require specialized handling."
            )

    def _apply_binding(
        self,
        resolved: ResolvedBinding,
    ) -> None:

        element = resolved.element
        binding = resolved.binding

        if binding.binding_type == BindingType.TEXT:

            current_value = " ".join(
                element.get_text().split()
            )

            expected_value = " ".join(
                resolved.value.split()
            )

            if current_value != expected_value:
                element.clear()

                element.append(
                    NavigableString(resolved.value)
                )

            element["data-editable"] = (
                binding.field_path
            )

        else:
            element["href"] = resolved.value
            element["data-editable-href"] = binding.field_path

    def validate_initial_plan(
        self,
        html: str,
        plan: EditingPlan,
    ) -> None:

        plan = EditingPlan.model_validate(
            plan.model_dump(),
        )

        soup = BeautifulSoup(
            html,
            "html.parser",
        )

        resolved_bindings = self._resolve_bindings(
            soup,
            plan,
        )

        for resolved in resolved_bindings:

            binding = resolved.binding
            element = resolved.element

            if binding.binding_type == BindingType.TEXT:

                original_value = " ".join(
                    element.get_text().split()
                )

                expected_value = " ".join(
                    resolved.value.split()
                )

            else:
                original_value = element.get("href", "")
                expected_value = resolved.value

            if original_value != expected_value:
                raise BindingError(
                    "Initial binding changes approved content: "
                    f"{binding.field_path} "
                    f"at {binding.selector}. "
                    f"Expected {original_value!r}, "
                    f"received {expected_value!r}."
                )