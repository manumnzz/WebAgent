import asyncio
import json
import logging
import os
import smtplib
import sqlite3
import ssl
import time
from contextlib import contextmanager
from dataclasses import dataclass
from email.headerregistry import Address
from email.errors import HeaderParseError
from email.message import EmailMessage
from email.utils import formatdate
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

from dotenv import set_key

from studio.store import connection


LOG = logging.getLogger(__name__)


def valid_address(value):
    if not value or any(char.isspace() or not char.isprintable() for char in value):
        return False
    try:
        address = Address(addr_spec=value)
    except (ValueError, HeaderParseError):
        return False
    return bool(address.username and address.domain)


def set_booking_url(db, site, value):
    url = urlsplit(value)
    if (url.scheme not in {"http", "https"} or not url.hostname or url.username is not None
            or url.path not in {"", "/"} or url.query or url.fragment
            or any(char.isspace() or not char.isprintable() for char in value)):
        raise ValueError("Indica el origen de la web de reservas, por ejemplo https://negocio.example.")
    db.execute(
        """INSERT INTO booking_public_urls VALUES(?,?) ON CONFLICT(site) DO UPDATE SET origin=excluded.origin""",
        (site, value.rstrip("/")),
    )


def link_mail_account(db, site, email):
    if not valid_address(email) or not db.execute(
        "SELECT 1 FROM members JOIN booking_sites USING(site) WHERE site=? AND email=?",
        (site, email),
    ).fetchone():
        raise ValueError("La cuenta de correo debe tener acceso al sitio de reservas.")
    db.execute(
        """INSERT INTO booking_mail_accounts VALUES(?,?)
           ON CONFLICT(site) DO UPDATE SET email=excluded.email""", (site, email),
    )


def enqueue(db, site, config, reservation, *, code=None, reason=None):
    recipient = reservation["email"]
    if not valid_address(recipient):
        return
    site_name = db.execute("SELECT name FROM sites WHERE id=?", (site,)).fetchone()[0]
    business = config.business.name if config.business and config.business.name else site_name
    business = " ".join(business.split())
    kind = "cancelled" if reason is not None else "created"
    if reason is not None:
        title = "Reserva cancelada" if reservation["mode"] == "confirmed" else "Solicitud cancelada"
    else:
        title = "Reserva confirmada" if reservation["mode"] == "confirmed" else "Solicitud recibida"
    body = [
        f'Hola, {reservation["first_name"]}:', "",
        f'{title} en {business}.', "",
        f'Servicio: {reservation["service_name"]}',
    ]
    if reservation["start_time"]:
        body.append(f'Fecha y hora: {reservation["starts_on"]:%d/%m/%Y} a las '
                    f'{reservation["start_time"]} ({config.timezone})')
    if reason is not None:
        body.extend(("", "Motivo de la cancelación:", reason))
    elif reservation["mode"] == "pending":
        body.extend(("", "El negocio debe confirmar la hora de llegada propuesta."))
    body.extend(("", f'Referencia: {reservation["id"]}'))
    path = f'/reservar/gestionar#{reservation["id"]}.{code}' if code is not None else None
    db.execute(
        """INSERT INTO booking_emails(site,reservation,kind,recipient,subject,body,management_path)
           VALUES(?,?,?,?,?,?,?)""",
        (site, reservation["id"], kind, recipient, f"{title} · {business}", "\n".join(body), path),
    )


@dataclass(frozen=True)
class SMTPSettings:
    host: str
    port: int
    sender: str
    security: str
    username: str | None
    password: str | None

    @classmethod
    def from_env(cls):
        host = os.getenv("STUDIO_SMTP_HOST")
        if not host:
            return None
        return cls.from_config(os.getenv("STUDIO_SMTP_FROM", ""), {
            "host": host, "security": os.getenv("STUDIO_SMTP_SECURITY", "starttls"),
            "username": os.getenv("STUDIO_SMTP_USER"), "password": os.getenv("STUDIO_SMTP_PASSWORD"),
            "port": os.getenv("STUDIO_SMTP_PORT"),
        })

    @classmethod
    def from_config(cls, sender, config):
        security = config.get("security", "starttls")
        username = config.get("username")
        password = config.get("password")
        if not valid_address(sender) or security not in {"starttls", "tls", "none"}:
            raise ValueError("Revisa STUDIO_SMTP_FROM y STUDIO_SMTP_SECURITY.")
        if bool(username) != bool(password) or (security == "none" and username):
            raise ValueError("Configura ambas credenciales SMTP y usa TLS con autenticación.")
        default_port = 465 if security == "tls" else 587
        port = int(config.get("port") or default_port)
        return cls(config["host"], port, sender, security, username, password)

    @contextmanager
    def authenticated_connection(self):
        context = ssl.create_default_context()
        if self.security == "tls":
            client = smtplib.SMTP_SSL(self.host, self.port, timeout=12, context=context)
        else:
            client = smtplib.SMTP(self.host, self.port, timeout=12)
        try:
            if self.security == "starttls":
                client.starttls(context=context)
            if self.username:
                client.login(self.username, self.password)
            yield client
        finally:
            # A failure during QUIT must not retry a message already accepted by SMTP.
            client.close()

    def send(self, message):
        with self.authenticated_connection() as client:
            client.send_message(message)


