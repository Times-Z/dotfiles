"""All the tunable knobs and the shared types of the whole app"""

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, Literal
import os

COMMAND_TIMEOUT_SECONDS: Final[int] = 10
SYSTEM_RUNNING: Final[str] = "running"
SYSTEM_DEGRADED: Final[str] = "degraded"
SCRUB_TIMER_PREFIX: Final[str] = "btrfs-scrub@"
# journal message ids systemd logs about a unit and what they say about it
SCRUB_JOURNAL_IDS: Final[dict[str, str]] = {
    "39f53479d3a045ac8e11786248231fbf": "started",
    "7ad2d189f7e94e70a38c781354912448": "deactivated",
    "ae8f7b866b0347b9af31fe1c80b127c0": "stopped",
    "d9b373ed55a64feb8242e02dbe79a49c": "failed",
    "98e322203f7a4ed290d09fe03c09fe15": "exited",
}
# what btrfs prints at the end of one run and the name the report shows it as
SCRUB_REPORT_PATTERNS: Final[dict[str, str]] = {
    "status": r"Status:\s+(\S+)",
    "csum": r"Error summary:\s+csum=(\d+)",
    "corrected": r"Corrected:\s+(\d+)",
    "uncorrectable": r"Uncorrectable:\s+(\d+)",
    "unverified": r"Unverified:\s+(\d+)",
    "swept": r"Total to scrub:\s+(\S+)",
}
# the error counts as the report leads with them and the statuses that mean
# the pass never covered the whole filesystem
SCRUB_ERROR_FIELDS: Final[tuple[str, ...]] = ("csum", "corrected", "uncorrectable", "unverified")
SCRUB_INTERRUPTED: Final[tuple[str, ...]] = ("aborted", "cancelled", "canceled", "interrupted")
# the journal kinds that close a run and let its end time be read
SCRUB_JOURNAL_ENDS: Final[frozenset[str]] = frozenset({"stopped", "deactivated", "failed", "exited"})
# Weekly scrub timers tolerate one missed run, then warn; stale is critical
# only after the additional grace window.
SCRUB_STALE_DAYS: Final[int] = 10
SCRUB_STALE_GRACE_DAYS: Final[int] = 8
# systemd keeps the run timestamps of a service in memory only so a reboot
# erases them; the journal is the durable memory and this small file is the
# fallback that covers a purged journal or a machine without journal access
SCRUB_MEMORY_FILE: Final[Path] = Path(
    os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
) / "system-check-scrubs.json"
SCRUB_MEMORY_DAYS: Final[int] = 180
# btrfs keeps five cumulative counters per device and reading them needs no
# root, so they are watched between polls: non zero warns, rising crits
BTRFS_COUNTERS: Final[tuple[str, ...]] = (
    "write_io_errs", "read_io_errs", "flush_io_errs", "corruption_errs", "generation_errs"
)
BTRFS_COUNTER_LABELS: Final[dict[str, str]] = {
    "write_io_errs": "write", "read_io_errs": "read", "flush_io_errs": "flush",
    "corruption_errs": "corrupt", "generation_errs": "gen",
}
# where the counters seen by the last polls live so a rise is spotted instead
# of being silently normalised into the picture, and how long a rise keeps
# shouting before it settles into a plain warning
BTRFS_STATS_FILE: Final[Path] = Path(
    os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
) / "system-check-devices.json"
BTRFS_ALERT_HOURS: Final[int] = 24
BTRFS_DEVICE_LABEL: Final[str] = "DEVICE STATS"
# journal reading stays bounded so no poll ever waits on a huge journal
JOURNAL_TIMEOUT_SECONDS: Final[int] = 20
JOURNAL_LINES_MAX: Final[int] = 2000
JOURNAL_WINDOW_DAYS: Final[int] = 30
SCRUB_JOURNAL_LINES: Final[int] = 400
HEALTH_JOURNAL_DAYS: Final[int] = 7
HEALTH_JOURNAL_LINES: Final[int] = 2000
SMARTD_JOURNAL_LINES: Final[int] = 1000
SMART_ALERT_HOURS: Final[int] = 24
SMART_DISK_TEMP_WARN_C: Final[int] = 50
SMART_DISK_TEMP_CRIT_C: Final[int] = 60
SMARTD_TEMP_STALE_HOURS: Final[int] = 24
NVME_TEMP_WARN_C: Final[int] = 70
NVME_TEMP_CRIT_C: Final[int] = 80
SMARTD_JOURNAL_LINES: Final[int] = 1000
HARDWARE_JOURNAL_DAYS: Final[int] = 7
HARDWARE_JOURNAL_LINES: Final[int] = 2000
SMARTD_SERVICE_PROPS: Final[tuple[str, ...]] = ("ActiveState", "Result", "NRestarts")
FAILED_LIST_MAX: Final[int] = 8
DETAIL_MAX_LENGTH: Final[int] = 70
LOG_TAIL_LINES: Final[int] = 200
TUI_ROW_LIMIT: Final[int] = 40

