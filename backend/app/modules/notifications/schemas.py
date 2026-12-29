import uuid
from datetime import datetime
from typing import Any

from pydantic import Field, field_validator, model_validator

from app.core.schemas import APIModel, Page, ReadModel
from app.modules.notifications.enums import (
    NotificationChannel,
    NotificationEventType,
    NotificationStatus,
    RecipientType,
)


class NotificationRead(ReadModel):
    id: uuid.UUID
    template_id: uuid.UUID | None
    appointment_id: uuid.UUID | None
    channel: NotificationChannel
    event_type: NotificationEventType
    recipient_type: RecipientType
    recipient_user_id: uuid.UUID | None
    recipient_customer_id: uuid.UUID | None
    recipient_address: str | None
    subject: str
    status: NotificationStatus
    scheduled_for: datetime
    attempts: int
    next_attempt_at: datetime | None
    sent_at: datetime | None
    read_at: datetime | None
    created_at: datetime


class NotificationDetailRead(NotificationRead):
    body: str
    payload: dict[str, Any]
    last_error: str | None
    locked_at: datetime | None
    locked_by: str | None
    recipient_name: str | None = None


class MyNotificationsPage(Page[NotificationRead]):
    unread_count: int


class ReadAllResult(ReadModel):
    updated: int
    unread_count: int


class NotificationTemplateRead(ReadModel):
    id: uuid.UUID
    code: NotificationEventType
    channel: NotificationChannel
    subject: str
    body: str
    is_active: bool
    channel_configured: bool
    available_placeholders: list[str]
    created_at: datetime
    updated_at: datetime


class NotificationTemplateUpdate(APIModel):
    subject: str | None = Field(default=None, max_length=255)
    body: str | None = Field(default=None, max_length=10000)
    is_active: bool | None = None

    @field_validator("subject")
    @classmethod
    def validate_subject(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("Тема не может быть пустой")
        return value

    @field_validator("body")
    @classmethod
    def validate_body(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("Текст уведомления не может быть пустым")
        return value

    @model_validator(mode="after")
    def reject_explicit_nulls(self) -> "NotificationTemplateUpdate":
        for field in ("subject", "body", "is_active"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"Поле {field} не может быть пустым")
        return self


class ChannelStatusRead(ReadModel):
    channel: NotificationChannel
    configured: bool


class NotificationTemplatesResponse(ReadModel):
    items: list[NotificationTemplateRead]
    available_placeholders: list[str]
    channels: list[ChannelStatusRead]
