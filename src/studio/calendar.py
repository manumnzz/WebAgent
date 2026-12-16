from datetime import date
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator


class EventDetails(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)
    starts_on: date
    ends_on: date
    start_time: str | None = Field(default=None, pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
    end_time: str | None = Field(default=None, pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")

    @model_validator(mode="after")
    def validate_interval(self):
        if (self.start_time is None) != (self.end_time is None):
            raise ValueError("Indica ambas horas para un evento con horario.")
        if self.ends_on < self.starts_on or (
            self.starts_on == self.ends_on
            and self.start_time is not None
            and self.end_time <= self.start_time
        ):
            raise ValueError("El evento debe terminar después de empezar.")
        return self


class EventRevision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision: int = Field(strict=True, gt=0, le=2**63 - 1)


class EventUpdate(EventDetails, EventRevision):
    pass


def list_events(db, site, start, end):
    if not 0 <= (end - start).days < 62:
        raise HTTPException(422, "Selecciona un intervalo de hasta 62 días.")
    rows = db.execute(
        """SELECT id,title,description,starts_on,ends_on,start_time,end_time,revision
           FROM calendar_events
           WHERE site=? AND starts_on<=?
             AND (ends_on>? OR (ends_on=? AND end_time IS NOT '00:00'))
           ORDER BY starts_on,start_time,title,id""",
        (site, end.isoformat(), start.isoformat(), start.isoformat()),
    )
    return [dict(row) for row in rows]


def get_event(db, site, event_id):
    row = db.execute(
        """SELECT id,title,description,starts_on,ends_on,start_time,end_time,revision
           FROM calendar_events WHERE site=? AND id=?""",
        (site, event_id),
    ).fetchone()
    if row is None:
        raise HTTPException(404, "Evento no disponible.")
    return dict(row)


def event_values(event):
    return (
        event.title, event.description, event.starts_on.isoformat(), event.ends_on.isoformat(),
        event.start_time, event.end_time,
    )


def create_event(db, site, event):
    event_id = uuid4().hex
    db.execute(
        """INSERT INTO calendar_events(site,id,title,description,starts_on,ends_on,start_time,end_time)
           VALUES(?,?,?,?,?,?,?,?)""",
        (site, event_id, *event_values(event)),
    )
    return get_event(db, site, event_id)


def update_event(db, site, event_id, event):
    cursor = db.execute(
        """UPDATE calendar_events
           SET title=?,description=?,starts_on=?,ends_on=?,start_time=?,end_time=?,revision=revision+1
           WHERE site=? AND id=? AND revision=?""",
        (*event_values(event), site, event_id, event.revision),
    )
    check_revision(db, site, event_id, cursor)
    return get_event(db, site, event_id)


def delete_event(db, site, event_id, revision):
    cursor = db.execute(
        "DELETE FROM calendar_events WHERE site=? AND id=? AND revision=?",
        (site, event_id, revision),
    )
    check_revision(db, site, event_id, cursor)


def check_revision(db, site, event_id, cursor):
    if cursor.rowcount == 0:
        get_event(db, site, event_id)
        raise HTTPException(409, "El evento ha cambiado. Cierra el formulario y vuelve a abrirlo.")
