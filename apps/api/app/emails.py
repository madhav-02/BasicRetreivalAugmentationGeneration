"""The emails that people get, and sending them.

They go out over SMTP, which every email service speaks. Another service needs only other
settings, not other code.
"""

import asyncio
import logging
import smtplib
import ssl
from email.message import EmailMessage

from app.settings import get_settings

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 15


class EmailError(Exception):
    """It wasn't sent, and trying again won't help."""


class TemporaryEmailError(EmailError):
    """It wasn't sent, but may be later."""


def confirmation(username: str, code: str) -> tuple[str, str]:
    """The subject and text. The code comes after a #, which browsers never send to servers,
    so it doesn't end up in their logs."""
    return (
        "Confirm your email",
        f"Hello {username},\n\n"
        "Open this link to confirm that this address is yours. It works for 24 hours.\n\n"
        f"{get_settings().app_url}/confirm-email#{code}\n\n"
        "We only use it to help you if you forget your password.\n"
        "If you didn't create this account, you can ignore this email.\n",
    )


def password_reset(username: str, code: str) -> tuple[str, str]:
    return (
        "Choose a new password",
        f"Hello {username},\n\n"
        "Open this link to choose a new password. It works once, for 30 minutes.\n\n"
        f"{get_settings().app_url}/reset-password#{code}\n\n"
        "If you didn't ask for this, you can ignore this email. Your password stays the same.\n",
    )


async def send(to: str, subject: str, body: str) -> None:
    message = EmailMessage()
    message["From"] = get_settings().email_from
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)
    await asyncio.to_thread(_deliver, message)


def _deliver(message: EmailMessage) -> None:
    settings = get_settings()
    if settings.resend_api_key is None:
        raise EmailError("RESEND_API_KEY isn't set")
    try:
        with smtplib.SMTP_SSL(
            settings.smtp_host,
            settings.smtp_port,
            timeout=TIMEOUT_SECONDS,
            context=ssl.create_default_context(),
        ) as server:
            server.login(settings.smtp_username, settings.resend_api_key.get_secret_value())
            server.send_message(message)
    # Only codes and kinds are kept: a server's own words can repeat the address.
    except smtplib.SMTPRecipientsRefused as error:
        codes = [code for code, _ in error.recipients.values()]
        raise _refused(codes[0] if codes else 550) from None
    except smtplib.SMTPResponseException as error:
        raise _refused(error.smtp_code) from None
    except (smtplib.SMTPException, OSError) as error:
        raise TemporaryEmailError(type(error).__name__) from None


def _refused(code: int) -> EmailError:
    # In SMTP, 4xx means "not now" and 5xx means "no".
    kind = TemporaryEmailError if code < 500 else EmailError
    return kind(f"The email service refused it (SMTP {code})")
