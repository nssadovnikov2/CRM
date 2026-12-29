from app.core.config import Settings, settings
from app.integrations.notifications.base import NotificationAdapter
from app.integrations.notifications.email import EmailAdapter
from app.integrations.notifications.in_app import InAppAdapter
from app.integrations.notifications.push import PushAdapter
from app.integrations.notifications.sms import SmsAdapter
from app.integrations.notifications.telegram import TelegramAdapter


def build_adapters(config: Settings | None = None) -> dict[str, NotificationAdapter]:
    cfg = config or settings
    adapters: list[NotificationAdapter] = [
        InAppAdapter(),
        EmailAdapter(cfg),
        SmsAdapter(),
        TelegramAdapter(),
        PushAdapter(),
    ]
    return {adapter.channel: adapter for adapter in adapters}


def channel_configuration(config: Settings | None = None) -> dict[str, bool]:
    return {channel: adapter.is_configured() for channel, adapter in build_adapters(config).items()}
