import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi.testclient import TestClient

from studio.app import ORIGIN, create_app
from studio.store import SCHEMA, connection, create_user, reset_password


@pytest.fixture
def client(tmp_path):
    with connection(tmp_path) as db:
        db.executescript(SCHEMA)
        create_user(db, "owner@example.test", "only-for-local-tests")
        contract = {"content": {"contact": {"phone": "123456789"}},
                    "bindings": [{"field_path": "contact.phone", "selector": "p"}]}
        for site in ("123456", "654321"):
            db.execute("INSERT INTO sites(id,name,base,contract,draft) VALUES(?,?,?,?,?)",
                       (site, site, "<p>123456789</p>", json.dumps(contract),
                        json.dumps({"contact.phone": "123456789"})))
        db.execute("INSERT INTO members VALUES('123456','owner@example.test')")
    with TestClient(create_app(tmp_path), base_url=ORIGIN,
                    headers={"Origin": ORIGIN, "X-Studio": "1"}) as browser:
        assert browser.get("/api/sites").status_code == 401
        result = browser.post("/api/login", json={"email": "owner@example.test",
                                                  "password": "only-for-local-tests"})
        assert result.status_code == 200
        yield browser


def test_access(client):
    assert len(client.get("/api/sites").json()["sites"]) == 1
    assert client.get("/api/sites/654321").status_code == 404
    assert client.get("/preview/654321/").status_code == 404
    for action in ("save", "publish", "restore"):
        assert client.post("/api/sites/654321/" + action, json={"revision": 1}).status_code == 404
    assert client.post("/api/logout", json={}, headers={"Origin": "https://example.test"}).status_code == 403
    client.post("/api/logout", json={})
    assert client.get("/api/sites/123456").status_code == 401


def test_reset_password_invalidates_sessions_and_preserves_site_access(client, tmp_path):
    with connection(tmp_path) as db:
        reset_password(db, "owner@example.test", "a-new-password-for-testing")

    assert client.get("/api/sites").status_code == 401
    credentials = {"email": "owner@example.test", "password": "only-for-local-tests"}
    assert client.post("/api/login", json=credentials).status_code == 401
    credentials["password"] = "a-new-password-for-testing"
    assert client.post("/api/login", json=credentials).status_code == 200
    assert client.get("/api/sites/123456").status_code == 200


def test_edit(client):
    api = "/api/sites/123456/"
    assert client.get("/web/123456/").status_code == 404
    assert client.post(api+"save", json={"revision":1,"values":{"selector":"html"}}).status_code == 422
    update = {"revision":1,"values":{"contact.phone":"987654321"}}
    assert client.post(api+"save", json=update).status_code == 200
    assert client.post(api+"save", json=update).status_code == 409
    assert "987654321" in client.get("/preview/123456/").text
    assert client.post(api+"publish", json={"revision":2}).status_code == 200
    assert client.post(api+"save", json={"revision":2,"values":{"contact.phone":"555555555"}}).status_code == 200
    assert "987654321" in client.get("/web/123456/").text
    assert client.post(api+"restore", json={"revision":3,"values":{"version":"2"}}).status_code == 200
    assert "987654321" in client.get("/preview/123456/").text
    assert sum(client.get(api.rstrip("/")).json()["views"].values()) == 1


def test_second_account_and_revocation(client, tmp_path):
    with connection(tmp_path) as db:
        create_user(db, "second@example.test", "separate-test-password")
        db.execute("INSERT INTO members VALUES('654321','second@example.test')")
    response = client.post("/api/login", json={"email": "second@example.test",
                                                "password": "separate-test-password"})
    assert response.status_code == 200
    assert client.get("/api/sites/123456").status_code == 404
    assert client.get("/api/sites/654321").status_code == 200
    with connection(tmp_path) as db:
        db.execute("DELETE FROM members WHERE site='654321'")
    assert client.get("/api/sites/654321").status_code == 404


