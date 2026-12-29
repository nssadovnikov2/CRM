from typing import TYPE_CHECKING

from app.modules.notifications.enums import NotificationChannel

if TYPE_CHECKING:
    from app.modules.notifications.models import Notification


class InAppAdapter:
    """In-app notifications are delivered by the notification row itself."""

    channel = NotificationChannel.IN_APP.value

    def is_configured(self) -> bool:
        return True

    async def send(self, notification: "Notification") -> None:
        return None
