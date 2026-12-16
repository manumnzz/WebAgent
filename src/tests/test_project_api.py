import json
import sqlite3
from contextlib import closing

from fastapi.testclient import TestClient

from api import main as project_api
from api.studio_gateway import write_booking_pages
from projects.workspace import build_project_workspace

from capabilities.booking.config_writer import (
    save_booking_configuration,
)
from capabilities.booking.fake_calendar_provider import (
    FakeCalendarProvider,
)
from capabilities.models.booking import (
    BookingConfiguration,
    BookingService,
)


def test_studio_booking_backend_serves_static_pages_without_google(tmp_path, monkeypatch):
    workspace = build_project_workspace("taller-nuevo", projects_directory=tmp_path)
    workspace.create_directories()
    (workspace.website_directory / "index.html").write_text('<a href="/reservar">Reservar</a>')
    workspace.booking_configuration_path.write_text('{"backend":"studio","timezone":"Europe/Madrid"}')
    write_booking_pages(workspace.website_directory)
    monkeypatch.setenv("WEBAGENT_PROJECT_ID", workspace.project_id)
    monkeypatch.setattr(project_api, "build_project_workspace", lambda project_id: workspace)

    def unexpected_google_connection(**kwargs):
        raise AssertionError("El backend de Studio no consulta Google Calendar.")

    monkeypatch.setattr(project_api, "build_google_calendar_service", unexpected_google_connection)
    with TestClient(project_api.create_project_app()) as client:
        assert client.get("/").status_code == 200
        assert client.get("/reservar").text == (workspace.website_directory / "reservar/index.html").read_text()
        assert client.get("/reservar/gestionar").text == (
            workspace.website_directory / "reservar/gestionar/index.html"
        ).read_text()
        assert client.get("/booking/options").status_code == 503


def test_linked_project_serves_only_live_studio_revision(tmp_path, monkeypatch):
    workspace = build_project_workspace("apex", projects_directory=tmp_path)
    workspace.create_directories()
    (workspace.website_directory / "index.html").write_text("<h1>Original</h1>")
    (workspace.website_directory / "styles.css").write_text("body {}")
    database = tmp_path / "studio data.sqlite"
    (workspace.root / "config/studio.json").write_text(json.dumps({
        "database": "../studio data.sqlite", "site": "123456",
    }))
    with closing(sqlite3.connect(database)) as db:
        db.executescript("""
            CREATE TABLE sites(id TEXT PRIMARY KEY, live INTEGER);
            CREATE TABLE releases(site TEXT, revision INTEGER, html TEXT, PRIMARY KEY(site, revision));
            INSERT INTO sites VALUES ('123456', NULL), ('654321', 1);
            INSERT INTO releases VALUES
                ('123456', 1, '<h1>Primera versión</h1>'),
                ('123456', 2, '<h1>Segunda versión</h1>'),
                ('654321', 1, '<h1>Otro sitio</h1>');
        """)
        monkeypatch.setenv("WEBAGENT_PROJECT_ID", "apex")
        monkeypatch.setattr(project_api, "build_project_workspace", lambda project_id: workspace)
        with TestClient(project_api.create_project_app()) as client:
            assert client.get("/").text == "<h1>Original</h1>"
            with db:
                db.execute("UPDATE sites SET live=1 WHERE id='123456'")
            assert client.get("/").text == "<h1>Primera versión</h1>"
            assert client.get("/index.html").text == "<h1>Primera versión</h1>"
            assert client.head("/").status_code == 200
            with db:
                db.execute("UPDATE sites SET live=2 WHERE id='123456'")
            response = client.get("/")
            assert response.text == "<h1>Segunda versión</h1>"
            assert response.headers["cache-control"] == "no-store"
            assert client.get("/styles.css").text == "body {}"
            assert client.get("/config/studio.json").status_code == 404



