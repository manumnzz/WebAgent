import pytest

from bs4 import BeautifulSoup

from editing.models import (
    EditableContent,
    EditableService,
    EditableContact,
    OpeningHoursEntry,
)

from editing.bindings import (
    BindingType,
    ContentBinding,
    EditingPlan,
)

from editing.binder import (
    BindingError,
    ContentBinder,
    get_field_value,
    format_binding_value,
)


@pytest.fixture
def html():
    return """
    <!DOCTYPE html>
    <html>
        <head>
            <title>APEX Motorsport</title>
            <link rel="stylesheet" href="styles.css">
        </head>
        <body>
            <h1>Potencia sin concesiones</h1>

            <div class="service-card">
                <h3 id="service-name">Stage 1</h3>
                <p id="description">Optimization</p>
                <span id="price" class="price">
                    350 €
                </span>
            </div>

            <p id="hours">09:00 - 18:00</p>

            <a id="phone" href="tel:954123456">
                954123456
            </a>

            <a id="email"
               href="mailto:old@example.com">
                Email
            </a>

            <a id="whatsapp"
               href="https://wa.me/34954123456">
                WhatsApp
            </a>

            <a id="booking" href="/reservar">
                Reservar
            </a>

            <div class="duplicate">First</div>
            <div class="duplicate">Second</div>

            <script src="script.js"></script>
        </body>
    </html>
    """


@pytest.fixture
def content():
    return EditableContent(
        services=[
            EditableService(
                id="stage-1",
                name="Stage 1 Premium",
                description="Advanced optimization",
                price="450 €",
            ),
        ],
        contact=EditableContact(
            phone="954 999 999",
            email="new@example.com",
            whatsapp="+34 954 999 999",
            address="Sevilla",
        ),
        opening_hours=[
            OpeningHoursEntry(
                day="monday",
                hours="10:00 - 20:00",
            ),
        ],
    )


def apply_single_binding(
    html,
    content,
    field_path,
    selector,
    binding_type=BindingType.TEXT,
):
    plan = EditingPlan(
        content=content,
        bindings=[
            ContentBinding(
                field_path=field_path,
                selector=selector,
                binding_type=binding_type,
            )
        ],
    )

    return ContentBinder().apply(html, plan)


@pytest.mark.parametrize(
    ("field", "expected"),
    [
        ("services.stage-1.name", "Stage 1 Premium"),
        ("services.stage-1.price", "450 €"),
        ("contact.email", "new@example.com"),
        ("opening_hours.monday.hours", "10:00 - 20:00"),
    ],
)
def test_get_field_value(content, field, expected):
    assert get_field_value(content, field) == expected


def test_updates_service_price(html, content):
    result = apply_single_binding(
        html,
        content,
        "services.stage-1.price",
        "#price",
    )

    soup = BeautifulSoup(result, "html.parser")

    assert soup.select_one("#price").text == "450 €"

    assert soup.select_one("#price")["data-editable"] == (
        "services.stage-1.price"
    )


def test_preserves_creative_content(html, content):
    result = apply_single_binding(
        html,
        content,
        "services.stage-1.price",
        "#price",
    )

    soup = BeautifulSoup(result, "html.parser")

    assert soup.h1.text == "Potencia sin concesiones"
    assert soup.title.text == "APEX Motorsport"

    assert soup.select_one("#price")["class"] == [
        "price"
    ]

    assert soup.script["src"] == "script.js"

    assert soup.select_one("#booking")["href"] == (
        "/reservar"
    )


@pytest.mark.parametrize(
    ("binding_type", "field", "selector", "expected"),
    [
        (
            BindingType.TEL,
            "contact.phone",
            "#phone",
            "tel:954999999",
        ),
        (
            BindingType.MAILTO,
            "contact.email",
            "#email",
            "mailto:new@example.com",
        ),
        (
            BindingType.WHATSAPP,
            "contact.whatsapp",
            "#whatsapp",
            "https://wa.me/34954999999",
        ),
    ],
)
def test_updates_contact_links(
    html,
    content,
    binding_type,
    field,
    selector,
    expected,
):
    result = apply_single_binding(
        html,
        content,
        field,
        selector,
        binding_type,
    )

    soup = BeautifulSoup(result, "html.parser")
    element = soup.select_one(selector)

    assert element["href"] == expected
    assert element["data-editable-href"] == field


