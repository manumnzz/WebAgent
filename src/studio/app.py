import asyncio
import hashlib
import json
import os
import secrets
import time
from contextlib import asynccontextmanager
from datetime import date
from threading import BoundedSemaphore
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from studio import calendar, reservations
from studio.booking_mail import SMTPSettings, deliver_queued, smtp_accounts_from_env
from studio.store import SCHEMA, connection, derive, render
from studio.webagent import booking_events, website_connection

LOGIN_LIMIT = BoundedSemaphore(2)
UI = Path(__file__).parent / "ui"
ORIGIN = "http://127.0.0.1:8010"
STATIC_POLICY = ("sandbox allow-same-origin; default-src 'none'; img-src 'self' data:; "
                 "style-src 'self' 'unsafe-inline'; font-src 'self'; "
                 "base-uri 'none'; form-action 'none'; frame-ancestors 'self'")
PANEL_POLICY = ("default-src 'self'; object-src 'none'; base-uri 'none'; "
                "frame-ancestors 'none'; form-action 'self'")


class Login(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=512)


class Update(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int
    values: dict[str, str] = Field(default_factory=dict, max_length=500)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def authenticate(db, credentials, address, *, secure_cookie=False):
    email = credentials.email.strip().lower()
    now = int(time.time())
    user = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    db.execute("DELETE FROM failures WHERE stamp < ?", (now - 300,))
    db.execute("DELETE FROM sessions WHERE expires <= ?", (now,))
    limits = [(digest(email), 6), (address, 20)]
    for subject, limit in limits:
        count = db.execute("SELECT count(*) FROM failures WHERE subject=?", (subject,)).fetchone()[0]
        if count >= limit:
            return JSONResponse({"detail": "Espera cinco minutos para volver a entrar."}, 429)
    attempts = [db.execute("INSERT INTO failures VALUES(?,?)", (subject, now)).lastrowid
                for subject, _ in limits]
    db.commit()
    key = derive(credentials.password, user["salt"] if user else bytes(16))
    if not user or not secrets.compare_digest(key, user["verifier"]):
        return JSONResponse({"detail": "Correo o contraseña incorrectos."}, 401)
    db.execute("BEGIN IMMEDIATE")
    current = db.execute("SELECT verifier FROM users WHERE email=?", (email,)).fetchone()
    if not current or not secrets.compare_digest(key, current["verifier"]):
        return JSONResponse({"detail": "Correo o contraseña incorrectos."}, 401)
    db.execute("DELETE FROM failures WHERE rowid IN (?,?)", attempts)
    token = secrets.token_urlsafe(32)
    db.execute("INSERT INTO sessions VALUES(?,?,?)", (digest(token), email, now + 28800))
    response = JSONResponse({"ok": True})
    response.set_cookie("studio_session", token, httponly=True, samesite="strict", max_age=28800,
                        secure=secure_cookie)
    return response


def account(db, request):
    token = digest(request.cookies.get("studio_session", ""))
    row = db.execute("SELECT email FROM sessions WHERE digest=? AND expires>?",
                     (token, int(time.time()))).fetchone()
    if not row:
        raise HTTPException(401, "Inicia sesión.")
    return row[0]


def authorized_site(db, request, site):
    email = account(db, request)
    row = db.execute("""SELECT sites.*, members.email AS actor FROM sites
                        JOIN members ON members.site=sites.id WHERE id=? AND email=?""",
                     (site, email)).fetchone()
    if not row:
        raise HTTPException(404, "Sitio no disponible.")
    return row


def create_app(root, *, origin=None):
    origin = origin or os.getenv("STUDIO_ORIGIN") or ORIGIN
    @asynccontextmanager
    async def lifespan(app):
        with connection(root) as db:
            db.executescript(SCHEMA)
        mail = SMTPSettings.from_env()
        mail_accounts = smtp_accounts_from_env()
        if mail is None and not mail_accounts:
            yield
            return
        stop = asyncio.Event()
        worker = asyncio.create_task(deliver_queued(root, mail, stop, accounts=mail_accounts))
        try:
            yield
        finally:
            stop.set()
            await worker

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[urlsplit(origin).hostname, "127.0.0.1"])
    reservations.register_routes(app, root, authorized_site, public=False)
    reservations.register_routes(app, root, authorized_site, public=True)

    @app.middleware("http")
    async def protect(request, call_next):
        if request.method in {"POST", "PUT", "DELETE"}:
            headers = request.headers
            if not request.url.path.startswith("/business/") and (
                headers.get("origin") != origin or headers.get("content-type") != "application/json"
                or headers.get("x-studio") != "1"
            ):
                return JSONResponse({"detail": "Origen inválido."}, 403)
            length = headers.get("content-length", "")
            if not length.isdecimal() or len(length) > 6 or int(length) > 128000:
                return JSONResponse({"detail": "Solicitud demasiado grande."}, 413)
        response = await call_next(request)
        response.headers.setdefault("Content-Security-Policy", PANEL_POLICY)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.post("/api/login")
    def login(request: Request, credentials: Login):
        with LOGIN_LIMIT, connection(root) as db:
            return authenticate(db, credentials, request.client.host, secure_cookie=origin.startswith("https://"))

    @app.post("/api/logout")
    def logout(request: Request):
        with connection(root) as db:
            db.execute("DELETE FROM sessions WHERE digest=?",
                       (digest(request.cookies.get("studio_session", "")),))
        response = JSONResponse({"ok": True})
        response.delete_cookie("studio_session")
        return response

    @app.get("/api/sites")
    def sites(request: Request):
        with connection(root) as db:
            email = account(db, request)
            rows = db.execute("""SELECT id,name FROM sites JOIN members ON site=id
                                 WHERE email=? ORDER BY name""", (email,))
            return {"email": email, "sites": [dict(row) for row in rows]}

    @app.get("/api/sites/{site}")
    def detail(site: str, request: Request):
        with connection(root) as db:
            row = authorized_site(db, request, site)
            settings = website_connection(root, site)
            config = reservations.booking_config(db, site, required=False)
            releases = db.execute("""SELECT revision, stamp FROM releases WHERE site=?
                                     ORDER BY revision DESC LIMIT 20""", (site,))
            views = db.execute("""SELECT day,hits FROM views WHERE site=?
                                  AND day>=date('now','-6 day')""", (site,))
            return dict(name=row["name"], revision=row["revision"], live=row["live"],
                        values=json.loads(row["draft"]), views=dict(views.fetchall()),
                        releases=[dict(item) for item in releases],
                        reservations_enabled=config is not None,
                        booking_timezone=config.timezone if config else "Europe/Madrid",
                        booking_calendar=bool(not config and settings and settings.get("booking_key")))

    @app.get("/api/sites/{site}/calendar")
    def events(site: str, start: date, end: date, request: Request, include_cancelled: bool = False):
        with connection(root) as db:
            authorized_site(db, request, site)
            return calendar.list_events(db, site, start, end) + reservations.agenda(
                db, site, start, end, include_cancelled=include_cancelled,
            )

    @app.get("/api/sites/{site}/calendar/bookings")
    def bookings(site: str, start: date, end: date, request: Request):
        with connection(root) as db:
            authorized_site(db, request, site)
        settings = website_connection(root, site)
        if not settings or not settings.get("booking_key"):
            return []
        if not 0 <= (end - start).days < 62:
            raise HTTPException(422, "Selecciona un intervalo de hasta 62 días.")
        return booking_events(settings, site, start, end)

    @app.get("/api/sites/{site}/calendar/{event_id}")
    def event_detail(site: str, event_id: str, request: Request):
        with connection(root) as db:
            authorized_site(db, request, site)
            return calendar.get_event(db, site, event_id)

    @app.post("/api/sites/{site}/calendar", status_code=201)
    def add_event(site: str, payload: calendar.EventDetails, request: Request):
        with connection(root) as db:
            db.execute("BEGIN IMMEDIATE")
            authorized_site(db, request, site)
            return calendar.create_event(db, site, payload)

    @app.put("/api/sites/{site}/calendar/{event_id}")
    def edit_event(site: str, event_id: str, payload: calendar.EventUpdate, request: Request):
        with connection(root) as db:
            db.execute("BEGIN IMMEDIATE")
            authorized_site(db, request, site)
            return calendar.update_event(db, site, event_id, payload)

    @app.delete("/api/sites/{site}/calendar/{event_id}", status_code=204)
    def remove_event(site: str, event_id: str, payload: calendar.EventRevision, request: Request):
        with connection(root) as db:
            db.execute("BEGIN IMMEDIATE")
            authorized_site(db, request, site)
            calendar.delete_event(db, site, event_id, payload.revision)

    @app.post("/api/sites/{site}/{action}")
    def change(site: str, action: str, payload: Update, request: Request):
        with connection(root) as db:
            db.execute("BEGIN IMMEDIATE")
            row = authorized_site(db, request, site)
            if row["revision"] != payload.revision:
                raise HTTPException(409, "Hay una versión más reciente. Recarga antes de guardar.")
            draft = json.loads(row["draft"])
            if action == "save":
                draft.update(payload.values)
            elif action == "publish":
                if row["live"] == row["revision"] or payload.values:
                    raise HTTPException(409, "Publica solo un borrador guardado.")
            elif action == "restore":
                version = db.execute("SELECT content FROM releases WHERE site=? AND revision=?",
                                     (site, payload.values.get("version"))).fetchone()
                if not version:
                    raise HTTPException(404, "Versión no disponible.")
                draft = json.loads(version[0])
            else:
                raise HTTPException(404)
            try:
                values, html = render(row, draft)
            except ValueError:
                raise HTTPException(422, "Revisa los valores y formatos de contacto.")
            if action == "publish":
                db.execute("INSERT INTO releases(site,revision,html,content,actor) VALUES(?,?,?,?,?)",
                           (site, row["revision"], html, row["draft"], row["actor"]))
                db.execute("UPDATE sites SET live=revision WHERE id=?", (site,))
            else:
                db.execute("UPDATE sites SET draft=?, revision=revision+1 WHERE id=?",
                           (json.dumps(values), site))
            return {"ok": True}

    @app.get("/web/{site}/")
    @app.get("/preview/{site}/")
    def document(site: str, request: Request):
        with connection(root) as db:
            if request.url.path.startswith("/preview/"):
                row = authorized_site(db, request, site)
                _, html = render(row, json.loads(row["draft"]))
            else:
                release = db.execute("""SELECT html FROM releases JOIN sites ON site=id
                                        WHERE site=? AND releases.revision=sites.live""", (site,)).fetchone()
                if not release:
                    raise HTTPException(404)
                html = release[0]
                db.execute("""INSERT INTO views VALUES(?,date('now'),1)
                              ON CONFLICT(site,day) DO UPDATE SET hits=hits+1""", (site,))
            return HTMLResponse(html, headers={"Content-Security-Policy": STATIC_POLICY})

    @app.get("/web/{site}/{asset:path}")
    @app.get("/preview/{site}/{asset:path}")
    def resource(site: str, asset: str, request: Request):
        with connection(root) as db:
            if request.url.path.startswith("/preview/"):
                authorized_site(db, request, site)
            elif not db.execute("SELECT 1 FROM sites WHERE id=? AND live IS NOT NULL", (site,)).fetchone():
                raise HTTPException(404)
        directory = root / site
        path = (directory / asset).resolve()
        if not path.is_relative_to(directory.resolve()) or not path.is_file():
            raise HTTPException(404)
        return FileResponse(path, headers={"Content-Security-Policy": STATIC_POLICY})

    @app.get("/")
    @app.get("/{page}")
    def panel(page: str = ""):
        if page in {"studio.css", "studio.js", "calendar.js", "reservations.js"}:
            return FileResponse(UI / page)
        if page and not page.isdecimal():
            raise HTTPException(404)
        return FileResponse(UI / "index.html")

    return app
