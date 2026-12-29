"""The thirteen health checks where each collector queries once and the rows paint the tooltip"""

import re
from collections.abc import Sequence
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Final
import xml.etree.ElementTree as ET

import psutil

from const import (
    BTRFS_ALERT_HOURS,
    BTRFS_COUNTERS,
    BTRFS_COUNTER_LABELS,
    BTRFS_DEVICE_LABEL,
    BTRFS_METADATA_CRIT_HEADROOM,
    BTRFS_METADATA_WARN_HEADROOM,
    BTRFS_STATS_FILE,
    CRITICAL_SERVICES,
    DETAIL_MAX_LENGTH,
    DISK_FREE_CRIT_PERCENT,
    DISK_FREE_WARN_PERCENT,
    FAILED_LIST_MAX,
    GIBIB,
    GRUB_SNAPSHOT_PATTERN,
    HARDWARE_JOURNAL_DAYS,
    HARDWARE_JOURNAL_LINES,
    LOG_TAIL_LINES,
    Record,
    Row,
    SCRUB_ERROR_FIELDS,
    SCRUB_INTERRUPTED,
    SCRUB_JOURNAL_ENDS,
    SCRUB_JOURNAL_IDS,
    SCRUB_JOURNAL_LINES,
    SCRUB_MEMORY_DAYS,
    SCRUB_MEMORY_FILE,
    SCRUB_REPORT_PATTERNS,
    SCRUB_RUNNING,
    SCRUB_SERVICE_PROPS,
    SCRUB_STALE_DAYS,
    SCRUB_STALE_GRACE_DAYS,
    SCRUB_TIMER_PREFIX,
    SCRUB_TIMER_PROPS,
    SNAPPER_BACKUP_DIR,
    SNAPPER_BACKUP_KEYS,
    SNAPPER_BACKUP_STALE_HOURS,
    SNAPPER_BACKUP_TIMER,
    SNAPPER_CONFIGS,
    SNAPPER_DEAD_HOURS,
    SNAPPER_DIR_NAME,
    SNAPPER_GRUB_FILE,
    SNAPPER_GRUB_STALE_HOURS,
    SNAPPER_INFO_TAGS,
    SNAPPER_REQUIRE_BACKUP,
    SNAPPER_SEAL_WARN,
    SNAPPER_SERVICE_PROPS,
    SNAPPER_STALE_HOURS,
    SNAPPER_TIMELINE_CLEANUPS,
    SNAPPER_TIMELINE_CONFIG_LINE,
    SNAPPER_TIMELINE_LOG_DAYS,
    SNAPPER_TIMELINE_LOG_LINES,
    SNAPPER_TIMELINE_START_LINE,
    SNAPPER_TIMELINE_UNIT,
    SNAPPER_TIMERS,
    SMARTD_JOURNAL_LINES,
    SMART_ALERT_HOURS,
    SMART_DISK_TEMP_CRIT_C,
    SMART_DISK_TEMP_WARN_C,
    SMARTD_TEMP_STALE_HOURS,
    SMARTD_SERVICE_PROPS,
    NVME_TEMP_CRIT_C,
    NVME_TEMP_WARN_C,
    Section,
    STATUS_CRIT,
    STATUS_OK,
    STATUS_WARN,
    Status,
    SYSTEM_DEGRADED,
    SYSTEM_RUNNING,
    TIMER_STATE_PROPS,
    ZOMBIE_CRIT_COUNT,
    ZOMBIE_SAMPLE_MAX,
    ZOMBIE_WARN_COUNT,
)
from util import (
    age_text,
    hostname_facts,
    journal_entries,
    load_json,
    parse_assignments,
    parse_show_blocks,
    parse_timestamp,
    read_text,
    realtime_text,
    recent_age,
    run,
    save_json,
    shorten,
    shorten_tail,
    stamp_hours,
    systemctl_show,
    timestamp_age,
    utc_to_local_stamp,
)


def collect_system() -> Record:
    """The systemd feeling of the machine plus the hostname facts"""
    ok, state = run(("systemctl", "is-system-running"))
    return {"available": ok or bool(state), "state": state or "unknown", "facts": hostname_facts()}


def collect_units(scope: Sequence[str]) -> Record:
    """Loaded units of one scope as tuples or None when systemctl stays silent"""
    ok, output = run(
        ("systemctl", *scope, "list-units", "--all", "--no-legend", "--plain", "--no-pager")
    )
    if not ok:
        return None
    return [
        (*columns[:4], columns[4] if len(columns) > 4 else "")
        for line in output.splitlines()
        for columns in [line.split(None, 4)] if len(columns) >= 4
    ]


def collect_services() -> Record:
    """The critical services from one batched systemctl show or None"""
    if not CRITICAL_SERVICES:
        return []
    props = ("Id", "ActiveState", "SubState", "Description", "NRestarts", "ExecMainStartTimestamp")
    query = ["systemctl", "show", *(f"{name}.service" for name in CRITICAL_SERVICES)]
    for prop in props:
        query += ["-p", prop]
    ok, output = run(query)
    if not ok:
        return None
    blocks = {block.get("Id", ""): block for block in parse_show_blocks(output)}
    return [
        {"ActiveState": "unknown", **blocks.get(f"{name}.service", {}), "Name": name}
        for name in CRITICAL_SERVICES
    ]


def collect_jobs() -> Record:
    """Pending systemd jobs as raw line with columns or None"""
    ok, output = run(("systemctl", "list-jobs", "--no-legend", "--plain"))
    if not ok:
        return None
    return [(line, tuple(line.split(None, 3))) for line in output.splitlines() if line.strip()]


def collect_clock() -> Record:
    """Timedatectl facts about the wall clock or None"""
    ok, output = run(("timedatectl", "show"))
    if not ok or not output:
        return None
    return parse_assignments(output) or None


def btrfs_mounts() -> list[str]:
    """One mount point per btrfs device with the root first"""
    mounts_by_device: dict[str, str] = {}
    for part in psutil.disk_partitions(all=True):
        if part.fstype != "btrfs":
            continue
        current = mounts_by_device.get(part.device)
        if current is None or len(part.mountpoint) < len(current):
            mounts_by_device[part.device] = part.mountpoint
    return sorted(mounts_by_device.values(), key=lambda mount: (mount != "/", mount))


def systemd_instance(mount_point: str) -> str:
    """A mount point escaped into its scrub instance name the way systemd does with dashes and hex"""
    if mount_point in ("", "/", "/.", "/.."):
        return "-"
    def escape(char: str, index: int) -> str:
        if char == "/":
            return "-"
        if char == "." and index == 0:
            return "\\x2e"
        if char.isascii() and (char.isalnum() or char in "_.:"):
            return char
        return "".join(f"\\x{byte:02x}" for byte in char.encode())
    return "".join(escape(char, index) for index, char in enumerate(mount_point.strip("/")))


def root_mount_options() -> str:
    """The mount options of root straight from the proc mounts file since psutil hides them"""
    for line in read_text("/proc/mounts").splitlines():
        columns = line.split()
        if len(columns) >= 4 and columns[1] == "/":
            return columns[3]
    return ""


def scrub_timer_units() -> dict[str, str]:
    """The existing btrfs scrub timers mapped from instance to unit"""
    ok, output = run(
        ("systemctl", "list-timers", f"{SCRUB_TIMER_PREFIX}*", "--all", "--no-legend", "--plain")
    )
    if not ok:
        return {}
    words = " ".join(output.splitlines()).split()
    found = [w for w in words if w.startswith(SCRUB_TIMER_PREFIX) and w.endswith(".timer")]
    return {w.removeprefix(SCRUB_TIMER_PREFIX).removesuffix(".timer"): w for w in found}


def load_scrub_memory() -> dict[str, dict[str, str]]:
    """The remembered scrub runs keyed by service unit dropping the old and unusable ones"""
    stored = load_json(SCRUB_MEMORY_FILE)
    if not isinstance(stored, dict):
        return {}
    limit = datetime.now() - timedelta(days=SCRUB_MEMORY_DAYS)
    memory: dict[str, dict[str, str]] = {}
    for unit, facts in stored.items():
        if not unit.startswith(SCRUB_TIMER_PREFIX) or not isinstance(facts, dict):
            continue
        kept = {key: value for key, value in facts.items() if isinstance(value, str)}
        if not kept.get("finished"):  # a run still going has no outcome to believe yet
            kept.pop("result", None)
            kept.pop("exit", None)
        if (parse_timestamp(kept.get("started", "")) or datetime.min) >= limit:
            memory[unit] = kept
    return memory


def save_scrub_memory(memory: dict[str, dict[str, str]]) -> None:
    """Remembered runs written back only when this poll actually saw a new scrub"""
    save_json(SCRUB_MEMORY_FILE, memory)