# services that must always run on this machine
CRITICAL_SERVICES: Final[tuple[str, ...]] = (
    "ly",
    "systemd-logind",
    "NetworkManager",
    "earlyoom",
    "grub-btrfsd",
    "smartd",
    "systemd-timesyncd",
)

GIBIB: Final[int] = 1024**3
BTRFS_METADATA_WARN_HEADROOM: Final[int] = 2 * GIBIB
BTRFS_METADATA_CRIT_HEADROOM: Final[int] = GIBIB // 2

DISK_FREE_WARN_PERCENT: Final[int] = 10
DISK_FREE_CRIT_PERCENT: Final[int] = 5
ZOMBIE_WARN_COUNT: Final[int] = 5
ZOMBIE_CRIT_COUNT: Final[int] = 25
ZOMBIE_SAMPLE_MAX: Final[int] = 3
TUI_REFRESH_SECONDS: Final[float] = 5.0

# update sources for the bar label and the dashboard section
# a missing helper just reports nothing
UPDATE_SOURCES: Final[tuple[tuple[str, tuple[str, ...]], ...]] = (
    ("PACMAN", ("checkupdates",)),
    ("AUR", ("yay", "-Qua")),
)
# AUR helpers tried by the updater in order of preference
AUR_HELPERS: Final[tuple[str, ...]] = ("paru", "yay")
UPDATE_TIMEOUT_SECONDS: Final[int] = 30
UPDATES_CACHE_SECONDS: Final[float] = 600.0
UPDATES_MIN_INTERVAL_SECONDS: Final[int] = 3600
# where the update picture rides between the quick bar polls and the
# dashboard as one small JSON file replaced atomically
UPDATES_CACHE_FILE: Final[Path] = Path(
    os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
) / "system-check-updates.json"
UPDATES_ATTEMPT_FILE: Final[Path] = UPDATES_CACHE_FILE.with_name("system-check-updates-attempt.json")
UPDATES_LOCK_FILE: Final[Path] = UPDATES_CACHE_FILE.with_name("system-check-updates.lock")

# service states meaning a scrub is running right now
SCRUB_RUNNING: Final[tuple[str, ...]] = ("active", "activating", "reloading")

# properties read from a scrub timer where the schedule lives and from the
# service it starts where the last real run lives, shared with the snapper timers
SCRUB_SERVICE_PROPS: Final[tuple[str, ...]] = (
    "ActiveState", "SubState", "Result", "ExecMainStatus", "ConditionResult",
    "ExecMainStartTimestamp", "ExecMainExitTimestamp", "ConditionTimestamp",
)
SCRUB_TIMER_PROPS: Final[tuple[str, ...]] = ("UnitFileState", "LastTriggerUSec", "NextElapseUSecRealtime")
TIMER_STATE_PROPS: Final[tuple[str, ...]] = (
    "UnitFileState", "ActiveState", "LastTriggerUSec", "NextElapseUSecRealtime"
)

