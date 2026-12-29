"""Safe template rendering and formatting helpers for notifications.

Rendering is a single literal substitution pass over ``{{placeholder}}``
tokens. There is no expression evaluation and inserted values are never
re-scanned, so templates cannot execute code.
"""

import re
from collections.abc import Mapping
from datetime import datetime
from zoneinfo import ZoneInfo

_PLACEHOLDER_RE = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\}\}")

AVAILABLE_PLACEHOLDERS: tuple[str, ...] = (
    "customer_name",
    "service_name",
    "starts_at_local",
    "organization_name",
    "employee_name",
)


def render_template(template: str, values: Mapping[str, str]) -> str:
    """Replace known ``{{placeholder}}`` tokens, leaving unknown ones intact."""

    def _replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key in values:
            return values[key]
        return match.group(0)

    return _PLACEHOLDER_RE.sub(_replace, template)


def full_name(last_name: str, first_name: str, middle_name: str | None) -> str:
    parts = [part for part in (last_name, first_name, middle_name) if part]
    return " ".join(parts)


def format_local_datetime(value: datetime, timezone_name: str) -> str:
    return value.astimezone(ZoneInfo(timezone_name)).strftime("%d.%m.%Y %H:%M")
