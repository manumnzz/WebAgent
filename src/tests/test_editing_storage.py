import pytest

from editing.models import (
    EditableContent,
    EditableService,
)

from editing.bindings import (
    ContentBinding,
    EditingPlan,
)

from editing.storage import (
    save_editing_plan,
    load_editing_plan,
)

from projects.workspace import (
    build_project_workspace,
)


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
                field_path="services.stage-1.price",
                selector="#price",
            ),
        ],
    )


def test_save_editing_plan(
    tmp_path,
    plan,
):

    path = tmp_path / "editing_plan.json"

    save_editing_plan(
        plan,
        path,
    )

    assert path.is_file()


def test_save_creates_parent_directory(
    tmp_path,
    plan,
):

    path = (
        tmp_path
        / "config"
        / "editing_plan.json"
    )

    save_editing_plan(
        plan,
        path,
    )

    assert path.is_file()


def test_editing_plan_round_trip(
    tmp_path,
    plan,
):

    path = tmp_path / "editing_plan.json"

    save_editing_plan(
        plan,
        path,
    )

    restored = load_editing_plan(path)

    assert restored == plan


def test_load_missing_plan(tmp_path):

    with pytest.raises(FileNotFoundError):

        load_editing_plan(
            tmp_path / "missing.json",
        )


def test_workspace_editing_plan_path(
    tmp_path,
):

    workspace = build_project_workspace(
        "apex-editable",
        projects_directory=tmp_path,
    )

    assert workspace.editing_plan_path == (
        tmp_path
        / "apex-editable"
        / "config"
        / "editing_plan.json"
    )