def journal_match(pattern: str, message: str) -> str:
    """The first group of one regular expression when the journal message matches it"""
    found = re.search(pattern, message)
    return found.group(1) if found else ""


def journal_unit(entry: dict[str, str]) -> str:
    """The scrub service one journal record speaks about whether systemd or btrfs spoke"""
    for key in ("UNIT", "_SYSTEMD_UNIT"):
        unit = entry.get(key, "")
        if unit.startswith(SCRUB_TIMER_PREFIX) and unit.endswith(".service"):
            return unit
    return ""


def scrub_outcome(fields: dict[str, str]) -> dict[str, str]:
    """What btrfs said about one run as the status, the error text and the one line text"""
    status = fields.get("status", "")
    errors = " ".join(f"{name}={fields[name]}" for name in SCRUB_ERROR_FIELDS
                      if fields.get(name, "0") not in ("0", ""))
    swept = f" swept {fields['swept']}" if fields.get("swept") else ""
    if errors:
        report = f"{errors}{swept}"
    elif status in SCRUB_INTERRUPTED:
        report = f"{status}{swept}"
    else:
        report = f"no errors{swept}"
    return {"status": status, "errors": errors, "report": report}


def scrub_journal_runs() -> dict[str, dict[str, str]]:
    """The last run of every scrub service as the journal keeps it across reboots"""
    runs: dict[str, dict[str, str]] = {}
    counted: dict[str, dict[str, str]] = {}
    closed: set[str] = set()
    for entry in journal_entries(f"{SCRUB_TIMER_PREFIX}*.service", lines=SCRUB_JOURNAL_LINES):
        unit, message = journal_unit(entry), entry.get("MESSAGE", "")
        stamp = realtime_text(entry.get("__REALTIME_TIMESTAMP", ""))
        if not unit or not stamp or unit in closed:
            continue
        run = runs.setdefault(unit, {"started": "", "finished": "", "result": "", "exit": "", "report": ""})
        kind = SCRUB_JOURNAL_IDS.get(entry.get("MESSAGE_ID", ""), "")
        if kind == "started":
            run["started"] = run["started"] or stamp
            closed.add(unit)  # whatever comes next belongs to an older run
        elif kind in SCRUB_JOURNAL_ENDS:
            run["finished"] = run["finished"] or stamp
            if kind == "failed":
                run["result"] = journal_match(r"result '([^']+)'", message) or run["result"] or "failed"
            elif kind == "deactivated":
                run["result"] = run["result"] or "success"
            elif kind == "exited":
                run["exit"] = journal_match(r"status=(\d+)", message) or run["exit"]
        for name, pattern in SCRUB_REPORT_PATTERNS.items():
            value = journal_match(pattern, message)
            if value:
                counted.setdefault(unit, {}).setdefault(name, value)
    for unit, run in runs.items():
        if counted.get(unit):
            run.update(scrub_outcome(counted[unit]))
    return {unit: run for unit, run in runs.items() if run["started"] or run["finished"]}


def run_stamp(facts: dict[str, str]) -> datetime:
    """When a remembered or journal logged scrub run ended as a datetime usable for comparisons"""
    return parse_timestamp(facts.get("finished", "") or facts.get("started", "")) or datetime.min


def newer_run(candidate: dict[str, str], chosen: dict[str, str]) -> bool:
    """True when one known run is younger than the run already kept"""
    return bool(candidate) and run_stamp(candidate) > run_stamp(chosen)


def same_started(left: str, right: str) -> bool:
    """True when two timestamp texts name a run start within a few seconds"""
    first, second = parse_timestamp(left), parse_timestamp(right)
    return bool(first and second) and abs((first - second).total_seconds()) < 5


def collect_scrubs() -> Record:
    """One scrub record per mounted filesystem and per orphan timer with raw systemctl strings"""
    memory = load_scrub_memory()
    journal = scrub_journal_runs()
    before = dict(memory)

    def query(mount: str | None, instance: str, timer_unit: str = "") -> dict[str, Any]:
        """One scrub where the service wins then the freshest of what was remembered or logged"""
        service_unit = f"{SCRUB_TIMER_PREFIX}{instance}.service"
        timer = systemctl_show(timer_unit, SCRUB_TIMER_PROPS) if timer_unit else {}
        service = systemctl_show(service_unit, SCRUB_SERVICE_PROPS)
        started = service.get("ExecMainStartTimestamp", "")
        finished = service.get("ExecMainExitTimestamp", "")
        result = service.get("Result", "")
        exit_code = service.get("ExecMainStatus", "")
        # a reboot clears the runtime timestamps of the service so the run this
        # check already saw is remembered and used instead of the timer date,
        # and only a run that ended has an outcome worth remembering
        remembered = True
        if started or finished:
            remembered = False
            if finished:
                memory[service_unit] = {"started": started, "finished": finished,
                                        "result": result, "exit": exit_code}
        else:
            kept = memory.get(service_unit, {})
            facts = journal.get(service_unit, {})
            facts = facts if newer_run(facts, kept) else kept
            remembered = bool(facts)
            started, finished = facts.get("started", ""), facts.get("finished", "")
            result, exit_code = facts.get("result", result), facts.get("exit", exit_code)
        # a start that finds the filesystem unmounted trips the unit condition
        # and systemd still calls that a success so the skip is kept apart
        skipped = service.get("ConditionTimestamp", "") if service.get("ConditionResult", "") == "no" else ""
        # the timer only remembers its own firings so a hand started scrub stays
        # invisible there while the service always knows its last run
        last = finished or started or timer.get("LastTriggerUSec", "")
        running = service.get("ActiveState", "") in SCRUB_RUNNING
        # what btrfs reported is only worth showing about the run being shown,
        # and a pass it never finished is an unchecked filesystem, not a broken disk
        logged = journal.get(service_unit, {})
        outcome = logged if not running and same_started(logged.get("started", ""), started) else {}
        return {
            "mount": mount, "instance": instance, "timer": timer_unit, "service": service_unit,
            "state": timer.get("UnitFileState", ""), "last": last, "skipped": skipped,
            "next": timer.get("NextElapseUSecRealtime", ""),
            "active": service.get("ActiveState", ""), "sub": service.get("SubState", ""),
            "result": result, "exit": exit_code, "started": started, "finished": finished,
            "status": outcome.get("status", ""), "errors": outcome.get("errors", ""),
            "report": outcome.get("report", ""), "remembered": remembered and bool(started or finished),
        }

    timers = scrub_timer_units()
    records: list[dict[str, Any]] = []
    seen: set[str] = set()
    for mount_point in btrfs_mounts():
        instance = systemd_instance(mount_point)
        seen.add(instance)
        records.append(query(mount_point, instance, timers.get(instance, "")))
    for instance, timer_unit in sorted(timers.items()):
        if instance not in seen:
            records.append(query(None, instance, timer_unit))
    if memory != before:
        save_scrub_memory(memory)
    return records


def scrub_duration(info: dict[str, Any]) -> str:
    """How long the last scrub run took as compact text or empty when one end is unknown"""
    started = parse_timestamp(info["started"])
    if started is None:
        return ""
    if info["active"] in SCRUB_RUNNING:
        return age_text((datetime.now() - started).total_seconds())
    finished = parse_timestamp(info["finished"])
    if finished is None or finished < started:
        return ""
    return age_text((finished - started).total_seconds())


def collect_disks() -> Record:
    """Usage per btrfs filesystem and the options of root with a negative total when unreadable"""
    wanted = set(btrfs_mounts())
    devices = {p.mountpoint: p.device for p in psutil.disk_partitions(all=True) if p.mountpoint in wanted}
    disks: list[dict[str, Any]] = []
    for mount_point in sorted(wanted, key=lambda mount: (mount != "/", mount)):
        try:
            usage = psutil.disk_usage(mount_point)
            disks.append({"mount": mount_point, "device": devices.get(mount_point, "?"),
                          "total": usage.total, "free": usage.free})
        except OSError:
            disks.append({"mount": mount_point, "device": devices.get(mount_point, "?"), "total": -1, "free": -1})
    return disks, root_mount_options()


def parse_btrfs_usage(output: str) -> dict[str, int | str]:
    """Metadata allocation and unallocated device bytes from btrfs filesystem usage --raw"""
    metadata = re.search(
        r"^Metadata,([^:]+):\s*Size:(\d+),\s*Used:(\d+)",
        output,
        re.MULTILINE,
    )
    unallocated = re.search(r"^\s*Device unallocated:\s*(\d+)\s*$", output, re.MULTILINE)
    if not metadata:
        return {}
    profile, total, used = metadata.groups()
    return {
        "profile": profile.strip(),
        "metadata_total": int(total),
        "metadata_used": int(used),
        "unallocated": int(unallocated.group(1)) if unallocated else -1,
    }