def test_two_apps_serve_independent_projects(
    tmp_path,
    monkeypatch,
):
    def build_test_workspace(project_id):
        return build_project_workspace(
            project_id,
            projects_directory=tmp_path,
        )

    monkeypatch.setattr(
        project_api,
        "build_project_workspace",
        build_test_workspace,
    )

    def unexpected_google_connection(**kwargs):
        raise AssertionError(
            "Una web sin Booking no debe conectar con Google."
        )

    monkeypatch.setattr(
        project_api,
        "build_google_calendar_service",
        unexpected_google_connection,
    )

    clients = {}

    for project_id, content in [
        ("fisio", "<h1>Fisio Alameda</h1>"),
        ("taller", "<h1>Iron Garage</h1>"),
    ]:
        workspace = build_test_workspace(project_id)
        workspace.create_directories()
        workspace.website_spec_path.write_text(
            '{"internal": "not-public"}',
            encoding="utf-8",
        )

        (workspace.website_directory / "index.html").write_text(
            content,
            encoding="utf-8",
        )

        monkeypatch.setenv(
            "WEBAGENT_PROJECT_ID",
            project_id,
        )

        clients[project_id] = TestClient(
            project_api.create_project_app()
        )

    with clients["fisio"] as fisio, clients["taller"] as taller:
        fisio_response = fisio.get("/")
        taller_response = taller.get("/")

        assert fisio_response.status_code == 200
        assert taller_response.status_code == 200

        assert fisio_response.text == "<h1>Fisio Alameda</h1>"
        assert taller_response.text == "<h1>Iron Garage</h1>"

        assert fisio.get("/health").json() == {
            "status": "ok",
            "project_id": "fisio",
            "booking_enabled": False,
        }

        assert taller.get("/health").json() == {
            "status": "ok",
            "project_id": "taller",
            "booking_enabled": False,
        }
        for client in (fisio, taller):
            assert client.get(
                "/config/website_spec.json"
            ).status_code == 404

            assert client.get(
                "/website_spec.json"
            ).status_code == 404

def test_two_apps_load_independent_booking_configurations(
    tmp_path,
    monkeypatch,
):
    def build_test_workspace(project_id):
        return build_project_workspace(
            project_id,
            projects_directory=tmp_path,
        )

    monkeypatch.setattr(
        project_api,
        "build_project_workspace",
        build_test_workspace,
    )

    # Sustituir la conexión externa a Google.
    monkeypatch.setattr(
        project_api,
        "build_google_calendar_service",
        lambda **kwargs: object(),
    )

    monkeypatch.setattr(
        project_api,
        "GoogleCalendarProvider",
        lambda **kwargs: FakeCalendarProvider(),
    )

    clients = {}

    projects = [
        ("fisio", "fisioterapia", "Fisioterapia", 45),
        ("taller", "aceite", "Cambio de aceite", 60),
    ]

    for project_id, service_id, service_name, duration in projects:
        workspace = build_test_workspace(project_id)
        workspace.create_directories()

        (workspace.website_directory / "index.html").write_text(
            f"<h1>{project_id}</h1>",
            encoding="utf-8",
        )

        configuration = BookingConfiguration(
            timezone="Europe/Madrid",
            services=[
                BookingService(
                    id=service_id,
                    name=service_name,
                    duration_minutes=duration,
                ),
            ],
        )

        save_booking_configuration(
            configuration,
            path=workspace.booking_configuration_path,
        )

        monkeypatch.setenv(
            "WEBAGENT_PROJECT_ID",
            project_id,
        )

        clients[project_id] = TestClient(
            project_api.create_project_app()
        )

    with clients["fisio"] as fisio, clients["taller"] as taller:
        for client, expected_project in [
            (fisio, "fisio"),
            (taller, "taller"),
        ]:
            response = client.get("/health")

            assert response.status_code == 200
            assert response.json() == {
                "status": "ok",
                "project_id": expected_project,
                "booking_enabled": True,
            }

        fisio_services = fisio.get("/booking/services")
        taller_services = taller.get("/booking/services")

        assert fisio_services.status_code == 200
        assert taller_services.status_code == 200

        assert fisio_services.json() == [
            {
                "id": "fisioterapia",
                "name": "Fisioterapia",
                "duration_minutes": 45,
            },
        ]

        assert taller_services.json() == [
            {
                "id": "aceite",
                "name": "Cambio de aceite",
                "duration_minutes": 60,
            },
        ]

        # La configuración interna no debe publicarse con la web.
        assert fisio.get("/config/booking.json").status_code == 404
        assert taller.get("/config/booking.json").status_code == 404
