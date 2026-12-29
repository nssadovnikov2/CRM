from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from app.modules.notifications.models import Notification


class ChannelNotConfiguredError(Exception):
    """Raised when a channel adapter has no delivery configuration."""


class DeliveryError(Exception):
    """Raised when a configured channel fails to deliver a notification."""


class NotificationAdapter(Protocol):
    channel: str

    def is_configured(self) -> bool: ...

    async def send(self, notification: "Notification") -> None: ...
