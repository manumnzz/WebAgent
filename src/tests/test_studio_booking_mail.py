import smtplib
from unittest.mock import Mock

import pytest
from dotenv import dotenv_values

from studio.booking_mail import configure_gmail


def test_configure_gmail_checks_credentials_without_sending_mail(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("OTHER_SETTING=keep\nSTUDIO_SMTP_FROM=previous@example.test\n")
    client = Mock()
    smtp = Mock(return_value=client)
    monkeypatch.setattr("studio.booking_mail.smtplib.SMTP", smtp)

    configure_gmail(env_file, " WEBAGENT@gmail.com ", "abcd efgh ijkl mnop")

    smtp.assert_called_once_with("smtp.gmail.com", 587, timeout=12)
    client.starttls.assert_called_once()
    client.login.assert_called_once_with("webagent@gmail.com", "abcdefghijklmnop")
    client.send_message.assert_not_called()
    client.close.assert_called_once()
    assert dotenv_values(env_file) == {
        "OTHER_SETTING": "keep",
        "STUDIO_SMTP_HOST": "smtp.gmail.com",
        "STUDIO_SMTP_PORT": "587",
        "STUDIO_SMTP_SECURITY": "starttls",
        "STUDIO_SMTP_FROM": "webagent@gmail.com",
        "STUDIO_SMTP_USER": "webagent@gmail.com",
        "STUDIO_SMTP_PASSWORD": "abcdefghijklmnop",
    }
    assert env_file.stat().st_mode & 0o777 == 0o600


def test_configure_gmail_keeps_existing_settings_if_login_fails(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    original = "STUDIO_SMTP_FROM=previous@example.test\n"
    env_file.write_text(original)
    client = Mock()
    client.login.side_effect = smtplib.SMTPAuthenticationError(535, b"Rejected")
    monkeypatch.setattr("studio.booking_mail.smtplib.SMTP", Mock(return_value=client))
    fallback = Mock()
    monkeypatch.setattr("studio.booking_mail.smtplib.SMTP_SSL", fallback)

    with pytest.raises(smtplib.SMTPAuthenticationError):
        configure_gmail(env_file, "webagent@gmail.com", "abcdefghijklmnop")

    assert env_file.read_text() == original
    client.close.assert_called_once()
    fallback.assert_not_called()


def test_configure_gmail_uses_implicit_tls_if_starttls_connection_fails(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    monkeypatch.setattr("studio.booking_mail.smtplib.SMTP", Mock(side_effect=TimeoutError()))
    client = Mock()
    fallback = Mock(return_value=client)
    monkeypatch.setattr("studio.booking_mail.smtplib.SMTP_SSL", fallback)

    configure_gmail(env_file, "webagent@gmail.com", "abcd efgh ijkl mnop")

    assert fallback.call_args.args == ("smtp.gmail.com", 465)
    assert fallback.call_args.kwargs["context"].check_hostname
    client.login.assert_called_once_with("webagent@gmail.com", "abcdefghijklmnop")
    client.starttls.assert_not_called()
    client.send_message.assert_not_called()
    assert dotenv_values(env_file)["STUDIO_SMTP_PORT"] == "465"
    assert dotenv_values(env_file)["STUDIO_SMTP_SECURITY"] == "tls"


def test_configure_gmail_reports_both_ports_without_saving_credentials(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    monkeypatch.setattr("studio.booking_mail.smtplib.SMTP", Mock(side_effect=TimeoutError()))
    monkeypatch.setattr("studio.booking_mail.smtplib.SMTP_SSL", Mock(side_effect=smtplib.SMTPServerDisconnected()))

    with pytest.raises(ValueError, match=r"puerto 587:.*puerto 465: Gmail cerró la conexión"):
        configure_gmail(env_file, "webagent@gmail.com", "abcd efgh ijkl mnop")

    assert not env_file.exists()