def collect_btrfs_space() -> Record:
    """Metadata headroom per Btrfs filesystem including unallocated device space"""
    spaces: list[dict[str, Any]] = []
    failures: list[str] = []
    for mount in btrfs_mounts():
        ok, output = run(("btrfs", "filesystem", "usage", "--raw", mount))
        info = parse_btrfs_usage(output) if ok else {}
        if not info or info["unallocated"] < 0:
            failures.append(mount)
            continue
        profile = str(info["profile"])
        redundancy = 4 if "RAID1C4" in profile else 3 if "RAID1C3" in profile else 2 if (
            any(name in profile for name in ("DUP", "RAID1", "RAID10"))
        ) else 1
        allocated_free = max(0, int(info["metadata_total"]) - int(info["metadata_used"]))
        headroom = allocated_free + int(info["unallocated"]) // redundancy
        spaces.append({
            "mount": mount,
            **info,
            "headroom": headroom,
            "used_percent": int(info["metadata_used"]) * 100 / max(1, int(info["metadata_total"])),
        })
    return {"spaces": spaces, "failures": failures, "complete": not failures and len(spaces) == len(btrfs_mounts())}


def physical_device_name(device: str) -> str:
    """A Btrfs partition as its NVMe controller or whole SATA device"""
    nvme = re.match(r"^(/dev/nvme\d+)n\d+(?:p\d+)?$", device)
    if nvme:
        return nvme.group(1)
    sata = re.match(r"^(/dev/(?:sd|vd|xvd)[a-z]+)\d+$", device)
    return sata.group(1) if sata else device


def smartd_temperature(message: str) -> tuple[str, int] | None:
    """The current SATA temperature smartd logged after an attribute change"""
    match = re.search(
        r"Device:\s+(/dev/\S+?)(?:\s+\[[^]]+\])?,\s+SMART Usage Attribute:\s+194\s+"
        r"Temperature_Celsius changed from \d+ to (\d+)",
        message,
        re.IGNORECASE,
    )
    if not match:
        return None
    return physical_device_name(match.group(1)), int(match.group(2))


def smartd_self_test(message: str) -> tuple[str, str, str] | None:
    """A smartd self-test result (device, kind, result)"""
    match = re.search(
        r"Device(?::|\s)\s*(/dev/\S+?)(?:\s+\[[^]]+\])?,?\s+"
        r"(?:previous\s+)?(?:(short|long)\s+)?self-test completed\s+"
        r"(without error|with error|with read failure|aborted)",
        message,
        re.IGNORECASE,
    )
    if not match:
        return None
    device, kind, result = match.groups()
    return physical_device_name(device), (kind or "self").lower(), result.lower()


def smartd_event_severity(message: str) -> Status:
    """Classify a smartd message only when it reports an actual health/test failure"""
    text = message.lower()
    if ("without error" in text or "is smart capable" in text
            or smartd_temperature(message) is not None):
        return ""
    if re.search(r"critical warning|media and data integrity errors?:\s*[1-9]|"
                 r"uncorrectable|is failing|self-test.*(?:failed|error|read failure)|"
                 r"smart.*(?:failed|failure|bad health)", text):
        return STATUS_CRIT
    if re.search(r"reallocated.*(?:changed|increased)|pending sector|offline uncorrectable|"
                 r"udma crc.*(?:changed|increased)", text):
        return STATUS_WARN
    return ""


def kernel_hardware_event(message: str) -> tuple[Status, str] | None:
    """A kernel MCE, EDAC, PCIe AER or NVMe hardware failure, excluding startup chatter"""
    text = message.lower()
    critical = (
        r"\bhardware error\b", r"\bmachine check\b", r"\bmce: .*error",
        r"\bedac.*\b(?:ue|uncorrected|uncorrectable)\b",
        r"\baer:.*(?:uncorrected|fatal|non-fatal)",
        r"\bnvme\w*:.*(?:i/o error|timed out|timeout|resetting controller|abort)",
    )
    warning = (
        r"\bedac.*\b(?:ce|corrected)\b", r"\baer:.*corrected error",
        r"\bnvme\w*:.*(?:degraded|critical warning)",
    )
    if any(re.search(pattern, text) for pattern in critical):
        return STATUS_CRIT, "hardware error"
    if any(re.search(pattern, text) for pattern in warning):
        return STATUS_WARN, "corrected hardware error"
    return None


def hwmon_nvme_temperatures() -> dict[str, dict[str, int]]:
    """NVMe composite temperature and device-provided warn/critical thresholds via sysfs"""
    found: dict[str, dict[str, int]] = {}
    for hwmon in Path("/sys/class/hwmon").glob("hwmon*"):
        if read_text(str(hwmon / "name")).strip() != "nvme":
            continue
        resolved = str((hwmon / "device").resolve())
        controller = re.search(r"/nvme/(nvme\d+)$", resolved)
        if not controller:
            continue
        device = f"/dev/{controller.group(1)}"
        inputs = sorted(hwmon.glob("temp*_input"))
        composite = next(
            (path for path in inputs if read_text(str(hwmon / f"{path.stem.removesuffix('_input')}_label"))
             .strip().lower() == "composite"),
            inputs[0] if inputs else None,
        )
        if composite is None:
            continue
        try:
            current = int(read_text(str(composite)).strip()) // 1000
        except ValueError:
            continue
        base = composite.stem.removesuffix("_input")

        def threshold(suffix: str, fallback: int) -> int:
            try:
                return int(read_text(str(hwmon / f"{base}_{suffix}")).strip()) // 1000
            except ValueError:
                return fallback

        found[device] = {
            "temperature": current,
            "warn": threshold("max", NVME_TEMP_WARN_C),
            "crit": threshold("crit", NVME_TEMP_CRIT_C),
        }
    return found


def collect_hardware() -> Record:
    """Rootless disk temperatures, smartd/self-test alerts and kernel hardware errors"""
    devices: dict[str, dict[str, Any]] = {}
    for part in psutil.disk_partitions(all=True):
        if part.fstype != "btrfs":
            continue
        name = physical_device_name(part.device)
        item = devices.setdefault(name, {"device": name, "mounts": set(), "model": "", "temperature": None,
                                         "temperature_source": "", "warn_temp": SMART_DISK_TEMP_WARN_C,
                                         "crit_temp": SMART_DISK_TEMP_CRIT_C, "self_test": ""})
        item["mounts"].add(part.mountpoint)

    nvme_temps = hwmon_nvme_temperatures()
    for device, sensor in nvme_temps.items():
        if device not in devices:
            continue
        controller = device.removeprefix("/dev/")
        sysfs = Path("/sys/class/nvme") / controller
        devices[device].update({
            "model": read_text(str(sysfs / "model")).strip(),
            "temperature": sensor["temperature"],
            "temperature_source": "sysfs",
            "warn_temp": sensor["warn"],
            "crit_temp": sensor["crit"],
        })

    smartd_entries = journal_entries(
        "smartd.service", lines=SMARTD_JOURNAL_LINES, since_days=HARDWARE_JOURNAL_DAYS
    )
    events: dict[tuple[str, str], dict[str, Any]] = {}
    for entry in smartd_entries:
        message = entry.get("MESSAGE", "")
        stamp = realtime_text(entry.get("__REALTIME_TIMESTAMP", ""))
        temperature = smartd_temperature(message)
        if temperature:
            device, value = temperature
            if device in devices and devices[device]["temperature_source"] != "sysfs":
                devices[device].update({
                    "temperature": value,
                    "temperature_source": "smartd",
                    "warn_temp": SMART_DISK_TEMP_WARN_C,
                    "crit_temp": SMART_DISK_TEMP_CRIT_C,
                    "temperature_time": stamp,
                })
        test = smartd_self_test(message)
        if test:
            device, kind, result = test
            if device in devices and not devices[device]["self_test"]:
                label = f"{kind} test" if kind != "self" else "self-test"
                outcome = "passed" if result == "without error" else result
                devices[device]["self_test"] = f"{label} {outcome}"
                devices[device]["self_test_time"] = stamp
                if result != "without error":
                    key = (device, "self-test failure")
                    events[key] = {
                        "source": "smartd", "device": device, "kind": key[1],
                        "status": STATUS_CRIT, "message": shorten(message, DETAIL_MAX_LENGTH),
                        "time": stamp, "age_hours": stamp_hours(stamp),
                    }
        severity = smartd_event_severity(message)
        if severity:
            match = re.search(r"Device(?::|\s)\s*(/dev/\S+)", message)
            device = physical_device_name(match.group(1)) if match else "storage"
            kind = "SMART health error" if severity == STATUS_CRIT else "SMART attribute changed"
            key = (device, kind)
            previous = events.get(key)
            if previous is None:
                events[key] = {
                    "source": "smartd", "device": device, "kind": kind, "status": severity,
                    "message": shorten(message, DETAIL_MAX_LENGTH), "time": stamp,
                    "age_hours": stamp_hours(stamp),
                }

    for entry in journal_entries(kernel=True, lines=HARDWARE_JOURNAL_LINES, since_days=HARDWARE_JOURNAL_DAYS):
        message = entry.get("MESSAGE", "")
        event = kernel_hardware_event(message)
        if not event:
            continue
        severity, kind = event
        stamp = realtime_text(entry.get("__REALTIME_TIMESTAMP", ""))
        key = ("kernel", kind)
        if key not in events:
            events[key] = {
                "source": "kernel", "device": "hardware", "kind": kind, "status": severity,
                "message": shorten(message, DETAIL_MAX_LENGTH), "time": stamp,
                "age_hours": stamp_hours(stamp),
            }

    records: list[dict[str, Any]] = []
    for device, facts in sorted(devices.items()):
        temp = facts["temperature"]
        if temp is None:
            status: Status = ""
        elif temp >= facts["crit_temp"]:
            status = STATUS_CRIT
        elif temp >= facts["warn_temp"]:
            status = STATUS_WARN
        else:
            status = STATUS_OK
        facts["status"] = status
        facts["mounts"] = sorted(facts["mounts"])
        records.append(facts)
    return {
        "devices": records,
        "events": sorted(events.values(), key=lambda event: event["age_hours"]),
        "smartd_available": bool(smartd_entries),
        "smartd": systemctl_show("smartd.service", SMARTD_SERVICE_PROPS),
    }