def test_panel_and_session_expiry(client, tmp_path):
    assert "WebAgent Studio" in client.get("/123456").text
    assert client.get("/studio.js").status_code == 200
    assert client.get("/studio.css").status_code == 200
    with connection(tmp_path) as db:
        db.execute("UPDATE sessions SET expires=0")
    assert client.get("/preview/123456/").status_code == 401


CALENDAR = "/api/sites/123456/calendar"
EVENT = {
    "title": "Preparar taller",
    "description": "Revisar el material",
    "starts_on": "2026-12-18",
    "ends_on": "2026-12-18",
    "start_time": "09:00",
    "end_time": "10:00",
}


def calendar_events(client, start="2026-12-01", end="2026-12-31"):
    response = client.get(CALENDAR, params={"start": start, "end": end})
    assert response.status_code == 200
    return response.json()


def remove_event(client, path, revision, **kwargs):
    return client.request("DELETE", path, json={"revision": revision}, **kwargs)


def test_calendar_crud_and_revision(client):
    assert calendar_events(client) == []
    created = client.post(CALENDAR, json=EVENT)
    assert created.status_code == 201
    event = created.json()
    path = f"{CALENDAR}/{event['id']}"
    assert event == {**EVENT, "id": event["id"], "revision": 1}
    assert client.get(path).json() == event
    assert calendar_events(client) == [event]

    changes = {**EVENT, "title": "Taller actualizado", "description": "",
               "starts_on": "2027-01-03", "ends_on": "2027-01-04",
               "start_time": None, "end_time": None, "revision": 1}
    updated = client.put(path, json=changes)
    assert updated.status_code == 200
    assert updated.json() == {**changes, "id": event["id"], "revision": 2}
    assert client.put(path, json=changes).status_code == 409
    assert remove_event(client, path, 1).status_code == 409
    assert calendar_events(client) == []
    assert calendar_events(client, "2027-01-04", "2027-01-04") == [updated.json()]

    deleted = remove_event(client, path, 2)
    assert deleted.status_code == 204
    assert deleted.content == b""
    assert client.get(path).status_code == 404
    assert client.put(path, json={**changes, "revision": 2}).status_code == 404
    assert remove_event(client, path, 2).status_code == 404
    assert calendar_events(client, "2027-01-01", "2027-01-31") == []


def test_calendar_only_accepts_one_simultaneous_edit(client):
    event = client.post(CALENDAR, json=EVENT).json()
    path = f"{CALENDAR}/{event['id']}"
    start = Barrier(2, timeout=5)

    def edit(title):
        start.wait()
        return client.put(path, json={**EVENT, "title": title, "revision": 1})

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(edit, ("Primer cambio", "Segundo cambio")))
    expected, = [response.json() for response in responses if response.status_code == 200]
    assert sorted(response.status_code for response in responses) == [200, 409]
    assert expected["revision"] == 2
    assert client.get(path).json() == expected


@pytest.mark.parametrize("changes", [
    {"title": "   "},
    {"title": "x" * 121},
    {"description": "x" * 2001},
    {"starts_on": "2026-02-29"},
    {"ends_on": "2026-12-17"},
    {"end_time": "09:00"},
    {"end_time": "08:59"},
    {"end_time": "24:00"},
    {"end_time": None},
    {"ends_on": "2026-12-17", "start_time": None, "end_time": None},
    {"site": "654321"},
])
def test_calendar_rejects_invalid_events(client, changes):
    assert client.post(CALENDAR, json={**EVENT, **changes}).status_code == 422
    assert calendar_events(client) == []


def test_calendar_filters_by_overlap_and_validates_range(client):
    events = [
        {**EVENT, "starts_on": "2026-12-17", "ends_on": "2026-12-19", "end_time": "00:00"},
        {**EVENT, "starts_on": "2026-12-17", "ends_on": "2026-12-19",
         "start_time": None, "end_time": None},
        {**EVENT, "starts_on": "2026-12-19", "ends_on": "2026-12-19"},
    ]
    added = [client.post(CALENDAR, json=event).json() for event in events]
    assert calendar_events(client, "2026-12-16", "2026-12-16") == []
    assert calendar_events(client, "2026-12-18", "2026-12-18") == [added[1], added[0]]
    assert calendar_events(client, "2026-12-19", "2026-12-19") == [added[1], added[2]]
    for start, end in [("2026-12-19", "2026-12-18"), ("2026-01-01", "2027-01-01")]:
        assert client.get(CALENDAR, params={"start": start, "end": end}).status_code == 422


