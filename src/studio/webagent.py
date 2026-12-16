import json
import re
from http.client import HTTPConnection, HTTPException as ConnectionError
from urllib.parse import urlencode

from fastapi import HTTPException


def website_connection(root, site):
    path = root / "webagent.json"
    if not path.is_file():
        return None
    settings = json.loads(path.read_text(encoding="utf-8")).get(site)
    if settings:
        url = settings.get("url", "")
        match = re.fullmatch(r"http://127\.0\.0\.1:([1-9][0-9]{0,4})/", url)
        if not match or int(match[1]) > 65535:
            raise HTTPException(500, "Revisa la dirección de WebAgent en Studio.")
    return settings


def booking_events(settings, site, start, end):
    port = int(settings["url"].split(":")[-1][:-1])
    query = urlencode({"site": site, "start": start, "end": end})
    connection = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        connection.request("GET", "/internal/studio/bookings?" + query,
                           headers={"Authorization": "Bearer " + settings["booking_key"]})
        response = connection.getresponse()
        if response.status != 200:
            raise HTTPException(503, "No se pudieron cargar las reservas de WebAgent.")
        return json.loads(response.read())
    except (OSError, ValueError, ConnectionError):
        raise HTTPException(503, "No se pudieron cargar las reservas de WebAgent.")
    finally:
        connection.close()
