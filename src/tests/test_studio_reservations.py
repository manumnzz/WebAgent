import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from unittest.mock import Mock

from studio.booking_mail import deliver_next, link_mail_account, set_booking_url
from studio.provision import configure_reservations
from studio.store import connection, rename_user

from .test_studio import client


def test_studio_reservation_customer_and_owner_crud(client, tmp_path):
    day = datetime.now(ZoneInfo("Europe/Madrid")).date() + timedelta(days=7)
    project = tmp_path / "project"
    (project / "config").mkdir(parents=True)
    (project / "config/booking.json").write_text(json.dumps({
        "backend": "studio", "timezone": "Europe/Madrid",
        "business": {"name": "Taller Prueba", "email": "taller@example.test"},
        "services": [{"id": "consulta", "name": "Consulta", "duration_minutes": 60}],
        "weekly_schedule": [{"weekday": day.strftime("%A").lower(),
                             "ranges": [{"start": "09:00", "end": "13:00"}]}],
    }))
    with connection(tmp_path) as db:
        assert configure_reservations(db, tmp_path, project, "123456")
    key = json.loads((project / "config/studio.json").read_text())["booking_key"]
    gateway = {"Authorization": f"Bearer {key}"}
    public = "/business/123456/booking"
    owner = "/api/sites/123456/reservations"
    assert client.get(public + "/options").status_code == 404
    assert client.get(public + "/options", headers=gateway).json()[0]["id"] == "consulta"
    payload = {"service_id": "consulta", "first_name": "Ana", "last_name": "Prueba",
               "phone": "600000000", "booking_date": day.isoformat(), "booking_time": "09:00"}

    def create():
        return client.post(public, json=payload, headers=gateway)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: create(), range(2)))
    assert sorted(result.status_code for result in results) == [201, 409]
    saved = next(result.json() for result in results if result.status_code == 201)
    event_id = saved["id"]
    authorized = {**gateway, "X-Booking-Code": saved["manage_token"]}
    assert client.get(f"{public}/{event_id}", headers=gateway).status_code == 404
    details = client.get(f"{public}/{event_id}", headers=authorized).json()
    assert details["first_name"] == "Ana" and "manage_token" not in details
    calendar = "/api/sites/123456/calendar"
    date_range = {"start": day.isoformat(), "end": day.isoformat()}
    assert client.get(calendar, params=date_range).json()[0]["id"] == event_id

    moved = client.put(f"{public}/{event_id}", headers=authorized,
                       json={**payload, "booking_time": "10:00", "revision": 1})
    assert moved.status_code == 200 and moved.json()["revision"] == 2
    assert client.put(f"{owner}/{event_id}", json={**payload, "revision": 1}).status_code == 409
    assert client.put(f"{owner}/{event_id}", json={**payload, "booking_time": "11:00",
                                                "revision": 2}).json()["start_time"] == "11:00"
    assert client.request("DELETE", f"{public}/{event_id}", headers=authorized,
                          json={"revision": 3}).status_code == 204
    assert client.get(calendar, params=date_range).json() == []
    assert client.get(f"{public}/{event_id}", headers=authorized).json()["status"] == "cancelled"

    owned = client.post(owner, json={**payload, "booking_time": "11:00"})
    assert owned.status_code == 201
    owned_path = f"{owner}/{owned.json()['id']}"
    assert client.request("DELETE", owned_path, json={"revision": 1, "reason": "  "}).status_code == 422
    assert client.request("DELETE", owned_path, json={"revision": 1, "reason": "Cierre del taller"}).status_code == 204
    assert client.get(calendar, params=date_range).json() == []
    with connection(tmp_path) as db:
        assert db.execute("SELECT COUNT(*) FROM booking_emails").fetchone()[0] == 0

    emailed = client.post(public, json={**payload, "email": "cliente@example.test"}, headers=gateway)
    assert emailed.status_code == 201
    booking = emailed.json()
    transport = Mock(sender="reservas@example.test")
    assert deliver_next(tmp_path, transport) is False
    with connection(tmp_path) as db:
        set_booking_url(db, "123456", "https://taller.example")
        link_mail_account(db, "123456", "owner@example.test")
        rename_user(db, "owner@example.test", "nueva@example.test")
    assert client.get("/api/sites").json()["email"] == "nueva@example.test"
    assert client.post("/api/login", json={"email": "owner@example.test",
                                           "password": "only-for-local-tests"}).status_code == 401
    assert client.post("/api/login", json={"email": "nueva@example.test",
                                           "password": "only-for-local-tests"}).status_code == 200
    assert deliver_next(tmp_path, None) is False
    assert client.get(calendar, params=date_range).json()[0]["mail_status"] == "pending"
    transport.send.side_effect = [OSError(), None, None]
    assert deliver_next(tmp_path, transport) is True
    with connection(tmp_path) as db:
        attempt = db.execute("SELECT sent_at,attempts,due_at FROM booking_emails").fetchone()
        assert attempt["sent_at"] is None and attempt["attempts"] == 1 and attempt["due_at"] > 0
        db.execute("UPDATE booking_emails SET due_at=0")
    assert deliver_next(tmp_path, transport) is True
    first, confirmation = [call.args[0] for call in transport.send.call_args_list]
    assert first["Message-ID"] == confirmation["Message-ID"]
    assert confirmation["From"].addresses[0].addr_spec == "reservas@example.test"
    assert confirmation["From"].addresses[0].display_name == "Taller Prueba vía WebAgent"
    assert confirmation["Reply-To"] == "taller@example.test"
    assert confirmation["To"] == "cliente@example.test"
    assert "Reserva confirmada" in confirmation["Subject"]
    link = f"https://taller.example/reservar/gestionar#{booking['id']}.{booking['manage_token']}"
    assert link in confirmation.get_content() and "09:00" in confirmation.get_content()
    assert client.get(calendar, params=date_range).json()[0]["mail_status"] == "sent"
    owned_path = f"{owner}/{booking['id']}"
    assert client.get(owned_path).json()["email"] == "cliente@example.test"
    assert client.get(owned_path).json()["phone"] == "600000000"
    cancellation = {"revision": 1, "reason": "El taller estará cerrado por mantenimiento."}
    for _ in range(2):
        assert client.request("DELETE", owned_path, json=cancellation).status_code == 204
    assert client.get(calendar, params=date_range).json() == []
    with_cancelled = {**date_range, "include_cancelled": "true"}
    cancelled_events = client.get(calendar, params=with_cancelled).json()
    assert next(item for item in cancelled_events if item["id"] == booking["id"])["mail_status"] == "pending"
    assert deliver_next(tmp_path, transport) is True
    cancelled = transport.send.call_args.args[0]
    assert "Reserva cancelada" in cancelled["Subject"]
    assert cancelled["From"].addresses[0].addr_spec == "reservas@example.test"
    assert cancelled["Reply-To"] == "taller@example.test"
    assert cancellation["reason"] in cancelled.get_content()
    assert client.get(owned_path).json()["cancellation_reason"] == cancellation["reason"]
    cancelled_events = client.get(calendar, params=with_cancelled).json()
    assert next(item for item in cancelled_events if item["id"] == booking["id"])["mail_status"] == "sent"
    assert deliver_next(tmp_path, transport) is False
    with connection(tmp_path) as db:
        assert db.execute(
            "SELECT count(*) FROM booking_emails WHERE sent_at IS NOT NULL AND management_path IS NULL"
        ).fetchone()[0] == 2

    owned = client.post(owner, json={**payload, "email": "cliente@example.test"})
    assert owned.status_code == 201
    own_transport = Mock(sender="nueva@example.test")
    assert deliver_next(tmp_path, transport, accounts={"nueva@example.test": own_transport}) is True
    assert own_transport.send.call_args.args[0]["From"].addresses[0].addr_spec == "nueva@example.test"
    assert transport.send.call_count == 3
