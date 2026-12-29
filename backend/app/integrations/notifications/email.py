import asyncio
import smtplib
from dataclasses import dataclass
from email.message import EmailMessage

from app.core.config import Settings, settings
from app.integrations.notifications.base import (
    ChannelNotConfiguredError,
    DeliveryError,
)
from app.modules.notifications.enums import NotificationChannel
from app.modules.notifications.models import Notification


@dataclass(frozen=True)
class SmtpConfig:
    host: str
    port: int
    user: str
    password: str
    from_addr: str
    starttls: bool


def _send_via_smtp(config: SmtpConfig, *, recipient: str, subject: str, body: str) -> None:
    message = EmailMessage()
    message["From"] = config.from_addr
    message["To"] = recipient
    message["Subject"] = subject
    message.set_content(body)
    with smtplib.SMTP(config.host, config.port, timeout=15) as client:
        if config.starttls:
            client.starttls()
        if config.user:
            client.login(config.user, config.password)
        client.send_message(message)


class EmailAdapter:
    channel = NotificationChannel.EMAIL.value

    def __init__(self, config: Settings = settings) -> None:
        self._config = config

    def is_configured(self) -> bool:
        return bool(self._config.smtp_host.strip() and self._config.smtp_from.strip())

    async def send(self, notification: Notification) -> None:
        if not self.is_configured():
            raise ChannelNotConfiguredError("channel_not_configured")
        recipient = (notification.recipient_address or "").strip()
        if not recipient:
            raise DeliveryError("email_recipient_missing")
        config = SmtpConfig(
            host=self._config.smtp_host.strip(),
            port=self._config.smtp_port,
            user=self._config.smtp_user,
            password=self._config.smtp_password,
            from_addr=self._config.smtp_from.strip(),
            starttls=self._config.smtp_starttls,
        )
        try:
            await asyncio.to_thread(
                _send_via_smtp,
                config,
                recipient=recipient,
                subject=notification.subject,
                body=notification.body,
            )
        except Exception as exc:
            raise DeliveryError(f"smtp_delivery_failed: {exc}") from exc
