import json
import os
import re
from pathlib import Path
from shutil import copyfile
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request as UpstreamRequest, build_opener

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse

STATIC = Path(__file__).parent / "static"


def write_booking_pages(website):
    for path, template in (
        ("reservar/index.html", "studio-booking.html"),
        ("reservar/gestionar/index.html", "manage-booking.html"),
    ):
        destination = website / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        copyfile(STATIC / template, destination)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def forward(url, method, body, headers):
    opener = build_opener(ProxyHandler({}), NoRedirect())
    try:
        result = opener.open(UpstreamRequest(url, method=method, data=body, headers=headers), timeout=10)
    except HTTPError as error:
        result = error
    except (OSError, URLError):
        raise HTTPException(503, "El servicio de reservas no está disponible.")
    with result:
        if 300 <= result.status < 400:
            raise HTTPException(502, "La dirección del servicio de reservas no es válida.")
        return Response(result.read(), status_code=result.status,
                        media_type="application/json", headers={"Cache-Control": "no-store"})


def create_studio_booking_app(project_root):
    app = FastAPI(title="Reservas", docs_url=None, redoc_url=None, openapi_url=None)
    origin = os.environ.get("WEBAGENT_STUDIO_URL", "http://127.0.0.1:8010").rstrip("/")
    parsed = urlsplit(origin)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.path or parsed.query or parsed.fragment:
        raise ValueError("WEBAGENT_STUDIO_URL debe contener el origen de Studio.")

    @app.get("/reservar")
    def booking_page():
        return FileResponse(STATIC / "studio-booking.html")

    @app.get("/reservar/gestionar")
    def manage_page():
        return FileResponse(STATIC / "manage-booking.html", headers={"Referrer-Policy": "no-referrer"})

    @app.api_route("/booking", methods=["POST"])
    @app.api_route("/booking/{action}", methods=["GET", "POST", "PUT", "DELETE"])
    async def proxy(request: Request, action: str = ""):
        if action and action not in {"options", "availability", "request-availability", "requests", "inquiries"}:
            if not re.fullmatch(r"[a-f0-9]{32}", action):
                raise HTTPException(404)
        path = project_root / "config/studio.json"
        if not path.is_file():
            raise HTTPException(503, "El negocio todavía está configurando las reservas.")
        settings = json.loads(path.read_text(encoding="utf-8"))
        site, key = str(settings.get("site", "")), settings.get("booking_key")
        if not re.fullmatch(r"[0-9]{6,20}", site) or not key:
            raise HTTPException(503, "El negocio todavía está configurando las reservas.")
        body = None
        headers = {"Authorization": "Bearer " + key}
        if request.method != "GET":
            if request.headers.get("content-type", "").split(";")[0] != "application/json":
                raise HTTPException(415)
            body = bytearray()
            async for chunk in request.stream():
                body.extend(chunk)
                if len(body) > 16000:
                    raise HTTPException(413)
            body = bytes(body)
            headers["Content-Type"] = "application/json"
        if code := request.headers.get("x-booking-code"):
            headers["X-Booking-Code"] = code
        url = f"{origin}/business/{site}/booking" + ("/" + action if action else "")
        if request.url.query:
            url += "?" + request.url.query
        return await run_in_threadpool(forward, url, request.method, body, headers)

    return app
