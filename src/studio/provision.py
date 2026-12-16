import json
import os
import secrets

from capabilities.booking.config_loader import load_booking_configuration
from studio.reservations import key_hash


def configure_reservations(db, studio_root, project, site):
    source = project / "config/booking.json"
    if not source.is_file():
        return
    config = load_booking_configuration(source)
    if config.backend != "studio":
        return
    marker = project / "config/studio.json"
    settings = json.loads(marker.read_text(encoding="utf-8")) if marker.is_file() else {}
    database = os.path.relpath(studio_root / "studio.sqlite", project)
    if settings and (settings.get("database") != database or settings.get("site") != site):
        raise ValueError("El proyecto ya está vinculado a otro sitio de Studio.")
    key = settings.get("booking_key") or secrets.token_urlsafe(32)
    db.execute(
        """INSERT INTO booking_sites(site,configuration) VALUES(?,?) ON CONFLICT(site) DO UPDATE SET
           configuration=excluded.configuration""",
        (site, config.model_dump_json()),
    )
    db.execute("INSERT OR IGNORE INTO booking_gateways VALUES(?,?)", (site, key_hash(key)))
    temporary = marker.with_name(f".{marker.name}.{secrets.token_hex(8)}")
    try:
        with temporary.open("x", encoding="utf-8") as output:
            temporary.chmod(0o600)
            json.dump({"site": site, "database": database, "booking_key": key}, output, indent=2)
            output.write("\n")
        temporary.replace(marker)
    finally:
        temporary.unlink(missing_ok=True)
    return True
