import json

import pytest

from agents.business_agent import (
    BusinessProfile,
    ContactInfo,
)

from agents.editor_agent import EDITOR_AGENT

from specs.website_spec import WebsiteSpec

from editing.models import (
    EditableContent,
    EditableService,
)

from editing.bindings import (
    ContentBinding,
    EditingPlan,
)

from editing.planner import (
    EditingPlanner,
    EditingPlannerError,
    build_editor_context,
)


@pytest.fixture
def website_spec():

    return WebsiteSpec(
        business=BusinessProfile(
            name="APEX Motorsport",
            business_type="Automotive workshop",
            location="Sevilla",
            services=["Stage 1"],
            main_goal="Get customers",
            desired_style=["premium"],
            contact=ContactInfo(
                phone="954123456",
                email="info@example.com",
            ),
        ),
        navigation=[],
        primary_cta=None,
        visual_direction="Premium automotive",
        color_palette=[],
        typography_direction="Modern",
        sections=[],
        capabilities=[],
        missing_content=[],
        missing_information=[],
        missing_assets=[],
    )


@pytest.fixture
def html():

    return """
    <!DOCTYPE html>
    <html>
        <body>
            <h1>Potencia sin concesiones</h1>
            <section id="services">
                <h2 id="service-name">Stage 1</h2>
                <span id="price">350 €</span>
            </section>
        </body>
    </html>
    """


@pytest.fixture
def editing_plan():

    return EditingPlan(
        content=EditableContent(
            services=[
                EditableService(
                    id="stage-1",
                    name="Stage 1",
                    price="350 €",
                )
            ],
        ),
        bindings=[
            ContentBinding(
                field_path="services.stage-1.name",
                selector="#service-name",
            ),
            ContentBinding(
                field_path="services.stage-1.price",
                selector="#price",
            ),
        ],
    )


def test_editor_agent_configuration():

    assert EDITOR_AGENT.name == "editor_agent"
    assert EDITOR_AGENT.allowed_tools == []
    assert EDITOR_AGENT.output_schema is EditingPlan


def test_build_editor_context(
    html,
    website_spec,
):

    context = json.loads(
        build_editor_context(
            html,
            website_spec,
        )
    )

    assert context["APPROVED_HTML"] == html

    business_data = context["BUSINESS_DATA"]

    assert business_data["services"] == [
        "Stage 1"
    ]

    assert business_data["contact"]["phone"] == (
        "954123456"
    )


def test_context_excludes_design_and_capabilities(
    html,
    website_spec,
):

    context = json.loads(
        build_editor_context(
            html,
            website_spec,
        )
    )

    business_data = context["BUSINESS_DATA"]

    assert "visual_direction" not in business_data
    assert "color_palette" not in business_data
    assert "capabilities" not in business_data
    assert "missing_information" not in business_data


def test_create_editing_plan(
    monkeypatch,
    html,
    website_spec,
    editing_plan,
):

    def fake_run_agent(**kwargs):
        return editing_plan

    monkeypatch.setattr(
        "editing.planner.run_agent",
        fake_run_agent,
    )

    result = EditingPlanner().create_plan(
        html,
        website_spec,
    )

    assert result == editing_plan


def test_editor_agent_receives_correct_parameters(
    monkeypatch,
    html,
    website_spec,
    editing_plan,
    tmp_path,
):

    received = {}

    def fake_run_agent(**kwargs):
        received.update(kwargs)
        return editing_plan

    monkeypatch.setattr(
        "editing.planner.run_agent",
        fake_run_agent,
    )

    metrics_path = tmp_path / "metrics.json"

    EditingPlanner().create_plan(
        html,
        website_spec,
        metrics_path=metrics_path,
    )

    assert received["agent"] == EDITOR_AGENT
    assert received["max_steps"] == 1

    assert received["metrics_path"] == (
        metrics_path
    )

    context = json.loads(
        received["user_input"]
    )

    assert context["APPROVED_HTML"] == html


def test_accepts_serialized_plan(
    monkeypatch,
    html,
    website_spec,
    editing_plan,
):

    monkeypatch.setattr(
        "editing.planner.run_agent",
        lambda **kwargs: editing_plan.model_dump(),
    )

    result = EditingPlanner().create_plan(
        html,
        website_spec,
    )

    assert result == editing_plan


def test_rejects_empty_html(
    website_spec,
):

    with pytest.raises(
        EditingPlannerError,
        match="cannot be empty",
    ):

        EditingPlanner().create_plan(
            "   ",
            website_spec,
        )


def test_rejects_missing_agent_result(
    monkeypatch,
    html,
    website_spec,
):

    monkeypatch.setattr(
        "editing.planner.run_agent",
        lambda **kwargs: None,
    )

    with pytest.raises(
        EditingPlannerError,
        match="did not return",
    ):

        EditingPlanner().create_plan(
            html,
            website_spec,
        )


def test_rejects_invalid_agent_result(
    monkeypatch,
    html,
    website_spec,
):

    monkeypatch.setattr(
        "editing.planner.run_agent",
        lambda **kwargs: {
            "invalid": "response",
        },
    )

    with pytest.raises(
        EditingPlannerError,
        match="Invalid editing plan",
    ):

        EditingPlanner().create_plan(
            html,
            website_spec,
        )


def test_rejects_nonexistent_binding(
    monkeypatch,
    html,
    website_spec,
    editing_plan,
):

    editing_plan.bindings[0].selector = (
        "#nonexistent"
    )

    monkeypatch.setattr(
        "editing.planner.run_agent",
        lambda **kwargs: editing_plan,
    )

    with pytest.raises(
        EditingPlannerError,
        match="matched no elements",
    ):

        EditingPlanner().create_plan(
            html,
            website_spec,
        )


def test_rejects_protected_binding(
    monkeypatch,
    html,
    website_spec,
    editing_plan,
):

    editing_plan.bindings[0].selector = "body"

    monkeypatch.setattr(
        "editing.planner.run_agent",
        lambda **kwargs: editing_plan,
    )

    with pytest.raises(
        EditingPlannerError,
        match="Protected",
    ):

        EditingPlanner().create_plan(
            html,
            website_spec,
        )