def parse_device_stats(output: str) -> dict[str, dict[str, int]]:
    """The btrfs device stats block of one filesystem read as integers keyed by device path"""
    stats: dict[str, dict[str, int]] = {}
    for line in output.splitlines():
        fields = line.split()
        if len(fields) != 2 or not fields[0].startswith("["):
            continue
        device, _, counter = fields[0].lstrip("[").partition("].")
        try:
            value = int(fields[1])
        except ValueError:
            continue
        stats.setdefault(device, {})[counter] = value
    return stats


def counters_map(value: Any) -> dict[str, dict[str, int]]:
    """The device to counters nesting of the watch file dropping anything malformed"""
    if not isinstance(value, dict):
        return {}
    return {
        device: {name: number for name, number in counters.items() if isinstance(number, int)}
        for device, counters in value.items() if isinstance(counters, dict)
    }


def stamps_map(value: Any) -> dict[str, datetime]:
    """The device to last movement times of the watch file dropping the unreadable ones"""
    if not isinstance(value, dict):
        return {}
    stamps = {device: parse_timestamp(text) for device, text in value.items() if isinstance(text, str)}
    return {device: stamp for device, stamp in stamps.items() if stamp is not None}


def load_device_watch() -> dict[str, Any]:
    """The counters and the moments they last moved as the previous polls left them"""
    stored = load_json(BTRFS_STATS_FILE)
    shape = stored if isinstance(stored, dict) else {}
    reasons = shape.get("reasons", {})
    reasons = {device: value for device, value in reasons.items()
               if isinstance(device, str) and value in ("rise", "reset")} if isinstance(reasons, dict) else {}
    return {
        "devices": counters_map(shape.get("devices")),
        "changed": stamps_map(shape.get("changed")),
        "reasons": reasons,
    }


def device_payload(
    stats: dict[str, dict[str, int]],
    changed: dict[str, datetime | None],
    reasons: dict[str, str],
) -> dict[str, Any]:
    """The watch file content these counters and movement times would write"""
    return {
        "devices": {
            device: {name: counters.get(name, 0) for name in BTRFS_COUNTERS}
            for device, counters in stats.items()
        },
        "changed": {device: stamp.isoformat(sep=" ") for device, stamp in changed.items() if stamp},
        "reasons": {device: reason for device, reason in reasons.items() if device in stats},
    }


def save_device_watch(
    stats: dict[str, dict[str, int]],
    changed: dict[str, datetime | None],
    reasons: dict[str, str],
) -> None:
    """Counters and their movement times written back so a rise keeps talking for a while"""
    save_json(BTRFS_STATS_FILE, device_payload(stats, changed, reasons))


def damaged_blocks(message: str) -> list[tuple[str, str, str, str]]:
    """The device inode offset and path of every damaged block one kernel line names"""
    found = re.search(
        r"BTRFS warning \(device (\S+)\): scrub: checksum error .*inode (\d+) offset (\d+).*\(path: (.*)\)", message)
    if found:
        return [(found.group(1), found.group(2), found.group(3), found.group(4))]
    found = re.search(r"BTRFS warning \(device (\S+)\): csum failed root \d+ ino (\d+) off (\d+)", message)
    return [(found.group(1), found.group(2), found.group(3), "")] if found else []


def btrfs_damaged_files() -> dict[str, dict[str, Any]]:
    """Which files hold unreadable blocks as the kernel logged them with the newest sighting"""
    found: dict[str, dict[str, dict[str, Any]]] = {}
    newest: dict[str, datetime] = {}
    for entry in journal_entries(kernel=True):
        blocks = damaged_blocks(entry.get("MESSAGE", ""))
        if not blocks:
            continue
        stamp = parse_timestamp(realtime_text(entry.get("__REALTIME_TIMESTAMP", "")))
        for device, inode, offset, path in blocks:
            if stamp and device not in newest:
                newest[device] = stamp  # records come newest first so this is the last sighting
            block = found.setdefault(device, {}).setdefault(inode, {"inode": inode, "path": "", "offsets": []})
            block["path"] = block["path"] or path
            if offset not in block["offsets"]:
                block["offsets"].append(offset)
    return {
        device: {
            "logged": newest.get(device),
            "files": sorted(blocks.values(), key=lambda block: (-len(block["offsets"]), block["inode"])),
        }
        for device, blocks in found.items()
    }


def collect_devices() -> Record:
    """Cumulative io counters per device with the damaged files listed once something is wrong"""
    stats: dict[str, dict[str, int]] = {}
    homes: dict[str, str] = {}
    failures: list[str] = []
    mounts = btrfs_mounts()
    for mount_point in mounts:
        ok, output = run(("btrfs", "device", "stats", mount_point))
        if not ok:
            failures.append(mount_point)
            continue
        found = parse_device_stats(output)
        if not found:
            failures.append(mount_point)
        for device, counters in found.items():
            stats[device] = counters
            homes[device] = mount_point
    watch = load_device_watch()
    changed: dict[str, datetime | None] = {}
    reasons: dict[str, str] = {}
    complete = not failures and len(stats) >= len(mounts)
    for device, counters in stats.items():
        seen = watch["devices"].get(device, {})
        rose = bool(seen) and any(counters.get(name, 0) > seen.get(name, 0) for name in BTRFS_COUNTERS)
        reset = bool(seen) and any(counters.get(name, 0) < seen.get(name, 0) for name in BTRFS_COUNTERS)
        nonzero = sum(counters.values()) > 0
        if not nonzero:
            changed[device] = None
            continue
        if rose:
            changed[device] = datetime.now()
            reasons[device] = "rise"
        elif reset:
            changed[device] = datetime.now()
            reasons[device] = "reset"
        else:
            changed[device] = watch["changed"].get(device)
            if device in watch["reasons"]:
                reasons[device] = watch["reasons"][device]
    damaged = btrfs_damaged_files() if any(sum(c.values()) for c in stats.values()) else {}
    # Never replace a complete baseline with a partial read: a transiently
    # unmounted filesystem must not turn its next observed error into "first seen".
    if complete and device_payload(stats, changed, reasons) != device_payload(
        watch["devices"], watch["changed"], watch["reasons"]
    ):
        save_device_watch(stats, changed, reasons)
    return {
        "stats": stats, "homes": homes, "changed": changed,
        "reasons": reasons, "damaged": damaged, "failures": failures,
        "complete": complete,
    }


def parse_snapper_configs(output: str) -> dict[str, str]:
    """Parse snapper's table output across Unicode and ASCII separators/locales"""
    configs: dict[str, str] = {}
    for line in output.splitlines():
        separator = "│" if "│" in line else "|" if "|" in line else ""
        if separator:
            name, _, subvolume = line.partition(separator)
        else:
            columns = line.split(None, 1)
            if len(columns) != 2:
                continue
            name, subvolume = columns
        name, subvolume = name.strip(), subvolume.strip()
        if name.lower() in ("config", "configuration") or set(name) <= {"─", "-", " "}:
            continue
        if name and subvolume.startswith("/") and not name.startswith("─"):
            configs[name] = subvolume
    return configs