def test_updates_text_and_href(html, content):
    plan = EditingPlan(
        content=content,
        bindings=[
            ContentBinding(
                field_path="contact.phone",
                selector="#phone",
            ),
            ContentBinding(
                field_path="contact.phone",
                selector="#phone",
                binding_type=BindingType.TEL,
            ),
        ],
    )

    result = ContentBinder().apply(html, plan)

    soup = BeautifulSoup(result, "html.parser")
    phone = soup.select_one("#phone")

    assert phone.text == "954 999 999"
    assert phone["href"] == "tel:954999999"


@pytest.mark.parametrize(
    ("selector", "message"),
    [
        ("#unknown", "matched no elements"),
        (".duplicate", "matched multiple elements"),
        ("[invalid", "Invalid selector"),
    ],
)
def test_rejects_invalid_selectors(
    html,
    content,
    selector,
    message,
):
    with pytest.raises(BindingError, match=message):
        apply_single_binding(
            html,
            content,
            "services.stage-1.price",
            selector,
        )


@pytest.mark.parametrize(
    "selector",
    ["script", "head", "body", "title"],
)
def test_rejects_protected_elements(
    html,
    content,
    selector,
):
    with pytest.raises(
        BindingError,
        match="Protected",
    ):
        apply_single_binding(
            html,
            content,
            "services.stage-1.price",
            selector,
        )


def test_rejects_nested_html(html, content):
    with pytest.raises(
        BindingError,
        match="nested HTML",
    ):
        apply_single_binding(
            html,
            content,
            "services.stage-1.price",
            ".service-card",
        )


def test_rejects_equivalent_selectors(html, content):
    plan = EditingPlan(
        content=content,
        bindings=[
            ContentBinding(
                field_path="services.stage-1.price",
                selector="#price",
            ),
            ContentBinding(
                field_path="services.stage-1.name",
                selector=".price",
            ),
        ],
    )

    with pytest.raises(
        BindingError,
        match="same element",
    ):
        ContentBinder().apply(html, plan)


def test_rejects_link_binding_on_non_anchor(
    html,
    content,
):
    with pytest.raises(
        BindingError,
        match="anchor element",
    ):
        apply_single_binding(
            html,
            content,
            "contact.phone",
            "#price",
            BindingType.TEL,
        )


def test_preserves_booking_capability(html, content):
    with pytest.raises(
        BindingError,
        match="does not match",
    ):
        apply_single_binding(
            html,
            content,
            "contact.phone",
            "#booking",
            BindingType.TEL,
        )


def test_escapes_injected_html(html, content):
    content.services[0].description = (
        '<img src=x onerror="alert(1)">'
    )

    result = apply_single_binding(
        html,
        content,
        "services.stage-1.description",
        "#description",
    )

    soup = BeautifulSoup(result, "html.parser")
    description = soup.select_one("#description")

    assert description.find("img") is None

    assert description.text == (
        '<img src=x onerror="alert(1)">'
    )


@pytest.mark.parametrize(
    ("binding_type", "value"),
    [
        (BindingType.TEL, "javascript:alert(1)"),
        (BindingType.MAILTO, "invalid-email"),
        (BindingType.MAILTO, "a@b.com?bcc=x@y.com"),
        (BindingType.WHATSAPP, "954123456"),
    ],
)
def test_rejects_invalid_contact_values(
    binding_type,
    value,
):
    with pytest.raises(BindingError):
        format_binding_value(
            value,
            binding_type,
        )


def test_rejects_links_with_parameters(html, content):
    html = html.replace(
        "https://wa.me/34954123456",
        "https://wa.me/34954123456?text=Hello",
    )

    with pytest.raises(
        BindingError,
        match="additional parameters",
    ):
        apply_single_binding(
            html,
            content,
            "contact.whatsapp",
            "#whatsapp",
            BindingType.WHATSAPP,
        )


def test_updates_opening_hours(html, content):
    result = apply_single_binding(
        html,
        content,
        "opening_hours.monday.hours",
        "#hours",
    )

    soup = BeautifulSoup(result, "html.parser")

    assert soup.select_one("#hours").text == (
        "10:00 - 20:00"
    )


def test_empty_plan_preserves_original_html(
    html,
    content,
):
    plan = EditingPlan(content=content)

    assert ContentBinder().apply(html, plan) == html