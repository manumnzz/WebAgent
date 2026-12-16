import json

from pathlib import Path

from pydantic import ValidationError

from agents.agent_runner import run_agent
from agents.editor_agent import EDITOR_AGENT

from specs.website_spec import WebsiteSpec

from editing.bindings import EditingPlan
from editing.binder import (
    BindingError,
    ContentBinder,
)


class EditingPlannerError(RuntimeError):
    pass


def build_editor_context(
    html: str,
    website_spec: WebsiteSpec,
) -> str:

    business_data = {
        "services": website_spec.business.services,
        "service_details": [
            service.model_dump(mode="json")
            for service in website_spec.service_details
        ],
        "contact": (
            website_spec.business.contact.model_dump(
                mode="json",
            )
        ),
        "opening_hours": [
            entry.model_dump(mode="json")
            for entry in website_spec.opening_hours
        ],
    }

    return json.dumps(
        {
            "APPROVED_HTML": html,
            "BUSINESS_DATA": business_data,
        },
        ensure_ascii=False,
        indent=2,
    )


class EditingPlanner:

    def create_plan(
        self,
        html: str,
        website_spec: WebsiteSpec,
        *,
        metrics_path: Path | None = None,
    ) -> EditingPlan:

        if not html.strip():
            raise EditingPlannerError(
                "Approved HTML cannot be empty."
            )

        context = build_editor_context(
            html,
            website_spec,
        )

        result = run_agent(
            agent=EDITOR_AGENT,
            user_input=context,
            max_steps=1,
            metrics_path=metrics_path,
        )

        if result is None:
            raise EditingPlannerError(
                "EditorAgent did not return "
                "an editing plan."
            )

        try:
            if isinstance(result, EditingPlan):
                result = result.model_dump()

            plan = EditingPlan.model_validate(
                result,
            )

            ContentBinder().validate_initial_plan(
                html,
                plan,
            )

        except (ValidationError, BindingError) as error:
            raise EditingPlannerError(
                f"Invalid editing plan: {error}"
            ) from error

        return plan