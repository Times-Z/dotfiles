"""Small shared helpers for commands systemctl journal text ages and tooltips"""

import json
import os
import subprocess
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path

from const import (
    ALT_ALERT,
    ALT_OK,
    Alt,
    COMMAND_TIMEOUT_SECONDS,
    JOURNAL_LINES_MAX,
    JOURNAL_TIMEOUT_SECONDS,
    JOURNAL_WINDOW_DAYS,
    NON_ALERTING_WARN_SECTIONS,
    Row,
    STATUS_CRIT,
    STATUS_OK,
    STATUS_WARN,
    Status,
)


def run(
    command: Sequence[str],
    timeout: int = COMMAND_TIMEOUT_SECONDS,
    success_codes: Sequence[int] = (0,),
) -> tuple[bool, str]:
    """Run a command capturing stdout and reporting any failure as an empty result"""
    try:
        result = subprocess.run(
            command, capture_output=True, check=False, text=True, timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False, ""
    return result.returncode in success_codes, result.stdout.strip()


def run_detail(
    command: Sequence[str],
    timeout: int = COMMAND_TIMEOUT_SECONDS,
) -> tuple[int | None, str, str]:
    """Exit code with stdout and stderr, or a None code when the command could not run at all"""
    try:
        result = subprocess.run(
            command, capture_output=True, check=False, text=True, timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None, "", ""
    return result.returncode, result.stdout.strip(), result.stderr.strip()


def read_text(path: str) -> str:
    """Read a file or an empty string since psutil cannot see mount options"""
    try:
        return Path(path).read_text()
    except OSError:
        return ""


def load_json(path: Path) -> Any:
    """A json file read or an empty dict when it is absent or broken"""
    try:
        return json.loads(read_text(str(path)))
    except ValueError:
        return {}


def save_json(path: Path, value: Any) -> None:
    """Json written through a temp file rename so readers never see a half write"""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(value))
        os.replace(tmp, path)
    except OSError:
        pass


def journal_entries(unit_glob: str = "", kernel: bool = False, lines: int = JOURNAL_LINES_MAX,
                    since_days: int = JOURNAL_WINDOW_DAYS) -> list[dict[str, str]]:
    """Journal records newest first as flat dicts or an empty list when journalctl cannot answer"""
    command = ["journalctl", "--system", "--no-pager", "--output=json", "--reverse",
               "-n", str(lines), "--since", f"{since_days} days ago"]
    command += ["-k"] if kernel else ["-u", unit_glob]
    ok, output = run(command, JOURNAL_TIMEOUT_SECONDS)
    if not ok:
        return []
    entries: list[dict[str, str]] = []
    for line in output.splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict):
            entries.append({key: value for key, value in record.items() if isinstance(value, str)})
    return entries


