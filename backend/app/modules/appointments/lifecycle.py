"""Pure appointment lifecycle rules and allowed actions."""

from datetime import datetime

from app.modules.appointments.enums import AppointmentAction, AppointmentStatus

ACTIVE_STATUSES = frozenset({AppointmentStatus.BOOKED.value, AppointmentStatus.CONFIRMED.value})
TERMINAL_STATUSES = frozenset(
    {
        AppointmentStatus.COMPLETED.value,
        AppointmentStatus.CANCELLED.value,
        AppointmentStatus.NO_SHOW.value,
    }
)


def can_transition(from_status: str, to_status: str, *, now: datetime, starts_at: datetime) -> bool:
    """Return whether a status transition is allowed at the given moment."""
    if to_status == AppointmentStatus.CONFIRMED.value:
        return from_status == AppointmentStatus.BOOKED.value
    if to_status == AppointmentStatus.CANCELLED.value:
        return from_status in ACTIVE_STATUSES
    if to_status in (AppointmentStatus.COMPLETED.value, AppointmentStatus.NO_SHOW.value):
        return from_status in ACTIVE_STATUSES and now >= starts_at
    return False


def allowed_actions(status: str, *, now: datetime, starts_at: datetime) -> list[str]:
    """Actions available for an appointment in the given status.

    Time-based actions (complete/no-show) appear only once the visit has
    started. Terminal statuses allow editing comments only.
    """
    if status in ACTIVE_STATUSES:
        actions: list[AppointmentAction] = []
        if status == AppointmentStatus.BOOKED.value:
            actions.append(AppointmentAction.CONFIRM)
        if now >= starts_at:
            actions.extend([AppointmentAction.COMPLETE, AppointmentAction.NO_SHOW])
        actions.extend([AppointmentAction.CANCEL, AppointmentAction.EDIT])
        return [action.value for action in actions]
    if status in TERMINAL_STATUSES:
        return [AppointmentAction.EDIT_COMMENTS.value]
    return []