def configure_gmail(env_path, address, app_password):
    address = address.strip().lower()
    app_password = "".join(app_password.split())
    if not valid_address(address):
        raise ValueError("Indica el correo completo de la cuenta de Google.")
    if len(app_password) != 16:
        raise ValueError("Introduce la contraseña de aplicación de 16 caracteres que generó Google.")
    failures = []
    for port, security in ((587, "starttls"), (465, "tls")):
        settings = SMTPSettings("smtp.gmail.com", port, address, security, address, app_password)
        try:
            with settings.authenticated_connection():
                pass
        except smtplib.SMTPAuthenticationError:
            raise
        except (OSError, smtplib.SMTPException) as error:
            failures.append(f"puerto {port}: {smtp_problem(error)}")
        else:
            break
    else:
        raise ValueError("No se pudo completar la conexión con Gmail (" + ", ".join(failures) + ").")

    values = {
        "STUDIO_SMTP_HOST": settings.host,
        "STUDIO_SMTP_PORT": str(settings.port),
        "STUDIO_SMTP_SECURITY": settings.security,
        "STUDIO_SMTP_FROM": settings.sender,
        "STUDIO_SMTP_USER": address,
        "STUDIO_SMTP_PASSWORD": app_password,
    }
    try:
        original = env_path.read_text(encoding="utf-8") if env_path.exists() else ""
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=env_path.parent, delete=False) as output:
            temporary = Path(output.name)
            output.write(original)
        try:
            for key, value in values.items():
                set_key(temporary, key, value)
            temporary.chmod(0o600)
            temporary.replace(env_path)
        finally:
            temporary.unlink(missing_ok=True)
    except OSError as error:
        raise ValueError(
            f"Gmail aceptó la credencial, pero no se pudo guardar .env ({type(error).__name__})."
        ) from error


def smtp_problem(error):
    if isinstance(error, ssl.SSLCertVerificationError):
        return "falló la validación del certificado TLS"
    if isinstance(error, TimeoutError):
        return "se agotó el tiempo de conexión"
    if isinstance(error, smtplib.SMTPResponseException):
        return f"Gmail respondió SMTP {error.smtp_code}"
    if isinstance(error, smtplib.SMTPServerDisconnected):
        return "Gmail cerró la conexión"
    if isinstance(error, smtplib.SMTPNotSupportedError):
        return "el servidor no ofreció TLS o autenticación"
    return type(error).__name__


def smtp_accounts_from_env():
    filename = os.getenv("STUDIO_SMTP_ACCOUNTS_FILE")
    if not filename:
        return {}
    accounts = json.loads(Path(filename).read_text(encoding="utf-8"))
    return {email.lower(): SMTPSettings.from_config(email, config) for email, config in accounts.items()}


def deliver_next(root, settings, *, accounts=None):
    accounts = accounts or {}
    if not settings and not accounts:
        return False
    now = int(time.time())
    available_senders = ",".join("?" for _ in accounts) or "NULL"
    with connection(root) as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            f"""SELECT booking_emails.*, booking_public_urls.origin,
                      booking_mail_accounts.email AS mail_account,
                      json_extract(booking_sites.configuration, '$.business.email') AS contact_email,
                      COALESCE(NULLIF(json_extract(booking_sites.configuration, '$.business.name'), ''),
                               sites.name) AS business_name
               FROM booking_emails
               JOIN booking_sites USING (site)
               JOIN sites ON sites.id=booking_emails.site
               LEFT JOIN booking_public_urls USING (site)
               LEFT JOIN booking_mail_accounts USING (site)
               WHERE sent_at IS NULL AND due_at<=? AND (management_path IS NULL OR origin IS NOT NULL)
                 AND (? OR booking_mail_accounts.email IN ({available_senders}))
               ORDER BY due_at,booking_emails.id LIMIT 1""", (now, settings is not None, *accounts),
        ).fetchone()
        if row is None:
            return False
        db.execute("UPDATE booking_emails SET attempts=attempts+1,due_at=? WHERE id=?", (now + 300, row["id"]))
    own_transport = accounts.get(row["mail_account"])
    transport = own_transport or settings
    business = " ".join(row["business_name"].split())
    display_name = business if own_transport else f"{business} vía WebAgent"
    message = EmailMessage()
    message["From"] = Address(display_name=display_name, addr_spec=transport.sender)
    reply_to = row["contact_email"] if valid_address(row["contact_email"]) else row["mail_account"]
    if valid_address(reply_to):
        message["Reply-To"] = Address(addr_spec=reply_to)
    message["To"] = row["recipient"]
    message["Subject"] = row["subject"]
    message["Date"] = formatdate()
    domain = Address(addr_spec=transport.sender).domain
    message["Message-ID"] = f'<{row["reservation"]}.{row["kind"]}@{domain}>'
    body = row["body"]
    if row["management_path"]:
        body += "\n\nModifica o cancela tu reserva con este enlace privado:\n" + row["origin"] + row["management_path"]
    message.set_content(body)
    try:
        transport.send(message)
    except (OSError, smtplib.SMTPException) as error:
        LOG.warning("No se pudo entregar un correo de reserva (%s). Se reintentará.", type(error).__name__)
        with connection(root) as db:
            delay = min(3600, 30 * 2 ** min(row["attempts"], 7))
            db.execute("UPDATE booking_emails SET due_at=? WHERE id=?", (int(time.time()) + delay, row["id"]))
    else:
        with connection(root) as db:
            db.execute(
                "UPDATE booking_emails SET sent_at=?,recipient=NULL,body=NULL,management_path=NULL WHERE id=?",
                (int(time.time()), row["id"]),
            )
    return True


async def deliver_queued(root, settings, stop, *, accounts):
    while not stop.is_set():
        try:
            if await asyncio.to_thread(deliver_next, root, settings, accounts=accounts):
                continue
        except sqlite3.OperationalError as error:
            LOG.warning("Cola de correo temporalmente inaccesible (%s).", type(error).__name__)
        try:
            await asyncio.wait_for(stop.wait(), timeout=2)
        except TimeoutError:
            pass
