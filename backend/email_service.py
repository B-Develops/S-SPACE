"""SMTP delivery for account verification and password reset messages."""
import os
import smtplib
import ssl
from email.message import EmailMessage


class EmailDeliveryError(RuntimeError):
    """Raised when outbound email is not configured or cannot be delivered."""


def _smtp_settings():
    host = os.getenv("SMTP_HOST", "").strip()
    sender = os.getenv("SMTP_FROM_EMAIL", "").strip()
    if not host or not sender:
        raise EmailDeliveryError("Outbound email is not configured")
    try:
        port = int(os.getenv("SMTP_PORT", "587"))
    except ValueError as exc:
        raise EmailDeliveryError("SMTP_PORT must be a valid port number") from exc
    return host, port, sender


def validate_configuration():
    """Fail startup in production when email delivery is not securely configured."""
    _smtp_settings()
    use_ssl = os.getenv("SMTP_USE_SSL", "false").lower() in ("1", "true", "yes")
    use_tls = os.getenv("SMTP_USE_TLS", "true").lower() in ("1", "true", "yes")
    if not (use_ssl or use_tls):
        raise EmailDeliveryError("Production SMTP must use TLS or SSL")
    if os.getenv("SMTP_USERNAME", "").strip() and not os.getenv("SMTP_PASSWORD"):
        raise EmailDeliveryError("SMTP_PASSWORD is required when SMTP_USERNAME is set")

def send_email(recipient, subject, text_body, html_body=None):
    """Deliver an email using SMTP credentials supplied through environment variables."""
    host, port, sender = _smtp_settings()
    message = EmailMessage()
    message["From"] = sender
    message["To"] = recipient
    message["Subject"] = subject
    message.set_content(text_body)
    if html_body:
        message.add_alternative(html_body, subtype="html")

    username = os.getenv("SMTP_USERNAME", "").strip()
    password = os.getenv("SMTP_PASSWORD", "")
    use_ssl = os.getenv("SMTP_USE_SSL", "false").lower() in ("1", "true", "yes")
    use_tls = os.getenv("SMTP_USE_TLS", "true").lower() in ("1", "true", "yes")
    timeout = float(os.getenv("SMTP_TIMEOUT_SECONDS", "15"))
    try:
        if use_ssl:
            with smtplib.SMTP_SSL(host, port, timeout=timeout, context=ssl.create_default_context()) as smtp:
                if username:
                    smtp.login(username, password)
                smtp.send_message(message)
        else:
            with smtplib.SMTP(host, port, timeout=timeout) as smtp:
                smtp.ehlo()
                if use_tls:
                    smtp.starttls(context=ssl.create_default_context())
                    smtp.ehlo()
                if username:
                    smtp.login(username, password)
                smtp.send_message(message)
    except (OSError, smtplib.SMTPException, ValueError) as exc:
        raise EmailDeliveryError("Email delivery failed") from exc
