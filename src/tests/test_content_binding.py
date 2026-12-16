import pytest

from pydantic import ValidationError

from editing.models import (
    EditableContent,
    EditableContact,
    EditableService,
    OpeningHoursEntry,
)

from editing.bindings import (
    BindingType,
    ContentBinding,
    EditingPlan,
    get_editable_field_paths,
)


@pytest.fixture
def content():
    return EditableContent(
        services=[
            EditableService(
                id="stage-1",
                name="Stage 1",
                price="350 €",
            ),
        ],
        contact=EditableContact(
            phone="954123456",
            email="info@example.com",
            whatsapp="+34954123456",
        ),
        opening_hours=[
            OpeningHoursEntry(
                day="monday",
                hours="09:00 - 18:00",
            ),
        ],
    )


def test_create_content_binding():
    binding = ContentBinding(
        field_path="services.stage-1.price",
        selector=".service-card .price",
    )

    assert binding.binding_type == BindingType.TEXT


def test_get_editable_field_paths(content):
    paths = get_editable_field_paths(content)

    assert paths == {
        "services.stage-1.name",
        "services.stage-1.description",
        "services.stage-1.price",
        "contact.phone",
        "contact.whatsapp",
        "contact.email",
        "contact.address",
        "opening_hours.monday.hours",
    }


def test_create_editing_plan(content):
    plan = EditingPlan(
        content=content,
        bindings=[
            ContentBinding(
                field_path="services.stage-1.price",
                selector=".price",
            ),
        ],
    )

    assert len(plan.bindings) == 1
    assert plan.content == content


def test_same_field_multiple_bindings(content):
    plan = EditingPlan(
        content=content,
        bindings=[
            ContentBinding(
                field_path="contact.phone",
                selector="#footer-phone",
            ),
            ContentBinding(
                field_path="contact.phone",
                selector="#contact-phone",
            ),
            ContentBinding(
                field_path="contact.phone",
                selector="#call-button",
                binding_type=BindingType.TEL,
            ),
        ],
    )

    assert len(plan.bindings) == 3


def test_text_and_href_on_same_element(content):
    plan = EditingPlan(
        content=content,
        bindings=[
            ContentBinding(
                field_path="contact.phone",
                selector="#phone-link",
                binding_type=BindingType.TEXT,
            ),
            ContentBinding(
                field_path="contact.phone",
                selector="#phone-link",
                binding_type=BindingType.TEL,
            ),
        ],
    )

    assert len(plan.bindings) == 2


@pytest.mark.parametrize(
    "field_path",
    [
        "hero.slogan",
        "design.color",
        "services.unknown.price",
        "services.stage-1.image",
        "opening_hours.tuesday.hours",
    ],
)
def test_rejects_unknown_field_path(
    content,
    field_path,
):
    with pytest.raises(
        ValidationError,
        match="Unknown editable field",
    ):
        EditingPlan(
            content=content,
            bindings=[
                ContentBinding(
                    field_path=field_path,
                    selector="#element",
                ),
            ],
        )


def test_rejects_duplicate_binding_target(content):
    with pytest.raises(
        ValidationError,
        match="Duplicate binding target",
    ):
        EditingPlan(
            content=content,
            bindings=[
                ContentBinding(
                    field_path="contact.phone",
                    selector="#element",
                ),
                ContentBinding(
                    field_path="contact.email",
                    selector="#element",
                ),
            ],
        )


@pytest.mark.parametrize(
    ("binding_type", "field_path"),
    [
        (BindingType.TEL, "contact.phone"),
        (BindingType.MAILTO, "contact.email"),
        (BindingType.WHATSAPP, "contact.whatsapp"),
    ],
)
def test_valid_link_bindings(
    binding_type,
    field_path,
):
    binding = ContentBinding(
        field_path=field_path,
        selector="#link",
        binding_type=binding_type,
    )

    assert binding.binding_type == binding_type


@pytest.mark.parametrize(
    ("binding_type", "field_path"),
    [
        (BindingType.TEL, "contact.email"),
        (BindingType.MAILTO, "contact.phone"),
        (BindingType.WHATSAPP, "contact.address"),
    ],
)
def test_rejects_incompatible_binding_type(
    binding_type,
    field_path,
):
    with pytest.raises(
        ValidationError,
        match="require field",
    ):
        ContentBinding(
            field_path=field_path,
            selector="#link",
            binding_type=binding_type,
        )


def test_editing_plan_serialization(content):
    plan = EditingPlan(
        content=content,
        bindings=[
            ContentBinding(
                field_path="contact.email",
                selector="#email",
                binding_type=BindingType.MAILTO,
            ),
        ],
    )

    restored = EditingPlan.model_validate_json(
        plan.model_dump_json(),
    )

    assert restored == plan


@pytest.mark.parametrize(
    "service_id",
    ["stage.1", "stage 1", "stage/1"],
)
def test_rejects_ambiguous_service_ids(service_id):
    with pytest.raises(ValidationError):
        EditableService(
            id=service_id,
            name="Stage 1",
        )


def test_service_id_is_immutable():
    service = EditableService(
        id="stage-1",
        name="Stage 1",
    )

    with pytest.raises(ValidationError):
        service.id = "stage-2"