def realtime_text(value: str) -> str:
    """A journal realtime timestamp in microseconds as iso local text or empty"""
    try:
        return datetime.fromtimestamp(int(value) / 1_000_000).strftime("%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError, OSError):
        return ""


def stamp_text(value: str) -> str:
    """A systemctl or iso timestamp as a compact date with the year only when it is not this one"""
    parsed = parse_timestamp(value)
    if parsed is None:
        return ""
    shape = "%d %b %Y %H:%M" if parsed.year != datetime.now().year else "%d %b %H:%M"
    return parsed.strftime(shape)


def parse_assignments(output: str) -> dict[str, str]:
    """Collect key equals value lines into a dict ignoring the rest"""
    values: dict[str, str] = {}
    for line in output.splitlines():
        key, separator, value = line.partition("=")
        if separator:
            values[key.strip()] = value.strip()
    return values


def systemctl_show(unit: str, props: Sequence[str]) -> dict[str, str]:
    """Fetch a few properties of one unit or an empty dict when systemctl fails"""
    ok, output = run(("systemctl", "show", unit, "-p", ",".join(props)))
    return parse_assignments(output) if ok else {}


def parse_show_blocks(output: str) -> list[dict[str, str]]:
    """Split multi unit systemctl show output into one dict per unit"""
    blocks = [parse_assignments(chunk) for chunk in output.split("\n\n")]
    return [block for block in blocks if block]


def shorten(value: str, max_length: int) -> str:
    """Cut a string to a max length ending it with dots"""
    return value if len(value) <= max_length else value[: max_length - 3] + "..."


def shorten_tail(value: str, max_length: int) -> str:
    """Cut a string from the front keeping its end where file names live"""
    return value if len(value) <= max_length else "…" + value[-max_length:]


def matches(query: str, *fields: str) -> bool:
    """True when the query is empty or found in any field"""
    return not query or any(query in field.lower() for field in fields)


def parse_timestamp(value: str) -> datetime | None:
    """A systemctl timestamp like Mon 2026-11-09 08:04:52 CET or an iso one read as naive local or None"""
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        parsed = None
    if parsed is not None:
        return parsed.replace(tzinfo=None)
    parts = value.split()
    if len(parts) < 3:
        return None
    try:
        return datetime.strptime(f"{parts[1]} {parts[2]}", "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def utc_to_local_stamp(value: str) -> str:
    """A UTC timestamp text rewritten in local time, unchanged when it is not one

    Snapper records every snapshot date in UTC while the rest of this script
    compares against local wall clock, so without this an hour of offset (two in
    summer) is added to every snapshot age and can fake a late or stalled verdict.
    """
    try:
        parsed = datetime.strptime(value.strip(), "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return value
    return parsed.replace(tzinfo=timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")


def timestamp_age(value: str) -> tuple[int, str] | None:
    """Days and human age like 5d ago parsed from a systemctl timestamp or None"""
    parsed = parse_timestamp(value)
    if parsed is None:
        return None
    now = datetime.now()
    days = max(0, (now - parsed).days)
    months = (now.year - parsed.year) * 12 + now.month - parsed.month - (now.day < parsed.day)
    if days < 1:
        return days, "today"
    if months >= 12:
        return days, f"{months // 12}y ago"
    if months >= 1:
        return days, f"{months}mo ago"
    return days, f"{days}d ago"


def age_text(seconds: float) -> str:
    """A duration as a compact age in seconds minutes or hours"""
    if seconds < 120:
        return f"{int(seconds)}s"
    if seconds < 7200:
        return f"{int(seconds // 60)}m"
    return f"{int(seconds // 3600)}h"


def stamp_hours(value: str) -> float:
    """How many hours a timestamp text sits in the past, huge when it is unknown"""
    parsed = parse_timestamp(value)
    return max(0.0, (datetime.now() - parsed).total_seconds() / 3600) if parsed else float("inf")


def recent_age(value: str) -> str:
    """A timestamp text as a bare age in minutes hours or days, without an ago tail"""
    parsed = parse_timestamp(value)
    if parsed is None:
        return "never"
    days = (datetime.now() - parsed).days
    return f"{days}d" if days else age_text((datetime.now() - parsed).total_seconds())


def format_uptime(seconds: float) -> str:
    """How long the box has been up like 3d 5h 12m"""
    days, rest = divmod(int(max(0.0, seconds)), 86400)
    hours, rest = divmod(rest, 3600)
    if days:
        return f"{days}d {hours}h {rest // 60}m"
    if hours:
        return f"{hours}h {rest // 60}m"
    return f"{rest // 60}m"


def hostname_facts() -> dict[str, str]:
    """Machine facts from hostnamectl json with architecture from uname instead"""
    ok, output = run(("hostnamectl", "--json=short"))
    if not ok:
        return {}
    try:
        raw = json.loads(output)
    except json.JSONDecodeError:
        return {}
    facts = {
        "Static hostname": raw.get("StaticHostname") or raw.get("Hostname") or "",
        "Operating System": raw.get("OperatingSystemPrettyName") or "",
        "Kernel": f"{raw.get('KernelName', '')} {raw.get('KernelRelease', '')}".strip(),
        "Architecture": os.uname().machine,
    }
    return {key: value for key, value in facts.items() if value}


def format_rows(rows: Sequence[Row]) -> str:
    """Render rows as the hover table with indented detail lines and separators"""
    label_width = max((len(label) for label, _, _ in rows if label), default=0)
    lines: list[str] = []
    for label, detail, status in rows:
        if not label and not detail and not status:
            lines.append("")
            continue
        padded = label.ljust(label_width) if label else " " * label_width
        suffix = f"  {status}" if status else ""
        lines.append(f"{padded}  {detail}{suffix}".rstrip())
    return "\n".join(lines)


def worst_of(rows: Sequence[Row]) -> Status:
    """The harshest status among the rows"""
    if any(status == STATUS_CRIT for _, _, status in rows):
        return STATUS_CRIT
    if any(status == STATUS_WARN for _, _, status in rows):
        return STATUS_WARN
    return STATUS_OK


def has_actionable_alert(sections: Sequence[tuple[str, Status]]) -> bool:
    """Critical rows always alert; explicitly informational warning sections do not"""
    return any(
        status == STATUS_CRIT
        or (status == STATUS_WARN and name not in NON_ALERTING_WARN_SECTIONS)
        for name, status in sections
    )


def has_informational_warning(sections: Sequence[tuple[str, Status]]) -> bool:
    """True when quiet warning sections exist but no actionable issue remains"""
    return not has_actionable_alert(sections) and any(
        status == STATUS_WARN and name in NON_ALERTING_WARN_SECTIONS
        for name, status in sections
    )


def overall_alt(sections: Sequence[tuple[str, Status]]) -> Alt:
    """The bar icon changes only for actionable warnings and all critical rows"""
    return ALT_ALERT if has_actionable_alert(sections) else ALT_OK
