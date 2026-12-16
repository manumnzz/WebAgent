import hashlib
import hmac
import json
import secrets
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from capabilities.booking.booking_manager import BookingManager
from capabilities.models.booking import BookingConfiguration, CalendarBusyInterval
from studio.booking_mail import enqueue, valid_address
from studio.store import connection


def key_hash(key):
    return hashlib.sha256(key.encode()).hexdigest()


class ReservationInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    email: str | None = Field(default=None, max_length=254)
    phone: str | None = Field(default=None, max_length=50)
    service_id: str = Field(min_length=1, max_length=120)
    notes: str | None = Field(default=None, max_length=2000)
    booking_date: date | None = None
    booking_time: time | None = None

    @field_validator("email")
    @classmethod
    def check_email(cls, value):
        if value and not valid_address(value):
            raise ValueError("Introduce un correo electrónico válido.")
        return value or None


class ReservationUpdate(ReservationInput):
    revision: int = Field(strict=True, gt=0)


class CancelReservation(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    revision: int = Field(strict=True, gt=0)
    reason: str | None = Field(default=None, max_length=1500)


class BusyCalendar:
    def __init__(self, db, site, excluded=None):
        self.db = db
        self.site = site
        self.excluded = excluded

    def get_busy_intervals(self, start, end):
        rows = self.db.execute(
            """SELECT starts_at,ends_at FROM reservations WHERE site=? AND cancelled=0
               AND mode='confirmed' AND id IS NOT ? AND starts_at<? AND ends_at>?""",
            (self.site, self.excluded, utc(end), utc(start)),
        )
        return [CalendarBusyInterval(start=row[0], end=row[1]) for row in rows]


def utc(value):
    return value.astimezone(timezone.utc).isoformat()


def options(config):
    return {
        option.id: (mode, option)
        for mode, group in (("confirmed", config.services), ("pending", config.pending_arrival_types),
                            ("inquiry", config.inquiry_types))
        for option in group
    }


def get_option(config, service_id):
    option = options(config).get(service_id)
    if option is None:
        raise HTTPException(422, "Selecciona un servicio disponible.")
    return option


def slots(db, site, config, day, service_id, excluded=None):
    mode, _ = get_option(config, service_id)
    if mode == "inquiry":
        return []
    zone = ZoneInfo(config.timezone)
    now = datetime.now(zone)
    if day < now.date() or day == date.max:
        return []
    manager = BookingManager(config, BusyCalendar(db, site, excluded))
    available = (manager.get_available_slots if mode == "confirmed" else
                 manager.get_available_arrival_slots)(day, service_id)
    return [slot for slot in available if slot > now]


def reservation_slot(db, site, config, payload, previous=None):
    mode, option = get_option(config, payload.service_id)
    if not (payload.email or payload.phone):
        raise HTTPException(422, "Indica un correo electrónico o un teléfono.")
    if mode != "confirmed" and not payload.notes:
        raise HTTPException(422, "Indica el motivo de la solicitud.")
    zone = ZoneInfo(config.timezone)
    if mode == "inquiry":
        day = (datetime.fromisoformat(previous["starts_at"]).astimezone(zone).date()
               if previous and previous["mode"] == "inquiry" else datetime.now(zone).date())
        start = datetime.combine(day, time.min, zone)
        return mode, option.name, start, start + timedelta(days=1)
    if not payload.booking_date or payload.booking_time is None or payload.booking_time.tzinfo:
        raise HTTPException(422, "Selecciona una fecha y una hora.")
    start = datetime.combine(payload.booking_date, payload.booking_time, zone)
    unchanged = previous and previous["mode"] == mode and previous["starts_at"] == utc(start) and (
        json.loads(previous["payload"])["service_id"] == payload.service_id
    )
    if unchanged:
        return mode, option.name, start, datetime.fromisoformat(previous["ends_at"]).astimezone(zone)
    if start not in slots(db, site, config, payload.booking_date, payload.service_id,
                          previous["id"] if previous else None):
        raise HTTPException(409, "Ese horario ya no está disponible.")
    duration = option.duration_minutes if mode == "confirmed" else config.slot_interval_minutes
    return mode, option.name, start, start + timedelta(minutes=duration)


def lookup(db, site, reservation_id, request, public):
    row = db.execute("SELECT * FROM reservations WHERE site=? AND id=?", (site, reservation_id)).fetchone()
    if row is None or (public and not hmac.compare_digest(
        row["code_hash"], key_hash(request.headers.get("x-booking-code", "")),
    )):
        raise HTTPException(404, "Reserva no disponible.")
    return row


def representation(row, config):
    zone = ZoneInfo(config.timezone)
    start = datetime.fromisoformat(row["starts_at"]).astimezone(zone)
    end = datetime.fromisoformat(row["ends_at"]).astimezone(zone)
    inquiry = row["mode"] == "inquiry"
    payload = json.loads(row["payload"])
    return {
        **payload, "id": row["id"], "event_id": row["id"], "revision": row["revision"],
        "status": "cancelled" if row["cancelled"] else row["mode"],
        "mode": row["mode"], "service_name": row["service_name"], "source": "reservation",
        "title": f'{row["service_name"]} · {payload["first_name"]} {payload["last_name"]}',
        "description": payload["notes"] or "", "starts_on": start.date(),
        "ends_on": (end - timedelta(days=1)).date() if inquiry else end.date(),
        "start_time": None if inquiry else start.strftime("%H:%M"),
        "end_time": None if inquiry else end.strftime("%H:%M"),
    }


def booking_config(db, site, *, required=True):
    row = db.execute("SELECT * FROM booking_sites WHERE site=?", (site,)).fetchone()
    if row:
        return BookingConfiguration.model_validate_json(row["configuration"])
    if required:
        raise HTTPException(404, "Reservas no configuradas.")
    return None


def agenda(db, site, start, end, *, include_cancelled=False):
    config = booking_config(db, site, required=False)
    if config is None:
        return []
    zone = ZoneInfo(config.timezone)
    lower = utc(datetime.combine(start, time.min, zone))
    upper = utc(datetime.combine(end, time.max, zone))
    rows = db.execute(
        """SELECT r.*, e.id AS mail_id, e.sent_at, c.reason AS cancellation_reason
           FROM reservations AS r
           LEFT JOIN booking_emails AS e ON e.site=r.site AND e.reservation=r.id
                AND e.kind=CASE WHEN r.cancelled=1 THEN 'cancelled' ELSE 'created' END
           LEFT JOIN reservation_cancellations AS c ON c.site=r.site AND c.reservation=r.id
           WHERE r.site=? AND (r.cancelled=0 OR ?) AND r.starts_at<=? AND r.ends_at>?
           ORDER BY r.starts_at,r.id""", (site, include_cancelled, upper, lower),
    )
    return [
        {**representation(row, config),
         "mail_status": ("sent" if row["sent_at"] is not None else "pending") if row["mail_id"] else None,
         "cancellation_reason": row["cancellation_reason"]}
        for row in rows
    ]


def register_routes(app, root, authorize_owner, *, public):
    router = APIRouter(prefix="/business/{site}/booking" if public else "/api/sites/{site}/reservations")

    def authorize(db, site, request):
        if public:
            scheme, _, key = request.headers.get("authorization", "").partition(" ")
            row = db.execute("SELECT 1 FROM booking_gateways WHERE site=? AND gateway_hash=?",
                             (site, key_hash(key))).fetchone()
            if not row or scheme != "Bearer":
                raise HTTPException(404, "Reservas no configuradas.")
        else:
            authorize_owner(db, request, site)
        return booking_config(db, site)

    @router.get("/options")
    def list_options(site: str, request: Request):
        with connection(root) as db:
            config = authorize(db, site, request)
            return [{"id": option.id, "mode": mode, "name": option.name,
                     "duration_minutes": getattr(option, "duration_minutes", None)}
                    for mode, option in options(config).values()]

    @router.get("/availability")
    @router.get("/request-availability")
    def availability(site: str, request: Request, booking_date: date, service_id: str, booking_id: str = ""):
        with connection(root) as db:
            config = authorize(db, site, request)
            if booking_id:
                lookup(db, site, booking_id, request, public)
            return {"available_slots": [slot.strftime("%H:%M") for slot in
                                        slots(db, site, config, booking_date, service_id, booking_id)]}

    @router.post("", status_code=201)
    @router.post("/requests", status_code=201)
    @router.post("/inquiries", status_code=201)
    def create(site: str, request: Request, payload: ReservationInput):
        with connection(root) as db:
            db.execute("BEGIN IMMEDIATE")
            config = authorize(db, site, request)
            mode, name, start, end = reservation_slot(db, site, config, payload)
            reservation_id, code = secrets.token_hex(16), secrets.token_urlsafe(32)
            db.execute(
                """INSERT INTO reservations(site,id,code_hash,payload,mode,service_name,starts_at,ends_at)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (site, reservation_id, key_hash(code), payload.model_dump_json(), mode, name, utc(start), utc(end)),
            )
            result = representation(lookup(db, site, reservation_id, request, False), config)
            enqueue(db, site, config, result, code=code)
            return {**result, "manage_token": code}

    @router.get("/{reservation_id}")
    def detail(site: str, reservation_id: str, request: Request):
        with connection(root) as db:
            config = authorize(db, site, request)
            row = lookup(db, site, reservation_id, request, public)
            result = representation(row, config)
            if row["cancelled"]:
                cancellation = db.execute(
                    "SELECT reason FROM reservation_cancellations WHERE site=? AND reservation=?",
                    (site, reservation_id),
                ).fetchone()
                if cancellation:
                    result["cancellation_reason"] = cancellation["reason"]
            return result

    @router.put("/{reservation_id}")
    def edit(site: str, reservation_id: str, request: Request, payload: ReservationUpdate):
        with connection(root) as db:
            db.execute("BEGIN IMMEDIATE")
            config = authorize(db, site, request)
            row = lookup(db, site, reservation_id, request, public)
            if row["cancelled"] or row["revision"] != payload.revision:
                raise HTTPException(409, "La reserva ha cambiado. Recarga antes de editar.")
            mode, name, start, end = reservation_slot(db, site, config, payload, row)
            db.execute(
                """UPDATE reservations SET payload=?,mode=?,service_name=?,starts_at=?,ends_at=?,revision=revision+1
                   WHERE site=? AND id=?""",
                (payload.model_dump_json(exclude={"revision"}), mode, name, utc(start), utc(end), site, reservation_id),
            )
            return representation(lookup(db, site, reservation_id, request, public), config)

    @router.delete("/{reservation_id}", status_code=204)
    def cancel(site: str, reservation_id: str, request: Request, payload: CancelReservation):
        with connection(root) as db:
            db.execute("BEGIN IMMEDIATE")
            config = authorize(db, site, request)
            row = lookup(db, site, reservation_id, request, public)
            if not row["cancelled"]:
                if row["revision"] != payload.revision:
                    raise HTTPException(409, "La reserva ha cambiado. Recarga antes de cancelarla.")
                if not public and not payload.reason:
                    raise HTTPException(422, "Indica el motivo de la cancelación.")
                reason = payload.reason or "Cancelaste la reserva desde el enlace de gestión."
                db.execute("UPDATE reservations SET cancelled=1, revision=revision+1 WHERE site=? AND id=?",
                           (site, reservation_id))
                db.execute("INSERT INTO reservation_cancellations VALUES(?,?,?)", (site, reservation_id, reason))
                enqueue(db, site, config, representation(row, config), reason=reason)
        return Response(status_code=204)

    app.include_router(router, include_in_schema=False)
