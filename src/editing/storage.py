from pathlib import Path

from editing.bindings import EditingPlan


def save_editing_plan(
    plan: EditingPlan,
    path: Path,
) -> None:

    validated_plan = EditingPlan.model_validate(
        plan.model_dump(),
    )

    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    path.write_text(
        validated_plan.model_dump_json(indent=2),
        encoding="utf-8",
    )


def load_editing_plan(
    path: Path,
) -> EditingPlan:

    return EditingPlan.model_validate_json(
        path.read_text(encoding="utf-8"),
    )