def test_calendar_checks_membership_and_mutation_origin(client, tmp_path):
    event = client.post(CALENDAR, json=EVENT).json()
    path = f"{CALENDAR}/{event['id']}"
    update = {**EVENT, "revision": 1}
    foreign_origin = {"Origin": "https://example.test"}
    assert client.post(CALENDAR, json=EVENT, headers=foreign_origin).status_code == 403
    assert client.put(path, json=update, headers=foreign_origin).status_code == 403
    assert remove_event(client, path, 1, headers=foreign_origin).status_code == 403
    assert client.put(path, json=update, headers={"X-Studio": "0"}).status_code == 403

    other_calendar = CALENDAR.replace("123456", "654321")
    other_path = f"{other_calendar}/{event['id']}"
    assert client.get(other_calendar, params={"start": "2026-12-01", "end": "2026-12-31"}).status_code == 404
    assert client.post(other_calendar, json=EVENT).status_code == 404
    with connection(tmp_path) as db:
        db.execute("INSERT INTO members VALUES('654321','owner@example.test')")
    assert client.get(other_path).status_code == 404
    assert client.put(other_path, json=update).status_code == 404
    assert remove_event(client, other_path, 1).status_code == 404
    assert client.get(path).json() == event
    assert client.post(other_calendar, json=EVENT).status_code == 201
    assert calendar_events(client) == [event]

    with connection(tmp_path) as db:
        db.execute("DELETE FROM members WHERE site='123456'")
    assert client.get(path).status_code == 404
    assert client.put(path, json=update).status_code == 404
    assert remove_event(client, path, 1).status_code == 404
    client.post("/api/logout", json={})
    assert client.get(path).status_code == 401
    assert client.post(other_calendar, json=EVENT).status_code == 401
    assert client.put(other_path, json=update).status_code == 401
    assert remove_event(client, other_path, 1).status_code == 401


def test_calendar_migrates_existing_database_and_persists_on_restart(client, tmp_path):
    with connection(tmp_path) as db:
        db.execute("DROP TABLE calendar_events")
    with TestClient(create_app(tmp_path), base_url=ORIGIN, headers=client.headers,
                    cookies=client.cookies) as restarted:
        assert restarted.get("/api/sites/123456").json()["values"] == {"contact.phone": "123456789"}
        response = restarted.post(CALENDAR, json=EVENT)
        assert response.status_code == 201
        event = response.json()
    with TestClient(create_app(tmp_path), base_url=ORIGIN, cookies=client.cookies) as restarted:
        assert calendar_events(restarted) == [event]
        assert restarted.get("/calendar.js").status_code == 200


def test_connected_website_and_booking_agenda_are_site_scoped(client, tmp_path, monkeypatch):
    settings = {"url": "http://127.0.0.1:8002/", "booking_key": "test-key"}
    (tmp_path / "webagent.json").write_text(json.dumps({"123456": settings}))
    link = client.get("/api/sites/123456").json()
    assert "public_url" not in link
    assert link["booking_calendar"] is True
    assert "booking_key" not in link
    event = {"id": "booking:evt", "source": "booking", "title": "Cita"}

    def fetch(connection, site, start, end):
        assert connection == settings and site == "123456"
        assert str(start) == str(end) == "2026-12-23"
        return [event]

    monkeypatch.setattr("studio.app.booking_events", fetch)
    query = "/calendar/bookings?start=2026-12-23&end=2026-12-23"
    assert client.get("/api/sites/123456" + query).json() == [event]
    assert client.get("/api/sites/654321" + query).status_code == 404
    assert calendar_events(client) == []
    client.post("/api/logout", json={})
    assert client.get("/api/sites/123456" + query).status_code == 401
