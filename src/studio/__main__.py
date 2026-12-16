import argparse
import getpass
import json
import os
import re
import shutil
import smtplib
import warnings
from pathlib import Path

import uvicorn
from dotenv import load_dotenv

from editing.binder import ContentBinder
from editing.storage import load_editing_plan
from studio.app import create_app
from studio.booking_mail import configure_gmail, link_mail_account, set_booking_url, valid_address
from studio.provision import configure_reservations
from studio.store import SCHEMA, connection, create_user, fields, rename_user, reset_password

ROOT = Path(__file__).resolve().parents[2] / "output/studio"


def ask_password(parser):
    password = getpass.getpass("Nueva contraseña (14 a 512 caracteres): ")
    if not 14 <= len(password) <= 512 or password != getpass.getpass("Repite la contraseña: "):
        parser.error("Comprueba la longitud y que las contraseñas coincidan.")
    return password


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("--import-project", type=Path)
    parser.add_argument("--connect-booking", type=Path)
    parser.add_argument("--booking-url")
    parser.add_argument("--list-accounts", action="store_true")
    parser.add_argument("--rename-account")
    parser.add_argument("--reset-password", action="store_true")
    parser.add_argument("--configure-gmail", action="store_true")
    parser.add_argument("--mail-account")
    parser.add_argument("--site", default="439213812831")
    parser.add_argument("--name", default="APEX Motorsport")
    parser.add_argument("--email")
    parser.add_argument("--grant", action="store_true")
    parser.add_argument("--revoke", action="store_true")
    args = parser.parse_args()
    if args.configure_gmail:
        address = args.email or input("Gmail de WebAgent: ")
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                password = getpass.getpass("Contraseña de aplicación de Google: ")
            configure_gmail(ROOT.parents[1] / ".env", address, password)
        except getpass.GetPassWarning:
            parser.error("Ejecuta el comando desde una terminal interactiva.")
        except smtplib.SMTPAuthenticationError as error:
            parser.error(f"Gmail respondió SMTP {error.smtp_code} al autenticar. "
                         "Revisa la cuenta y su contraseña de aplicación.")
        except ValueError as error:
            parser.error(str(error))
        print("Gmail autorizado como remitente de WebAgent. Reinicia Studio para activar los envíos.")
        return
    ROOT.mkdir(parents=True, exist_ok=True)
    if not re.fullmatch(r"[0-9]{6,20}", args.site):
        parser.error("ID de sitio inválido")
    with connection(ROOT) as db:
        db.executescript(SCHEMA)
        if args.list_accounts:
            for row in db.execute(
                """SELECT users.email, sites.id, sites.name, booking_mail_accounts.email AS sender
                   FROM users LEFT JOIN members USING(email) LEFT JOIN sites ON sites.id=members.site
                   LEFT JOIN booking_mail_accounts ON booking_mail_accounts.site=sites.id
                   ORDER BY users.email,sites.id"""
            ):
                label = f"{row['id']} · {row['name']}" if row["id"] else "Sin sitio asignado"
                sender = " · Cuenta de correo vinculada" if row["email"] == row["sender"] else ""
                print(f"{row['email']} · {label}{sender}")
            return
        if args.reset_password:
            if not args.email:
                parser.error("Indica la cuenta con --email.")
            email = args.email.strip().lower()
            if not db.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
                parser.error("La cuenta no existe.")
            password = ask_password(parser)
            try:
                reset_password(db, email, password)
            except ValueError as error:
                parser.error(str(error))
            print(f"Contraseña actualizada para {email}. Vuelve a iniciar sesión.")
            return
        if args.rename_account:
            if not args.email or not valid_address(args.email.strip()):
                parser.error("Indica el nuevo correo con --email.")
            new_email = args.email.strip().lower()
            db.execute("BEGIN IMMEDIATE")
            try:
                rename_user(db, args.rename_account.strip().lower(), new_email)
                if args.mail_account:
                    link_mail_account(db, args.site, args.mail_account.strip().lower())
            except ValueError as error:
                parser.error(str(error))
            print(f"Correo de acceso actualizado a {new_email}.")
            return
        if args.booking_url and not (args.connect_booking or args.import_project or args.grant or args.revoke):
            if not db.execute("SELECT 1 FROM booking_sites WHERE site=?", (args.site,)).fetchone():
                parser.error("El sitio debe tener reservas de Studio configuradas.")
            set_booking_url(db, args.site, args.booking_url)
            if args.mail_account:
                link_mail_account(db, args.site, args.mail_account.strip().lower())
            return
        if args.connect_booking:
            if not db.execute("SELECT 1 FROM sites WHERE id=?", (args.site,)).fetchone():
                parser.error("Importa el sitio a Studio antes de conectar sus reservas.")
            if not configure_reservations(db, ROOT, args.connect_booking.resolve(), args.site):
                parser.error("El proyecto debe usar la capability de reservas de Studio.")
            if args.booking_url:
                set_booking_url(db, args.site, args.booking_url)
            if args.mail_account:
                link_mail_account(db, args.site, args.mail_account.strip().lower())
            elif not db.execute("SELECT 1 FROM booking_mail_accounts WHERE site=?", (args.site,)).fetchone():
                candidates = [row[0] for row in db.execute("SELECT email FROM members WHERE site=?", (args.site,))
                              if valid_address(row[0])]
                if len(candidates) == 1:
                    link_mail_account(db, args.site, candidates[0])
            print("Reservas conectadas a Studio.")
            return
        if args.mail_account and not args.import_project:
            link_mail_account(db, args.site, args.mail_account.strip().lower())
            return
        demo = ROOT.parent / "projects/apex-demo"
        setup = (not any((args.import_project, args.grant, args.revoke))
                 and demo.is_dir() and not db.execute("SELECT 1 FROM sites").fetchone())
        if setup:
            print("Primer acceso a APEX · cuenta de Studio")
            args.email = input("Correo de acceso: ").strip().lower()
            args.import_project = demo
        if args.import_project or args.grant or args.revoke:
            if not args.email:
                parser.error("Indica --email")
            email = args.email.strip().lower()
            if args.revoke:
                db.execute("DELETE FROM members WHERE site=? AND email=?", (args.site, email))
                return
            if not db.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
                create_user(db, email, ask_password(parser))
            if args.import_project:
                source = args.import_project
                plan = load_editing_plan(source / "config/editing_plan.json")
                website = source / "website"
                html = (website / "index.html").read_text()
                ContentBinder().validate_initial_plan(html, plan)
                db.execute("INSERT INTO sites(id,name,base,contract,draft) VALUES(?,?,?,?,?)",
                           (args.site, args.name, html, plan.model_dump_json(), json.dumps(fields(plan))))
                destination = ROOT / args.site
                for file in website.rglob("*"):
                    if file.suffix.lower() not in {".css",".png",".jpg",".jpeg",".webp",".woff2",".avif"}:
                        continue
                    if not file.resolve().is_relative_to(website.resolve()):
                        raise ValueError("Recurso externo")
                    copy = destination / file.relative_to(website)
                    copy.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(file, copy)
            db.execute("INSERT OR IGNORE INTO members VALUES(?,?)", (args.site, email))
            if args.import_project:
                configured = configure_reservations(db, ROOT, args.import_project.resolve(), args.site)
                if configured and (args.mail_account or valid_address(email)):
                    link_mail_account(db, args.site, args.mail_account.strip().lower() if args.mail_account else email)
                if args.booking_url:
                    if not configured:
                        parser.error("El proyecto debe usar la capability de reservas de Studio.")
                    set_booking_url(db, args.site, args.booking_url)
            if not setup:
                return
    load_dotenv(ROOT.parents[1] / ".env")
    uvicorn.run(create_app(ROOT), host="127.0.0.1", port=8010, proxy_headers=False, access_log=False)


if __name__ == "__main__":
    main()