# snapper keeps btrfs snapshots of every subvolume it is configured for; the
# snapshot folders and the generated grub file are readable without root, the
# configs in /etc/snapper are not, so the picture is built from what shows
SNAPPER_CONFIGS: Final[tuple[str, ...]] = ("snapper", "list-configs")
SNAPPER_DIR_NAME: Final[str] = ".snapshots"
SNAPPER_BACKUP_DIR: Final[Path] = Path("/etc/snapper/backup-configs")
SNAPPER_BACKUP_KEYS: Final[tuple[str, ...]] = (
    "config", "source-path", "target-path", "target-mode", "ssh-host", "automatic"
)
SNAPPER_GRUB_FILE: Final[Path] = Path("/boot/grub/grub-btrfs.cfg")
SNAPPER_TIMERS: Final[tuple[str, ...]] = (
    "snapper-timeline.timer", "snapper-cleanup.timer", "snapper-boot.timer"
)
# the cleanup methods that mean the machine took the snapshot on its own
SNAPPER_TIMELINE_CLEANUPS: Final[tuple[str, ...]] = ("timeline", "date")
# snapper's timeline helper names every config it runs for, and names only the
# ones with TIMELINE_CREATE set. The config files are root only, so that journal
# line is how an unprivileged check tells a disabled timeline from a broken one.
SNAPPER_TIMELINE_UNIT: Final[str] = "snapper-timeline.service"
SNAPPER_TIMELINE_LOG_DAYS: Final[int] = 3
SNAPPER_TIMELINE_LOG_LINES: Final[int] = 200
SNAPPER_TIMELINE_START_LINE: Final[str] = "Started Timeline"
SNAPPER_TIMELINE_CONFIG_LINE: Final[str] = "Running timeline for '"
SNAPPER_BACKUP_TIMER: Final[str] = "snapper-backup.timer"
SNAPPER_BACKUP_STALE_HOURS: Final[int] = 26
SNAPPER_BACKUP_STALE_HOURS: Final[int] = 26
# the timeline runs hourly so a day without one of its snapshots is already late
SNAPPER_STALE_HOURS: Final[int] = 26
SNAPPER_DEAD_HOURS: Final[int] = 72
# the grub file is rewritten by grub-btrfsd on every snapshot, an old one means
# the rollback entries stopped following the snapshots
SNAPPER_GRUB_STALE_HOURS: Final[int] = 24
SNAPPER_LIST_MAX: Final[int] = 8
# one grub menu line per bootable snapshot looks like @.snapshots/506/snapshot
GRUB_SNAPSHOT_PATTERN: Final[str] = r"@\.snapshots/(\d+)/snapshot"
# local snapshots are not a backup, but this machine accepts that: the row
# stays visible and neutral when no target is configured.
SNAPPER_REQUIRE_BACKUP: Final[bool] = False
# a config folder snapper sealed from us is a blind spot, not a broken backup:
# it warns until this knob says otherwise
SNAPPER_SEAL_WARN: Final[bool] = True
SNAPPER_SERVICE_PROPS: Final[tuple[str, ...]] = (
    "Result", "ExecMainStatus", "ExecMainStartTimestamp", "ExecMainExitTimestamp",
)
SNAPPER_INFO_TAGS: Final[tuple[str, ...]] = ("num", "date", "type", "cleanup", "pre_num", "description")

# Zombie warnings remain visible in the tooltip and TUI, but do not turn a
# transient child-process cleanup issue into a red bar icon.
NON_ALERTING_WARN_SECTIONS: Final[tuple[str, ...]] = ("ZOMBIES",)

Status = Literal["", "ok", "warn", "crit"]
Alt = Literal["ok", "alert"]

STATUS_OK: Final[Status] = "ok"
STATUS_WARN: Final[Status] = "warn"
STATUS_CRIT: Final[Status] = "crit"

ALT_OK: Final[Alt] = "ok"
ALT_ALERT: Final[Alt] = "alert"

# one tooltip line label detail status an empty status hides the column
# and a fully empty row renders as a blank separator line
Row = tuple[str, str, Status]

BLANK_ROW: Final[Row] = ("", "", "")

# whatever a collector hands over plain dicts and tuples shaped per
# category and described where they are built
Record = Any


@dataclass(frozen=True)
class Section:
    """One dashboard category with its collector and its tooltip renderer"""

    name: str
    collect: Any
    rows: Any