def snapper_configs() -> dict[str, str]:
    """The snapper configs and the subvolume each one watches as the tool lists them"""
    ok, output = run(SNAPPER_CONFIGS)
    return parse_snapper_configs(output) if ok else {}


def snapshot_info(folder: Path) -> dict[str, str]:
    """What snapper recorded about one snapshot or an empty dict when its info file is broken"""
    try:
        tree = ET.parse(folder / "info.xml").getroot()
    except (OSError, ET.ParseError):
        return {}
    info = {tag: (tree.findtext(tag) or "").strip() for tag in SNAPPER_INFO_TAGS}
    if info.get("date"):  # snapper records UTC, every age here is local
        info["date"] = utc_to_local_stamp(info["date"])
    return info


def snbk_targets() -> tuple[dict[str, list[dict[str, Any]]], list[str]]:
    """The snbk targets per config and names of unreadable or malformed config files"""
    found: dict[str, list[dict[str, Any]]] = {}
    errors: list[str] = []
    try:
        paths = sorted(SNAPPER_BACKUP_DIR.glob("*.json"))
    except OSError:
        return found, ["backup-configs directory unreadable"]
    for path in paths:
        data = load_json(path)
        if not isinstance(data, dict) or not data.get("config"):
            errors.append(path.name)
            continue
        target = {key: data.get(key) for key in SNAPPER_BACKUP_KEYS}
        found.setdefault(str(data["config"]), []).append(target)
    return found, errors


def snapshot_entry(name: str, subvolume: str) -> dict[str, Any]:
    """Everything readable about one snapper config from its own snapshot folder"""
    folder = Path(subvolume) / SNAPPER_DIR_NAME
    entry: dict[str, Any] = {"config": name, "subvolume": subvolume, "folder": str(folder),
                             "snapshots": [], "broken": 0, "leaked": [], "sealed": ""}
    try:
        numbers = sorted(int(child.name) for child in folder.iterdir() if child.name.isdigit())
    except OSError as exc:
        entry["sealed"] = exc.strerror or "unreadable"
        return entry
    snaps = [info for info in (snapshot_info(folder / str(number)) for number in numbers) if info.get("date")]
    posted = {snap["pre_num"] for snap in snaps if snap["type"] == "post" and snap["pre_num"]}
    entry["snapshots"] = sorted(snaps, key=lambda snap: snap["date"])
    entry["broken"] = len(numbers) - len(snaps)
    entry["leaked"] = [snap["num"] for snap in snaps if snap["type"] == "pre" and snap["num"] not in posted]
    return entry


def timer_state(unit: str) -> dict[str, Any]:
    """One snapper timer with what it last did and what its service returned"""
    timer = systemctl_show(unit, TIMER_STATE_PROPS)
    service = systemctl_show(unit.removesuffix(".timer") + ".service", SNAPPER_SERVICE_PROPS)
    return {"unit": unit, "name": unit.removeprefix("snapper-").removesuffix(".timer"),
            "state": timer.get("UnitFileState", ""), "active": timer.get("ActiveState", ""),
            "last": timer.get("LastTriggerUSec", ""), "next": timer.get("NextElapseUSecRealtime", ""),
            "result": service.get("Result", ""), "exit": service.get("ExecMainStatus", ""),
            "started": service.get("ExecMainStartTimestamp", ""),
            "finished": service.get("ExecMainExitTimestamp", "")}


