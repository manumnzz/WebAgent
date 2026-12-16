from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory

from pydantic import BaseModel

from projects.workspace import ProjectWorkspace

from specs.storage import load_website_spec

from editing.planner import EditingPlanner
from editing.binder import ContentBinder
from editing.storage import save_editing_plan

from capabilities.booking.config_loader import (
    load_booking_configuration,
)

from validation.validator import validate_website


class EditableProjectReport(BaseModel):
    source_project_id: str
    project_id: str
    bindings_count: int
    services_count: int
    opening_hours_count: int


def prepare_editable_project(
    source: ProjectWorkspace,
    destination: ProjectWorkspace,
    *,
    planner: EditingPlanner | None = None,
) -> EditableProjectReport:

    source_root = source.root.resolve()
    destination_root = destination.root.resolve()

    if not source_root.is_dir():
        raise FileNotFoundError(
            "Source project does not exist."
        )

    if destination_root.is_relative_to(source_root):
        raise ValueError(
            "Destination must be outside source project."
        )

    if destination_root.exists():
        raise FileExistsError(
            "Destination project already exists."
        )

    if source.editing_plan_path.exists():
        raise ValueError(
            "Source project is already editable."
        )

    index_path = (
        source.website_directory / "index.html"
    )

    if not index_path.is_file():
        raise FileNotFoundError(
            "Source project has no index.html."
        )

    specification = load_website_spec(
        source.website_spec_path,
    )

    html = index_path.read_text(
        encoding="utf-8",
    )

    if (
        "website-content.js" in html
        or (
            source.website_directory
            / "website-content.js"
        ).exists()
    ):
        raise ValueError(
            "Legacy editable websites are not supported."
        )

    booking_required = any(
        capability.type == "booking"
        and capability.ready
        for capability in specification.capabilities
    )

    if (
        booking_required
        and not source.booking_configuration_path.is_file()
    ):
        raise FileNotFoundError(
            "Booking configuration is missing."
        )

    booking_configuration = (
        load_booking_configuration(
            source.booking_configuration_path,
        )
        if source.booking_configuration_path.is_file()
        else None
    )

    source_validation = validate_website(
        booking_configuration,
        website_root=source.website_directory,
        capabilities=specification.capabilities,
    )

    if not source_validation.is_valid:
        raise ValueError(
            "Source website must pass validation "
            "before becoming editable."
        )

    destination_root.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    planner = planner or EditingPlanner()

    with TemporaryDirectory(
        dir=destination_root.parent,
        prefix="project-editing-",
    ) as temporary_directory:

        prepared_root = (
            Path(temporary_directory) / "project"
        )

        copytree(
            source_root,
            prepared_root,
        )

        prepared = ProjectWorkspace(
            project_id=destination.project_id,
            root=prepared_root,
        )

        plan = planner.create_plan(
            html,
            specification,
            metrics_path=prepared.root / "metrics.json",
        )

        if not plan.bindings:
            raise ValueError(
                "EditorAgent produced no editable bindings."
            )

        binder = ContentBinder()

        binder.validate_initial_plan(
            html,
            plan,
        )

        editable_html = binder.apply(
            html,
            plan,
        )

        (
            prepared.website_directory / "index.html"
        ).write_text(
            editable_html,
            encoding="utf-8",
        )

        save_editing_plan(
            plan,
            prepared.editing_plan_path,
        )

        validation = validate_website(
            booking_configuration,
            website_root=prepared.website_directory,
            capabilities=specification.capabilities,
        )

        if not validation.is_valid:
            raise ValueError(
                "Editable website did not pass validation."
            )

        report = EditableProjectReport(
            source_project_id=source.project_id,
            project_id=destination.project_id,
            bindings_count=len(plan.bindings),
            services_count=len(plan.content.services),
            opening_hours_count=len(
                plan.content.opening_hours,
            ),
        )

        (
            prepared.root
            / "config"
            / "editing_report.json"
        ).write_text(
            report.model_dump_json(indent=2),
            encoding="utf-8",
        )

        prepared_root.rename(
            destination_root,
        )

    return report