import argparse

from dotenv import load_dotenv


def main():

    load_dotenv()

    from projects.editing import (
        prepare_editable_project,
    )

    from projects.workspace import (
        build_project_workspace,
    )

    parser = argparse.ArgumentParser(
        description=(
            "Prepara una copia editable "
            "de una web aprobada."
        ),
    )

    parser.add_argument(
        "--source-project-id",
        required=True,
    )

    parser.add_argument(
        "--project-id",
        required=True,
    )

    args = parser.parse_args()

    try:
        report = prepare_editable_project(
            build_project_workspace(
                args.source_project_id,
            ),
            build_project_workspace(
                args.project_id,
            ),
        )

    except (
        OSError,
        ValueError,
        RuntimeError,
    ) as error:

        parser.error(str(error))

    print("\n=== EDITING REPORT ===")

    print(
        report.model_dump_json(indent=2)
    )

    print(
        f"\nProyecto disponible: {report.project_id}"
    )


if __name__ == "__main__":
    main()