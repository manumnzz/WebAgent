import pytest

from editing.models import (
    EditableContent,
    EditableService,
)

from editing.bindings import (
    ContentBinding,
    EditingPlan,
)

from editing.binder import (
    BindingError,
    ContentBinder,
)


@pytest.fixture
def html():

    return """
    <html>
        <body>
            <h1 id="hero">
                Potencia sin concesiones
            </h1>
            <h3 id="service">Stage 1</h3>
            <span id="price">350 €</span>
        </body>
    </html>
    """


@pytest.fixture
def plan():

    return EditingPlan(
        content=EditableContent(
            services=[
                EditableService(
                    id="stage-1",
                    name="Stage 1",
                    price="350 €",
                ),
            ],
        ),
        bindings=[
            ContentBinding(
                field_path="services.stage-1.name",
                selector="#service",
            ),
            ContentBinding(
                field_path="services.stage-1.price",
                selector="#price",
            ),
        ],
    )


def test_accepts_matching_initial_content(
    html,
    plan,
):

    ContentBinder().validate_initial_plan(
        html,
        plan,
    )


def test_rejects_modified_initial_price(
    html,
    plan,
):

    plan.content.services[0].price = "450 €"

    with pytest.raises(
        BindingError,
        match="changes approved content",
    ):

        ContentBinder().validate_initial_plan(
            html,
            plan,
        )


def test_rejects_binding_to_creative_copy(
    html,
    plan,
):

    plan.bindings[0].selector = "#hero"

    with pytest.raises(
        BindingError,
        match="changes approved content",
    ):

        ContentBinder().validate_initial_plan(
            html,
            plan,
        )


def test_allows_price_update_after_preparation(
    html,
    plan,
):

    binder = ContentBinder()

    binder.validate_initial_plan(
        html,
        plan,
    )

    plan.content.services[0].price = "450 €"

    result = binder.apply(
        html,
        plan,
    )

    assert "450 €" in result
    assert "Potencia sin concesiones" in result


def test_initial_validation_accepts_whitespace(
    html,
    plan,
):

    html = html.replace(
        ">350 €<",
        ">\n   350 €   \n<",
    )

    ContentBinder().validate_initial_plan(
        html,
        plan,
    )