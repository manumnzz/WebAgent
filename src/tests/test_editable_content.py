import pytest

from pydantic import ValidationError

from editing.models import (
    EditableService,
    EditableContact,
    OpeningHoursEntry,
    EditableContent,
)


@pytest.fixture
def editable_content():
    return EditableContent(
        services=[
            EditableService(
                id="stage-1",
                name="Stage 1",
                description="Engine optimization",
                price="350 €",
            ),
            EditableService(
                id="diagnostics",
                name="Diagnostics",
                price="80 €",
            ),
        ],
        contact=EditableContact(
            phone="954123456",
            email="info@example.com",
        ),
        opening_hours=[
            OpeningHoursEntry(
                day="monday",
                hours="09:00 - 18:00",
            ),
        ],
    )


def test_create_editable_content(editable_content):
    assert editable_content.schema_version == "1.0"
    assert len(editable_content.services) == 2
    assert editable_content.contact.phone == "954123456"
    assert len(editable_content.opening_hours) == 1


def test_empty_editable_content():
    content = EditableContent()

    assert content.services == []
    assert content.opening_hours == []
    assert content.contact.phone is None


def test_service_strips_whitespace():
    service = EditableService(
        id=" diagnostics ",
        name=" Diagnostics ",
        price=" 80 € ",
    )

    assert service.id == "diagnostics"
    assert service.name == "Diagnostics"
    assert service.price == "80 €"


@pytest.mark.parametrize("name", ["", " ", "   "])
def test_rejects_empty_service_name(name):
    with pytest.raises(ValidationError):
        EditableService(
            id="service-1",
            name=name,
        )


def test_rejects_duplicate_service_ids():
    with pytest.raises(
        ValidationError,
        match="Service IDs must be unique",
    ):
        EditableContent(
            services=[
                EditableService(
                    id="service-1",
                    name="Service A",
                ),
                EditableService(
                    id="service-1",
                    name="Service B",
                ),
            ],
        )


def test_rejects_duplicate_opening_days():
    with pytest.raises(
        ValidationError,
        match="Opening hours days must be unique",
    ):
        EditableContent(
            opening_hours=[
                OpeningHoursEntry(
                    day="monday",
                    hours="09:00 - 14:00",
                ),
                OpeningHoursEntry(
                    day="monday",
                    hours="16:00 - 20:00",
                ),
            ],
        )


def test_rejects_invalid_opening_day():
    with pytest.raises(ValidationError):
        OpeningHoursEntry(
            day="invalid-day",
            hours="09:00 - 18:00",
        )


@pytest.mark.parametrize(
    "field",
    ["headline", "slogan", "css", "html", "logo"],
)
def test_rejects_creative_fields(field):
    with pytest.raises(ValidationError):
        EditableContent(
            **{field: "Unauthorized content"},
        )


def test_rejects_excessive_service_name():
    with pytest.raises(ValidationError):
        EditableService(
            id="service-1",
            name="a" * 151,
        )


def test_rejects_unsupported_schema_version():
    with pytest.raises(ValidationError):
        EditableContent(
            schema_version="2.0",
        )


def test_serialization_round_trip(editable_content):
    serialized = editable_content.model_dump_json()

    restored = EditableContent.model_validate_json(
        serialized,
    )

    assert restored == editable_content


def test_service_id_preserved_after_rename(
    editable_content,
):
    service = editable_content.services[0]
    original_id = service.id

    service.name = "Stage 1 Premium"

    assert service.id == original_id


def test_default_collections_are_independent():
    first = EditableContent()
    second = EditableContent()

    first.services.append(
        EditableService(
            id="service-1",
            name="Diagnostics",
        ),
    )

    assert second.services == []