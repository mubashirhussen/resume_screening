import smtplib
from email.message import EmailMessage

from ..config import settings
from ..utils.logger import setup_logger

logger = setup_logger("nexus_hire.email")


class EmailNotConfiguredError(RuntimeError):
    """Raised when SMTP delivery credentials are not configured."""


class EmailService:
    """SMTP email delivery for verification and password-reset flows."""

    @staticmethod
    def is_configured() -> bool:
        return bool(settings.SMTP_HOST.strip() and settings.SMTP_FROM.strip())

    def send_email(self, to_email: str, subject: str, body_text: str) -> None:
        if not self.is_configured():
            raise EmailNotConfiguredError(
                "Email delivery provider (SMTP_HOST / SMTP_FROM) is not configured."
            )

        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = settings.SMTP_FROM.strip()
        msg["To"] = to_email
        msg.set_content(body_text)

        with smtplib.SMTP(settings.SMTP_HOST.strip(), settings.SMTP_PORT, timeout=15) as server:
            if settings.SMTP_USE_TLS:
                server.starttls()
            if settings.SMTP_USER.strip() and settings.SMTP_PASSWORD:
                server.login(settings.SMTP_USER.strip(), settings.SMTP_PASSWORD)
            server.send_message(msg)
        logger.info("Sent transactional email subject='%s'", subject)

    def send_verification_email(self, to_email: str, full_name: str, verify_url: str, expires_minutes: int) -> None:
        subject = "Verify your Nexus Hire email address"
        body = (
            f"Hello {full_name},\n\n"
            f"Please verify your Nexus Hire account by opening the link below within {expires_minutes} minutes:\n\n"
            f"{verify_url}\n\n"
            "If you did not request this account, you can safely ignore this email."
        )
        self.send_email(to_email, subject, body)

    def send_password_reset_email(self, to_email: str, full_name: str, reset_url: str, expires_minutes: int) -> None:
        subject = "Reset your Nexus Hire password"
        body = (
            f"Hello {full_name},\n\n"
            f"A password reset was requested for your Nexus Hire account. Use this single-use link within {expires_minutes} minutes:\n\n"
            f"{reset_url}\n\n"
            "If you did not request a password reset, no changes have been made."
        )
        self.send_email(to_email, subject, body)
