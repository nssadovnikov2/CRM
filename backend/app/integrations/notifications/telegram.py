from typing import TYPE_CHECKING

from app.integrations.notifications.base import ChannelNotConfiguredError
from app.modules.notifications.enums import NotificationChannel

if TYPE_CHECKING:
    from app.modules.notifications.models import Notification


class TelegramAdapter:
    """Telegram delivery adapter placeholder: no bot is connected yet."""

    channel = NotificationChannel.TELEGRAM.value

    def is_configured(self) -> bool:
        return False

    async def send(self, notification: "Notification") -> None:
        raise ChannelNotConfiguredError("channel_not_configured")
