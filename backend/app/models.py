"""Import all ORM models so Alembic metadata and relationship resolution see them."""

from app.core.db import Base
from app.modules.appointments.models import Appointment, AppointmentEvent
from app.modules.audit.models import AuditLog
from app.modules.catalog.models import Service, ServiceCategory
from app.modules.customers.models import Customer, CustomerInteraction, CustomerTag, Tag
from app.modules.employees.models import Employee, EmployeeService
from app.modules.iam.models import RefreshToken, TenantMembership, User
from app.modules.notifications.models import Notification, NotificationTemplate
from app.modules.payments.models import Payment
from app.modules.scheduling.models import (
    ScheduleOverride,
    ScheduleOverrideInterval,
    TimeOff,
    WeeklyScheduleRule,
)
from app.modules.tenants.models import Tenant

__all__ = [
    "Appointment",
    "AppointmentEvent",
    "AuditLog",
    "Base",
    "Customer",
    "CustomerInteraction",
    "CustomerTag",
    "Employee",
    "EmployeeService",
    "Notification",
    "NotificationTemplate",
    "Payment",
    "RefreshToken",
    "ScheduleOverride",
    "ScheduleOverrideInterval",
    "Service",
    "ServiceCategory",
    "Tag",
    "Tenant",
    "TenantMembership",
    "TimeOff",
    "User",
    "WeeklyScheduleRule",
]
