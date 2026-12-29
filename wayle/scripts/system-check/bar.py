"""The bar payload that collects everything and prints one JSON line"""

import json

from checks import SECTIONS, safe_rows
from const import BLANK_ROW, Row, UPDATE_SOURCES
from updates import freshen_updates
from util import format_rows, overall_alt, recent_age, worst_of


def main() -> None:
    """Health paints the tooltip and the alt while the label counts cached pending updates"""
    rows: list[Row] = []
    section_statuses = []
    for index, section in enumerate(SECTIONS):
        if index:
            rows.append(BLANK_ROW)
        section_rows = safe_rows(section)
        rows.extend(section_rows)
        section_statuses.append((section.name, worst_of(section_rows)))
    alt = overall_alt(section_statuses)
    updates = freshen_updates()
    missing = list(updates.get("missing", [])) if updates else list(UPDATE_SOURCES)
    unavailable = updates is None or len(missing) == len(UPDATE_SOURCES)
    stale = bool(updates and updates.get("stale"))
    pending = len(updates["records"]) if updates else 0
    unknown_count = unavailable and not (updates and updates.get("cached")) or bool(missing and pending == 0)
    # The label only hedges when the data itself is uncertain: missing sources,
    # no usable cache, or data older than the refresh floor. Waiting on the
    # hourly limit with a complete cache is a normal count, not an estimate.
    text = "?" if unknown_count else (
        f"~{pending}" if stale or missing else str(pending)
    )
    if updates and (missing or stale or updates.get("rate_limited")
                    or updates.get("checking") or updates.get("limiter_error")):
        if updates.get("limiter_error"):
            source_state = "update check skipped: rate-limit state unavailable"
        elif updates.get("checking"):
            source_state = "update check in progress"
        elif updates.get("attempt_state") == "interrupted":
            wait = max(1, round(updates.get("retry_after_seconds", 0) / 60))
            source_state = f"previous check interrupted; retry in about {wait}m"
        elif updates.get("rate_limited"):
            wait = max(1, round(updates.get("retry_after_seconds", 0) / 60))
            source_state = f"hourly limit: next auto-check in about {wait}m"
        elif missing:
            source_state = f"sources unavailable: {' + '.join(missing)}"
        else:
            source_state = "using cached result"
        checked = recent_age(updates["checked"].isoformat(sep=" "))
        suffix = f"  last checked {checked} ago" if updates.get("checked") else ""
        rows.extend((BLANK_ROW, ("UPDATES", f"{source_state}{suffix}", "")))
    payload = {
        "text": text,
        "alt": alt,
        "tooltip": format_rows(rows),
    }
    print(json.dumps(payload))
