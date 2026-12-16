import hmac
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from fastapi import Header, HTTPException, Response
from google.auth.exceptions import GoogleAuthError
from googleapiclient.errors import HttpError


def agenda_event(event, timezone):
    start, end = event["start"], event["end"]
    if "date" in start:
        starts_on = date.fromisoformat(start["date"])
        ends_on = date.fromisoformat(end["date"]) - timedelta(days=1)
        start_time = end_time = None
    else:
        starts_at = datetime.fromisoformat(start["dateTime"]).astimezone(timezone)
        ends_at = datetime.fromisoformat(end["dateTime"]).astimezone(timezone)
        starts_on, ends_on = starts_at.date(), ends_at.date()
        start_time, end_time = starts_at.strftime("%H:%M"), ends_at.strftime("%H:%M")
    return {
        "id": "booking:" + event["id"],
        "title": event.get("summary") or "Reserva",
        "description": "",
        "starts_on": starts_on,
        "ends_on": ends_on,
        "start_time": start_time,
        "end_time": end_time,
        "source": "booking",
    }


def register_studio_calendar(app, publication, provider, configuration):
    timezone = ZoneInfo(configuration.timezone)
    legacy_service_ids = set()
    if publication.include_legacy_bookings:
        legacy_service_ids.update(option.id for group in (
            configuration.services, configuration.pending_arrival_types, configuration.inquiry_types,
        ) for option in group)

    @app.get("/internal/studio/bookings", include_in_schema=False)
    def studio_bookings(
        site: str, start: date, end: date, response: Response,
        authorization: str = Header(default=""),
    ):
        if site != publication.site or not hmac.compare_digest(
            authorization.encode(), ("Bearer " + publication.booking_key).encode(),
        ):
            raise HTTPException(404)
        if not 0 <= (end - start).days < 62 or end == date.max:
            raise HTTPException(422, "Intervalo de calendario inválido.")
        lower = datetime.combine(start, time.min, timezone)
        upper = datetime.combine(end + timedelta(days=1), time.min, timezone)
        try:
            events = provider.list_booking_events(
                lower, upper, project_ids=publication.booking_project_ids, legacy_service_ids=legacy_service_ids,
            )
            result = [agenda_event(event, timezone) for event in events]
        except (GoogleAuthError, HttpError, OSError):
            raise HTTPException(503, "Google Calendar no está disponible.")
        response.headers["Cache-Control"] = "no-store"
        return result
