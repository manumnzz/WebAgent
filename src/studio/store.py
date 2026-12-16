import hashlib
import secrets
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from editing.binder import ContentBinder, get_field_value
from editing.bindings import EditingPlan

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(email TEXT PRIMARY KEY, salt BLOB, verifier BLOB);
CREATE TABLE IF NOT EXISTS sessions(
    digest TEXT PRIMARY KEY, email TEXT REFERENCES users, expires INTEGER
);
CREATE TABLE IF NOT EXISTS failures(subject TEXT, stamp INTEGER);
CREATE TABLE IF NOT EXISTS sites(
    id TEXT PRIMARY KEY, name TEXT, base TEXT, contract TEXT, draft TEXT,
    revision INTEGER DEFAULT 1, live INTEGER
);
CREATE TABLE IF NOT EXISTS members(
    site TEXT REFERENCES sites, email TEXT REFERENCES users,
    PRIMARY KEY(site,email)
);
CREATE TABLE IF NOT EXISTS releases(
    site TEXT REFERENCES sites, revision INTEGER, html TEXT, content TEXT,
    actor TEXT, stamp TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(site,revision)
);
CREATE TABLE IF NOT EXISTS views(
    site TEXT REFERENCES sites, day TEXT, hits INTEGER, PRIMARY KEY(site,day)
);
CREATE TABLE IF NOT EXISTS calendar_events(
    site TEXT NOT NULL REFERENCES sites ON DELETE CASCADE,
    id TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    starts_on TEXT NOT NULL,
    ends_on TEXT NOT NULL,
    start_time TEXT,
    end_time TEXT,
    revision INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY(site,id)
);
CREATE INDEX IF NOT EXISTS calendar_events_dates ON calendar_events(site,starts_on,ends_on);
CREATE TABLE IF NOT EXISTS booking_sites(
    site TEXT PRIMARY KEY REFERENCES sites ON DELETE CASCADE,
    configuration TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS booking_gateways(
    site TEXT NOT NULL REFERENCES booking_sites ON DELETE CASCADE,
    gateway_hash TEXT NOT NULL, PRIMARY KEY(site,gateway_hash)
);
CREATE TABLE IF NOT EXISTS reservations(
    site TEXT NOT NULL REFERENCES booking_sites ON DELETE CASCADE,
    id TEXT NOT NULL, code_hash TEXT NOT NULL, payload TEXT NOT NULL,
    service_name TEXT NOT NULL, mode TEXT NOT NULL,
    starts_at TEXT NOT NULL, ends_at TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 1, cancelled INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (site,id)
);
CREATE INDEX IF NOT EXISTS reservation_dates ON reservations(site,cancelled,starts_at,ends_at);
CREATE TABLE IF NOT EXISTS booking_public_urls(
    site TEXT PRIMARY KEY REFERENCES booking_sites ON DELETE CASCADE,
    origin TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS booking_mail_accounts(
    site TEXT PRIMARY KEY REFERENCES booking_sites ON DELETE CASCADE,
    email TEXT NOT NULL,
    FOREIGN KEY(site,email) REFERENCES members(site,email) ON DELETE CASCADE ON UPDATE CASCADE
);
CREATE TABLE IF NOT EXISTS reservation_cancellations(
    site TEXT NOT NULL, reservation TEXT NOT NULL, reason TEXT NOT NULL,
    PRIMARY KEY(site,reservation),
    FOREIGN KEY(site,reservation) REFERENCES reservations(site,id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS booking_emails(
    id INTEGER PRIMARY KEY,
    site TEXT NOT NULL, reservation TEXT NOT NULL, kind TEXT NOT NULL,
    recipient TEXT, subject TEXT NOT NULL, body TEXT, management_path TEXT,
    due_at INTEGER NOT NULL DEFAULT 0, attempts INTEGER NOT NULL DEFAULT 0, sent_at INTEGER,
    UNIQUE(site,reservation,kind),
    FOREIGN KEY(site,reservation) REFERENCES reservations(site,id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS booking_emails_due ON booking_emails(due_at,id) WHERE sent_at IS NULL;
"""


@contextmanager
def connection(root: Path):
    db = sqlite3.connect(root / "studio.sqlite", timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    try:
        with db:
            yield db
    finally:
        db.close()


def derive(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=2**17, r=8, p=1,
                          maxmem=256 * 1024**2)


def create_user(db, email, password):
    if len(password) < 14:
        raise ValueError("Usa al menos 14 caracteres.")
    salt = secrets.token_bytes(16)
    db.execute("INSERT INTO users VALUES(?,?,?)", (email, salt, derive(password, salt)))


def reset_password(db, email, password):
    if not 14 <= len(password) <= 512:
        raise ValueError("Usa entre 14 y 512 caracteres.")
    salt = secrets.token_bytes(16)
    verifier = derive(password, salt)
    result = db.execute("UPDATE users SET salt=?,verifier=? WHERE email=?", (salt, verifier, email))
    if result.rowcount == 0:
        raise ValueError("La cuenta no existe.")
    db.execute("DELETE FROM sessions WHERE email=?", (email,))
    db.execute("DELETE FROM failures WHERE subject=?", (hashlib.sha256(email.encode()).hexdigest(),))


def rename_user(db, old_email, new_email):
    source = db.execute("SELECT salt,verifier FROM users WHERE email=?", (old_email,)).fetchone()
    if source is None:
        raise ValueError("La cuenta de origen no existe.")
    if db.execute("SELECT 1 FROM users WHERE email=?", (new_email,)).fetchone():
        raise ValueError("Ya existe una cuenta con ese correo.")
    db.execute("INSERT INTO users VALUES(?,?,?)", (new_email, source["salt"], source["verifier"]))
    db.execute("UPDATE members SET email=? WHERE email=?", (new_email, old_email))
    db.execute("UPDATE sessions SET email=? WHERE email=?", (new_email, old_email))
    db.execute("DELETE FROM users WHERE email=?", (old_email,))


def fields(plan):
    return {item.field_path: get_field_value(plan.content, item.field_path)
            for item in plan.bindings}


def render(site, changes):
    plan = EditingPlan.model_validate_json(site["contract"])
    allowed = fields(plan)
    if set(changes) - allowed.keys():
        raise ValueError("Campo desconocido")
    services = {s.id: s for s in plan.content.services}
    hours = {h.day: h for h in plan.content.opening_hours}
    for path, value in changes.items():
        if value == allowed[path]:
            continue
        if not value.strip() or not value.isprintable():
            raise ValueError("Campo vacío")
        parts = path.split(".")
        if parts[0] == "contact":
            target = plan.content.contact
        elif parts[0] == "services":
            target = services[parts[1]]
        else:
            target = hours[parts[1]]
        setattr(target, parts[-1], value.strip())
    html = ContentBinder().apply(site["base"], plan)
    return fields(plan), html