def snapper_timers(targets: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """The timers that fill and prune the snapshots, plus the backup one once snbk has a target"""
    units = [*SNAPPER_TIMERS, SNAPPER_BACKUP_TIMER] if targets else list(SNAPPER_TIMERS)
    return [timer_state(unit) for unit in units]


def timeline_configs() -> set[str]:
    """The configs the latest timeline run acted on, empty when the journal shows none

    An empty set means "unknown", not "none": a torn run or an unreadable journal
    must leave the timer alone as the only judge, so a genuinely broken timeline
    still warns instead of passing as switched off.
    """
    announced: set[str] = set()
    # newest first, so the walk ends as soon as it reaches the start of that run
    for entry in journal_entries(SNAPPER_TIMELINE_UNIT, lines=SNAPPER_TIMELINE_LOG_LINES,
                                 since_days=SNAPPER_TIMELINE_LOG_DAYS):
        message = entry.get("MESSAGE", "")
        if message.startswith(SNAPPER_TIMELINE_START_LINE):
            return announced
        if SNAPPER_TIMELINE_CONFIG_LINE in message:
            announced.add(message.split(SNAPPER_TIMELINE_CONFIG_LINE, 1)[1].split("'", 1)[0])
    return set()


def timeline_expected(data: Record, config: str) -> bool:
    """True when this config is meant to be holding timeline snapshots right now

    It takes both an armed hourly timer and the config being enrolled in it. A
    config the last run skipped has TIMELINE_CREATE off, so its missing timeline
    snapshot is the intent rather than a fault.
    """
    armed = next((timer["active"] == "active" for timer in data["timers"] if timer["name"] == "timeline"), False)
    if not armed:
        return False
    announced = data.get("timeline_configs") or set()
    return not announced or config in announced


def collect_snapper() -> Record:
    """Snapshot folders of every snapper config plus the timers, the grub entries and the snbk targets"""
    ok, output = run(SNAPPER_CONFIGS)
    targets, backup_config_errors = snbk_targets()
    configs = parse_snapper_configs(output) if ok else {}
    return {
        "available": ok,
        "configs": [snapshot_entry(name, subvolume) for name, subvolume in sorted(configs.items())],
        "timers": snapper_timers(targets),
        "timeline_configs": timeline_configs() if ok else set(),
        "grub": grub_entries(),
        "targets": targets,
        "backup_config_errors": backup_config_errors,
    }


def grub_entries() -> dict[str, Any]:
    """How many snapshots the generated grub file can boot and when it was written"""
    try:
        text = SNAPPER_GRUB_FILE.read_text()
        written = datetime.fromtimestamp(SNAPPER_GRUB_FILE.stat().st_mtime)
    except OSError:
        return {"count": -1, "written": ""}
    return {"count": len(set(re.findall(GRUB_SNAPSHOT_PATTERN, text))), "written": written.isoformat(sep=" ")}


def collect_zombies() -> Record:
    """Zombie processes with their pid name and parent"""
    found: list[dict[str, str]] = []
    for process in psutil.process_iter(["pid", "name", "status", "ppid"]):
        info = process.info
        if info["status"] != psutil.STATUS_ZOMBIE:
            continue
        try:
            parent = psutil.Process(info["ppid"]).name() or "?"
        except psutil.Error:
            parent = "?"
        found.append({"pid": str(info["pid"]), "name": info["name"] or "?",
                      "ppid": str(info["ppid"]), "parent": parent})
    return found


def collect_logs(unit: str, user: bool) -> list[str]:
    """The last journal lines of one unit and failures come back as lines not exceptions"""
    command = ["journalctl", *(("--user",) if user else ()), "-u", unit,
               "-n", str(LOG_TAIL_LINES), "--no-pager"]
    ok, output = run(command)
    lines = output.splitlines()
    if ok:
        return lines or [f"no journal lines for {unit}"]
    return lines or [f"journalctl failed for {unit}"]


def system_rows(data: Record) -> list[Row]:
    """One line saying running is fine degraded is crit and anything else warns"""
    state = data["state"]
    if not data["available"] and state == "unknown":
        return [("SYSTEM", "unavailable", STATUS_WARN)]
    status: Status = STATUS_OK if state == SYSTEM_RUNNING else STATUS_CRIT if state == SYSTEM_DEGRADED else STATUS_WARN
    return [("SYSTEM", state, status)]


def units_rows(data: Record, label: str) -> list[Row]:
    """The failed count and their names as capped indented lines"""
    if data is None:
        return [(label, "unavailable", STATUS_WARN)]
    failed = [unit for unit in data if unit[2] == "failed"]
    rows: list[Row] = [(label, f"{len(failed)} failed", STATUS_OK if not failed else STATUS_CRIT)]
    rows += [
        ("", shorten(f"{uid}  {desc}".strip(), DETAIL_MAX_LENGTH), "")
        for uid, _, _, _, desc in failed[:FAILED_LIST_MAX]
    ]
    if len(failed) > FAILED_LIST_MAX:
        rows.append(("", f"... {len(failed) - FAILED_LIST_MAX} more", ""))
    return rows


def services_rows(data: Record) -> list[Row]:
    """The critical services count and each one that is down since dead services can hide from the failed list"""
    if not CRITICAL_SERVICES:
        return []
    if data is None:
        return [("SERVICES", "unavailable", STATUS_WARN)]
    down = [service for service in data if service["ActiveState"] != "active"]
    rows: list[Row] = [
        ("SERVICES", f"{len(data) - len(down)}/{len(data)} active", STATUS_OK if not down else STATUS_CRIT)
    ]
    rows += [
        ("", shorten(f"{service['Name']}.service: {service['ActiveState']}", DETAIL_MAX_LENGTH), "")
        for service in down
    ]
    return rows


def jobs_rows(data: Record) -> list[Row]:
    """The pending count with a line per job because a stuck queue means a stuck unit"""
    if data is None:
        return [("JOBS", "unavailable", STATUS_WARN)]
    rows: list[Row] = [("JOBS", f"{len(data)} pending", STATUS_OK if not data else STATUS_WARN)]
    rows += [
        ("", shorten(f"{columns[1]} {columns[3]}" if len(columns) > 3 else raw, DETAIL_MAX_LENGTH), "")
        for raw, columns in data[:FAILED_LIST_MAX]
    ]
    return rows


def clock_rows(data: Record) -> list[Row]:
    """NTP synchronized status since every timestamp here trusts the clock"""
    value = (data or {}).get("NTPSynchronized", "")
    if value == "yes":
        return [("CLOCK", "NTP synchronized", STATUS_OK)]
    if value == "no":
        return [("CLOCK", "NTP desynchronized", STATUS_WARN)]
    return [("CLOCK", "unavailable", STATUS_WARN)]


def scrub_failure(info: dict[str, Any]) -> str:
    """What the last executed run got wrong as text or empty when it ended clean"""
    result = info["result"]
    if result and result != "success":
        return f"result={result} exit={info['exit']}"
    if info["exit"] and info["exit"] != "0":
        return f"exit={info['exit']}"
    return ""


def scrub_skipped(info: dict[str, Any]) -> bool:
    """True when the last thing the service did was skip because its filesystem was not mounted"""
    skipped = parse_timestamp(info["skipped"])
    if skipped is None:
        return False
    ran = parse_timestamp(info["finished"] or info["started"])
    return ran is None or skipped >= ran


def scrub_stale(info: dict[str, Any], age_days: int) -> bool:
    """Whether a scrub has passed the weekly window and no future run is armed"""
    if age_days <= SCRUB_STALE_DAYS:
        return False
    if age_days > SCRUB_STALE_DAYS + SCRUB_STALE_GRACE_DAYS:
        return True
    next_time = parse_timestamp(info["next"])
    return next_time is None or next_time <= datetime.now()


def scrub_staleness(info: dict[str, Any], age_days: int) -> Status:
    """Warn after the weekly window, then raise to critical after the grace period"""
    if age_days > SCRUB_STALE_DAYS + SCRUB_STALE_GRACE_DAYS:
        return STATUS_CRIT
    return STATUS_WARN if scrub_stale(info, age_days) else ""


def scrub_judge(info: dict[str, Any]) -> Row:
    """Verdict of one scrub where a running or clean pass is ok bad counts are crit and a cut or late one warns"""
    label = f"SCRUB {info['mount']}"
    failed = scrub_failure(info)
    if info["active"] in SCRUB_RUNNING:
        took = scrub_duration(info)
        return (label, f"running now  {took} elapsed" if took else "running now", STATUS_OK)
    if scrub_skipped(info):
        age = timestamp_age(info["skipped"])
        detail = f"skipped {age[1] if age else 'recently'}  filesystem not mounted"
        return (label, f"{detail}  {failed}" if failed else detail, STATUS_CRIT if failed else STATUS_WARN)
    if not info["started"] and not info["finished"]:
        # only a run the service, the cache or the journal remembers counts,
        # a timer that fired alone proves nothing as the service may have skipped
        fired = timestamp_age(info["last"])
        note = f"no recorded run  timer fired {fired[1]}" if fired else "no recorded run"
        return (label, shorten(note, DETAIL_MAX_LENGTH), STATUS_WARN)
    age = timestamp_age(info["last"])
    detail = f"ran {age[1]}" if age else "never ran"
    took = scrub_duration(info)
    if took:
        detail += f"  took {took}"
    if info["remembered"]:
        detail += "  remembered"
    report = info["report"]
    interrupted = info["status"] in SCRUB_INTERRUPTED
    if info["errors"] or (failed and not interrupted):
        note = info["errors"] if info["errors"] else failed
        return (label, shorten(f"{detail}  {note}", DETAIL_MAX_LENGTH), STATUS_CRIT)
    if interrupted:
        return (label, shorten(f"{detail}  {report}", DETAIL_MAX_LENGTH), STATUS_WARN)
    if not info["timer"]:
        return (label, f"{detail}  no scrub timer", STATUS_WARN)
    if info["state"] != "enabled":
        return (label, f"{detail}  timer not enabled", STATUS_WARN)
    if age is None:
        return (label, "never scrubbed", STATUS_WARN)
    stale = scrub_staleness(info, age[0])
    if stale:
        return (label, f"{detail}  stale", stale)
    outcome = report if report else "result=success"
    return (label, shorten(f"{detail}  {outcome}", DETAIL_MAX_LENGTH), STATUS_OK)


def scrub_rows(data: Record) -> list[Row]:
    """Scrub status per mounted filesystem with orphan timers listed harmlessly"""
    rows: list[Row] = []
    for info in data:
        if info["mount"] is None:
            age = timestamp_age(info["last"])
            ran = age[1] if age else "never"
            rows.append((f"SCRUB ({info['instance']})", f"not mounted, ran {ran}", ""))
        else:
            rows.append(scrub_judge(info))
    if not rows:
        rows.append(("SCRUB", "no btrfs filesystems", ""))
    return rows


def disk_usage(disk: dict[str, Any]) -> tuple[float, Status]:
    """Percent used and its threshold status"""
    free_percent = disk["free"] / disk["total"] * 100
    if free_percent < DISK_FREE_CRIT_PERCENT:
        status: Status = STATUS_CRIT
    elif free_percent < DISK_FREE_WARN_PERCENT:
        status = STATUS_WARN
    else:
        status = STATUS_OK
    return 100 - free_percent, status


def disk_rows(data: Record) -> list[Row]:
    """Usage per filesystem plus the read only root canary that only appears after a filesystem error"""
    disks, root_options = data
    rows: list[Row] = []
    for disk in disks:
        if disk["total"] < 0:
            rows.append((f"DISK {disk['mount']}", "unavailable", STATUS_WARN))
            continue
        if disk["total"] <= 0:
            continue
        used_percent, status = disk_usage(disk)
        rows.append((
            f"DISK {disk['mount']}",
            f"{used_percent:.0f}% used ({disk['free'] / GIBIB:.0f} GiB free)",
            status,
        ))
    options = root_options.split(",")
    if "ro" in options and "rw" not in options:
        rows.append(("ROOTFS", "mounted read-only", STATUS_CRIT))
    return rows


def device_counters(counters: dict[str, int]) -> str:
    """The five cumulative btrfs counters of one device as one compact text"""
    return " ".join(f"{BTRFS_COUNTER_LABELS[name]}={counters.get(name, 0)}" for name in BTRFS_COUNTERS)


def device_judge(
    device: str, counters: dict[str, int], changed: datetime | None, reason: str = ""
) -> Row:
    """Verdict one device, separating fresh errors from a counter reset or an old baseline"""
    text = device_counters(counters)
    label = f"DEVICE {device}"
    if sum(counters.values()) == 0:
        return (label, "no io errors", STATUS_OK)
    if reason == "reset":
        return (label, shorten(f"{text}  counter reset; baseline rebuilt", DETAIL_MAX_LENGTH), STATUS_WARN)
    if changed is None:
        return (label, shorten(f"{text}  first seen", DETAIL_MAX_LENGTH), STATUS_WARN)
    age = (datetime.now() - changed).total_seconds()
    if age < BTRFS_ALERT_HOURS * 3600:
        when = "just now" if age < 60 else f"{age_text(age)} ago"
        return (label, shorten(f"{text}  moved {when}", DETAIL_MAX_LENGTH), STATUS_CRIT)
    return (label, shorten(f"{text}  since {changed:%d %b}", DETAIL_MAX_LENGTH), STATUS_WARN)


def device_rows(data: Record) -> list[Row]:
    """One line per block device then the files the kernel caught holding unreadable blocks"""
    stats = data["stats"]
    changed, reasons, damaged = data["changed"], data.get("reasons", {}), data["damaged"]
    rows: list[Row] = []
    for device, counters in sorted(stats.items()):
        rows.append(device_judge(device, counters, changed.get(device), reasons.get(device, "")))
        entry = damaged.get(device.split("/")[-1], {})
        blocks = entry.get("files", [])
        if not blocks:
            continue
        logged = f", last {timestamp_age(entry['logged'].isoformat(sep=' '))[1]}" if entry.get("logged") else ""
        files = f"{len(blocks)} {'file' if len(blocks) == 1 else 'files'}"
        rows.append(("", f"{files} with unreadable blocks{logged}", ""))
        for block in blocks[:FAILED_LIST_MAX]:
            name = block["path"] or f"inode {block['inode']}"
            count = len(block["offsets"])
            rows.append(("", f"{shorten_tail(name, DETAIL_MAX_LENGTH - 20)}  "
                             f"{count} {'block' if count == 1 else 'blocks'}", ""))
        if len(blocks) > FAILED_LIST_MAX:
            rows.append(("", f"... {len(blocks) - FAILED_LIST_MAX} more", ""))
    for mount in data.get("failures", []):
        rows.append((BTRFS_DEVICE_LABEL, f"stats unavailable for {mount}", STATUS_WARN))
    if not rows:
        detail = "stats unavailable" if not data.get("complete", True) else "no btrfs devices"
        rows.append((BTRFS_DEVICE_LABEL, detail, STATUS_WARN if not data.get("complete", True) else ""))
    return rows


def btrfs_space_rows(data: Record) -> list[Row]:
    """Metadata pressure estimate per Btrfs filesystem, including room for new metadata chunks"""
    rows: list[Row] = []
    for space in data["spaces"]:
        headroom = space["headroom"]
        status = (
            STATUS_CRIT if headroom < BTRFS_METADATA_CRIT_HEADROOM
            else STATUS_WARN if headroom < BTRFS_METADATA_WARN_HEADROOM
            else STATUS_OK
        )
        detail = (
            f"metadata {space['used_percent']:.0f}% used "
            f"({headroom / GIBIB:.1f} GiB estimated headroom; "
            f"{space['unallocated'] / GIBIB:.0f} GiB unallocated)"
        )
        rows.append((f"BTRFS SPACE {space['mount']}", shorten(detail, DETAIL_MAX_LENGTH), status))
    rows.extend(
        (("BTRFS SPACE", f"metadata stats unavailable for {mount}", STATUS_WARN) for mount in data["failures"])
    )
    if not rows:
        rows.append(("BTRFS SPACE", "no Btrfs filesystems", ""))
    return rows


def hardware_rows(data: Record) -> list[Row]:
    """Drive temperatures and recent SMART/kernel hardware warnings"""
    rows: list[Row] = []
    smartd = data.get("smartd", {})
    smartd_active = smartd.get("ActiveState") == "active"
    rows.append((
        "SMARTD",
        "monitoring active" if smartd_active else f"monitoring {smartd.get('ActiveState', 'unavailable')}",
        STATUS_OK if smartd_active else STATUS_WARN,
    ))
    for disk in data.get("devices", []):
        model = disk.get("model", "").strip()
        name = f"SMART {disk['device']}"
        if model:
            name += f" ({model})"
        temperature = disk.get("temperature")
        if temperature is None:
            detail = "temperature unavailable"
            status = ""
        elif (disk.get("temperature_source") == "smartd"
              and stamp_hours(disk.get("temperature_time", "")) > SMARTD_TEMP_STALE_HOURS):
            age = recent_age(disk.get("temperature_time", ""))
            detail = f"last logged {temperature}°C {age} ago"
            status = ""
        else:
            source = disk.get("temperature_source", "")
            detail = f"{temperature}°C"
            if source:
                detail += f" ({source})"
            if disk.get("self_test"):
                detail += f"  self-test {disk['self_test']}"
            status = disk.get("status", "")
        rows.append((name, shorten(detail, DETAIL_MAX_LENGTH), status))
    rows.append(("SMART detail", "wear/media counters require privileged access", ""))
    events = data.get("events", [])
    for event in events[:FAILED_LIST_MAX]:
        status = event["status"]
        if status == STATUS_CRIT and event["age_hours"] > SMART_ALERT_HOURS:
            status = STATUS_WARN
        age = recent_age(event["time"])
        detail = f"{event['device']}  {event['kind']}  {age} ago  {event['message']}"
        rows.append(("HARDWARE event", shorten(detail, DETAIL_MAX_LENGTH), status))
    if not events:
        rows.append(("HARDWARE events", f"none in {HARDWARE_JOURNAL_DAYS}d", STATUS_OK))
    if len(events) > FAILED_LIST_MAX:
        rows.append(("", f"... {len(events) - FAILED_LIST_MAX} more", ""))
    return rows


def snapshot_stats(entry: dict[str, Any]) -> dict[str, Any]:
    """What one config folder adds up to as counts dates and leaks"""
    snaps = entry["snapshots"]
    cleanups: dict[str, int] = {}
    for snap in snaps:
        name = snap["cleanup"] or "none"
        cleanups[name] = cleanups.get(name, 0) + 1
    timeline = [snap["date"] for snap in snaps if snap["cleanup"] in SNAPPER_TIMELINE_CLEANUPS]
    return {"count": len(snaps), "newest": max((snap["date"] for snap in snaps), default=""),
            "oldest": min((snap["date"] for snap in snaps), default=""),
            "timeline": max(timeline, default=""), "cleanups": cleanups,
            "types": {kind: sum(1 for snap in snaps if snap["type"] == kind)
                      for kind in ("single", "pre", "post")}}


def snapshot_judge(entry: dict[str, Any], armed: bool) -> Row:
    """Verdict of one snapper config that crits on missing snapshots and warns on stalls leaks and blind spots

    armed says whether timeline snapshots are expected here at all; when they are
    not, their absence is reported as the chosen setup instead of a problem.
    """
    label = f"SNAPPER {entry['config']}"
    if entry["sealed"]:
        note = f"snapshots sealed  {entry['folder']} needs group read"
        return (label, shorten(note, DETAIL_MAX_LENGTH), STATUS_WARN if SNAPPER_SEAL_WARN else "")
    stats = snapshot_stats(entry)
    if not stats["count"]:
        return (label, f"no snapshot in {entry['folder']}", STATUS_CRIT)
    text = f"{stats['count']} snaps  last {recent_age(stats['newest'])}"
    if not stats["timeline"]:
        note = "no timeline snap" if armed else "timeline off"
        return (label, f"{text}  {note}", STATUS_WARN if armed else STATUS_OK)
    text += f"  timeline {recent_age(stats['timeline'])}"
    if entry["leaked"]:
        return (label, shorten(f"{text}  {len(entry['leaked'])} leaked pre", DETAIL_MAX_LENGTH), STATUS_WARN)
    if entry["broken"]:
        return (label, shorten(f"{text}  {entry['broken']} info unreadable", DETAIL_MAX_LENGTH), STATUS_WARN)
    hours = stamp_hours(stats["timeline"])
    if hours > SNAPPER_DEAD_HOURS:
        return (label, shorten(f"{text}  stalled", DETAIL_MAX_LENGTH), STATUS_CRIT)
    if hours > SNAPPER_STALE_HOURS:
        return (label, shorten(f"{text}  late", DETAIL_MAX_LENGTH), STATUS_WARN)
    return (label, shorten(text, DETAIL_MAX_LENGTH), STATUS_OK)


def snapper_timer_row(timers: list[dict[str, Any]]) -> Row:
    """Verdict of the timers that take and prune the snapshots, the backup one has its own line"""
    shown = [timer for timer in timers if timer["name"] != "backup"]
    text = "  ".join(f"{timer['name']} {recent_age(timer['last'])}" for timer in shown)
    failed = [timer["name"] for timer in shown if timer["result"] not in ("", "success")]
    dead = [timer["name"] for timer in shown if timer["state"] != "enabled" or timer["active"] != "active"]
    if failed:
        return ("SNAPPER timers", shorten(f"{text}  failed {','.join(failed)}", DETAIL_MAX_LENGTH), STATUS_CRIT)
    if dead:
        return ("SNAPPER timers", shorten(f"{text}  off {','.join(dead)}", DETAIL_MAX_LENGTH), STATUS_WARN)
    return ("SNAPPER timers", shorten(text, DETAIL_MAX_LENGTH), STATUS_OK)


def mount_for_path(path: Path) -> Any:
    """The longest mounted filesystem containing a path or None when it is not mounted"""
    target = str(path.resolve())
    mounted = []
    for part in psutil.disk_partitions(all=True):
        mountpoint = str(Path(part.mountpoint).resolve())
        if mountpoint == "/" or target == mountpoint or target.startswith(mountpoint + "/"):
            mounted.append(part)
    return max(mounted, key=lambda part: len(part.mountpoint), default=None)


def same_block_device(left: Any, right: Any) -> bool:
    """Compare mounted source devices by resolved path and block-device identity"""
    if not left or not right:
        return False
    left_path, right_path = Path(left.device), Path(right.device)
    if left_path.resolve() == right_path.resolve():
        return True
    try:
        return left_path.stat().st_rdev == right_path.stat().st_rdev
    except OSError:
        return False


def snapper_backup_row(configs: list[dict[str, Any]], targets: dict[str, list[dict[str, Any]]],
                       timers: list[dict[str, Any]], config_errors: list[str] | None = None) -> Row:
    """Verdict of the snbk targets since snapshots on the same disk are not a backup"""
    label = "SNAPPER backup"
    backup = next((timer for timer in timers if timer["name"] == "backup"), None)
    armed = bool(backup and backup["state"] == "enabled" and backup["active"] == "active")
    if config_errors:
        names = ",".join(config_errors[:FAILED_LIST_MAX])
        return (label, shorten(f"invalid backup config {names}", DETAIL_MAX_LENGTH), STATUS_WARN)
    known = {entry["config"] for entry in configs}
    orphan = sorted(set(targets) - known)
    if not targets:
        note = f"local snapshots only  {len(configs)} configs"
        return (label, shorten(note, DETAIL_MAX_LENGTH), STATUS_WARN if SNAPPER_REQUIRE_BACKUP else "")
    text = "  ".join(f"{name} {targets[name][0].get('target-mode', '?')}"
                     f"{' auto' if any(t.get('automatic') for t in targets[name]) else ' manual'}"
                     for name in sorted(targets))
    if orphan:
        return (label, shorten(f"{text}  no config {','.join(orphan)}", DETAIL_MAX_LENGTH), STATUS_WARN)
    by_name = {entry["config"]: entry for entry in configs}
    automatic = [target for found in targets.values() for target in found if target.get("automatic") is True]
    for name, found in targets.items():
        entry = by_name.get(name)
        for target in found:
            mode = target.get("target-mode")
            if mode not in ("local", "ssh-push"):
                return (label, shorten(f"{text}  invalid mode for {name}", DETAIL_MAX_LENGTH), STATUS_WARN)
            automatic_value = target.get("automatic")
            if automatic_value is not None and not isinstance(automatic_value, bool):
                return (label, shorten(f"{text}  invalid automatic flag for {name}", DETAIL_MAX_LENGTH), STATUS_WARN)
            if not target.get("source-path") or not target.get("target-path"):
                return (label, shorten(f"{text}  source/target path missing for {name}", DETAIL_MAX_LENGTH),
                        STATUS_WARN)
            if entry and target.get("source-path") and Path(str(target["source-path"])).resolve() != Path(
                entry["subvolume"]
            ).resolve():
                return (label, shorten(f"{text}  source path mismatch for {name}", DETAIL_MAX_LENGTH), STATUS_WARN)
            if mode != "local":
                if not target.get("ssh-host"):
                    return (label, shorten(f"{text}  ssh host missing for {name}", DETAIL_MAX_LENGTH), STATUS_WARN)
                continue
            target_path = Path(str(target.get("target-path") or ""))
            source_path = Path(entry["subvolume"]) if entry else Path(str(target.get("source-path") or ""))
            try:
                target_stat = target_path.stat()
                source_device = source_path.stat().st_dev
            except OSError:
                return (label, shorten(f"{text}  local target unavailable for {name}", DETAIL_MAX_LENGTH), STATUS_WARN)
            target_mount = mount_for_path(target_path)
            if target_mount is None or target_mount.fstype != "btrfs":
                return (label, shorten(f"{text}  {name} target is not mounted Btrfs", DETAIL_MAX_LENGTH),
                        STATUS_WARN)
            source_mount = mount_for_path(source_path)
            if (target_stat.st_dev == source_device
                    or same_block_device(source_mount, target_mount)):
                return (label, shorten(f"{text}  {name} target shares source storage", DETAIL_MAX_LENGTH),
                        STATUS_WARN)
    if automatic and not armed:
        return (label, shorten(f"{text}  backup timer off", DETAIL_MAX_LENGTH), STATUS_WARN)
    if automatic:
        backup = next((timer for timer in timers if timer["name"] == "backup"), {})
        if backup.get("result") not in ("", "success") or backup.get("exit") not in ("", "0"):
            return (label, shorten(f"{text}  last backup failed ({backup['result']})", DETAIL_MAX_LENGTH),
                    STATUS_CRIT)
        if not backup.get("finished"):
            return (label, shorten(f"{text}  no successful backup recorded", DETAIL_MAX_LENGTH), STATUS_WARN)
        if stamp_hours(backup["finished"]) > SNAPPER_BACKUP_STALE_HOURS:
            return (label, shorten(f"{text}  last backup {recent_age(backup['finished'])} ago", DETAIL_MAX_LENGTH),
                    STATUS_WARN)
    else:
        return (label, shorten(f"{text}  manual; last transfer not monitored", DETAIL_MAX_LENGTH), "")
    return (label, shorten(text, DETAIL_MAX_LENGTH), STATUS_OK)


def snapper_boot_row(grub: dict[str, Any], count: int) -> Row:
    """Verdict of the grub entries that make a snapshot bootable for a rollback"""
    label = "SNAPPER boot"
    if grub["count"] < 0:
        return (label, "grub snapshot list unreadable", "")
    if count and not grub["count"]:
        return (label, "no snapshot boot entry", STATUS_CRIT)
    text = f"{grub['count']} boot entries"
    written = recent_age(grub["written"])
    if grub["written"]:
        text += f"  list written {written} ago"
    if stamp_hours(grub["written"]) > SNAPPER_GRUB_STALE_HOURS:
        return (label, shorten(f"{text}  stale", DETAIL_MAX_LENGTH), STATUS_WARN)
    return (label, shorten(text, DETAIL_MAX_LENGTH), STATUS_OK if grub["count"] else "")


def snapshot_rows(data: Record) -> list[Row]:
    """One line per snapper config then the timers the backup target and the boot entries"""
    if not data.get("available", True):
        return [("SNAPPER", "snapper list-configs unavailable", STATUS_WARN)]
    configs = data["configs"]
    if not configs:
        return [("SNAPPER", "no snapper configs", "")]
    rows: list[Row] = []
    for entry in configs:
        rows.append(snapshot_judge(entry, timeline_expected(data, entry["config"])))
        if entry["leaked"]:
            numbers = ",".join(entry["leaked"][:FAILED_LIST_MAX])
            rows.append(("", shorten(f"leaked pre snapshots {numbers}", DETAIL_MAX_LENGTH), ""))
    rows.append(snapper_timer_row(data["timers"]))
    rows.append(snapper_backup_row(
        configs, data["targets"], data["timers"], data.get("backup_config_errors", [])
    ))
    rows.append(snapper_boot_row(data["grub"], sum(len(entry["snapshots"]) for entry in configs)))
    return rows


def zombie_rows(data: Record) -> list[Row]:
    """Zombie count that stays quiet at first then warns and finally crits with a few names"""
    count = len(data)
    if count == 0:
        return [("ZOMBIES", "none", STATUS_OK)]
    status: Status = (
        STATUS_CRIT if count >= ZOMBIE_CRIT_COUNT
        else STATUS_WARN if count >= ZOMBIE_WARN_COUNT else ""
    )
    rows: list[Row] = [("ZOMBIES", f"{count} defunct", status)]
    rows += [
        ("", shorten(f"{zombie['pid']} ({zombie['name']})", DETAIL_MAX_LENGTH), "")
        for zombie in data[:ZOMBIE_SAMPLE_MAX]
    ]
    return rows


def safe_rows(section: Section) -> list[Row]:
    """One section can never break the module since any crash becomes one warn row"""
    try:
        return section.rows(section.collect())
    except Exception as exc:  # last resort fallback so the module never breaks
        return [("CHECK", shorten(f"error: {exc}", DETAIL_MAX_LENGTH), STATUS_WARN)]


SECTIONS: Final[list[Section]] = [
    Section("SYSTEM", collect_system, system_rows),
    Section("UNITS", lambda: collect_units(()), lambda data: units_rows(data, "UNITS")),
    Section("USER UNITS", lambda: collect_units(("--user",)), lambda data: units_rows(data, "USER UNITS")),
    Section("SERVICES", collect_services, services_rows),
    Section("JOBS", collect_jobs, jobs_rows),
    Section("CLOCK", collect_clock, clock_rows),
    Section("SCRUB", collect_scrubs, scrub_rows),
    Section("DISK", collect_disks, disk_rows),
    Section("BTRFS SPACE", collect_btrfs_space, btrfs_space_rows),
    Section("DEVICES", collect_devices, device_rows),
    Section("HARDWARE", collect_hardware, hardware_rows),
    Section("SNAPPER", collect_snapper, snapshot_rows),
    Section("ZOMBIES", collect_zombies, zombie_rows),
]
