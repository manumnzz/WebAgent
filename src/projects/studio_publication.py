import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class StudioPublication:
    database: Path
    site: str
    booking_key: str | None = None
    include_legacy_bookings: bool = False
    booking_project_ids: tuple[str, ...] = ()

    @classmethod
    def from_project(cls, root: Path) -> "StudioPublication | None":
        config_path = root / "config" / "studio.json"
        if not config_path.is_file():
            return None

        config = json.loads(config_path.read_text(encoding="utf-8"))
        database = (root / config["database"]).resolve(strict=True)
        site = config["site"]
        if not database.is_file() or not isinstance(site, str) or not site.isascii() or not site.isdecimal():
            raise ValueError(f"Vínculo de Studio inválido en {config_path}")
        return cls(
            database, site, config.get("booking_key"), config.get("include_legacy_bookings", False),
            tuple(config.get("booking_project_ids", ())),
        )

    def published_html(self) -> str | None:
        with closing(sqlite3.connect(self.database.as_uri() + "?mode=ro", uri=True)) as db:
            row = db.execute(
                """SELECT releases.html FROM sites
                   JOIN releases ON releases.site = sites.id AND releases.revision = sites.live
                   WHERE sites.id = ?""",
                (self.site,),
            ).fetchone()
        return row[0] if row else None
