"""Package updates fetched and cached on disk plus the interactive updater all in stdlib only"""

import json
import fcntl
import os
import shutil
import subprocess
import sys
import termios
import tty
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from const import (
    AUR_HELPERS,
    Record,
    UPDATE_SOURCES,
    UPDATE_TIMEOUT_SECONDS,
    UPDATES_ATTEMPT_FILE,
    UPDATES_CACHE_FILE,
    UPDATES_CACHE_SECONDS,
    UPDATES_LOCK_FILE,
    UPDATES_MIN_INTERVAL_SECONDS,
)
from util import parse_timestamp, read_text, run, run_detail


def parse_updates(manager: str, output: str) -> list[dict[str, str]]:
    """Parse the old versus new version lines into update records"""
    records: list[dict[str, str]] = []
    for line in output.splitlines():
        old_part, arrow, new_part = line.partition(" -> ")
        parts = old_part.split()
        if not arrow or len(parts) < 2:
            continue
        records.append({"manager": manager, "package": parts[0], "from": parts[-1], "to": new_part.strip()})
    return records


def _description_map(flags: str, names: Sequence[str]) -> dict[str, str]:
    """Grab Name and Description from one batched local pacman query leaving empty when it fails"""
    if not names:
        return {}
    ok, output = run(["pacman", flags, *names])
    if not ok:
        return {}
    descs: dict[str, str] = {}
    name = field = ""
    for line in output.splitlines():
        if line[:1].isspace():
            if field == "Description" and name:
                descs[name] = (descs[name] + " " + line.strip()).strip()
            continue
        key, sep, value = line.partition(":")
        if not sep:
            continue
        field = key.strip()
        if field == "Name":
            name = value.strip()
        elif field == "Description":
            descs[name] = value.strip()
    return descs


def attach_descriptions(records: list[dict[str, str]]) -> None:
    """Fill every record with what its package is for using only local databases"""
    pacman = sorted({r["package"] for r in records if r["manager"] == "PACMAN"})
    aur = sorted({r["package"] for r in records if r["manager"] == "AUR"})
    descs = _description_map("-Si", pacman) | _description_map("-Qi", aur)
    for record in records:
        record["desc"] = descs.get(record["package"], "")


def source_succeeded(manager: str, command: Sequence[str], code: int | None, out: str, err: str) -> bool:
    """Tell a query that found nothing from a query that could not run"""
    if code is None:
        return False
    if code == 0:
        return True
    # pacman-contrib's checkupdates exits 2 specifically when its successful
    # query found no updates.
    if manager == "PACMAN" and command[0] == "checkupdates" and code == 2:
        return True
    # yay and paru inherit pacman -Qu's exit 1 for "nothing to upgrade". A real
    # failure (rate limit, no network, broken helper) always says why, so only a
    # silent exit 1 counts as an up-to-date answer.
    if command[0] in AUR_HELPERS and code == 1 and not out and not err:
        return True
    return False


def collect_updates() -> Record:
    """Pending updates with the fetch time while dead sources are listed as missing"""
    records: list[dict[str, str]] = []
    missing: list[str] = []
    for manager, command in UPDATE_SOURCES:
        code, output, errors = run_detail(command, UPDATE_TIMEOUT_SECONDS)
        if source_succeeded(manager, command, code, output, errors):
            records.extend(parse_updates(manager, output))
        else:
            missing.append(manager)
    if records:
        attach_descriptions(records)
    return {"records": records, "missing": missing, "checked": datetime.now(), "cached": False, "stale": False}


def load_updates_cache() -> Record:
    """The cached update picture or None when the file is broken or absent"""
    try:
        raw = json.loads(read_text(str(UPDATES_CACHE_FILE)))
        return {
            "records": raw["records"],
            "missing": raw.get("missing", []),
            "checked": datetime.fromisoformat(raw["checked"]),
            "cached": True,
            "stale": False,
        }
    except (OSError, ValueError, KeyError, TypeError):
        return None


def save_updates_cache(data: Record) -> None:
    """Cache written through a temp file rename so readers never see a half write"""
    try:
        UPDATES_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = UPDATES_CACHE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps({
            "records": data["records"], "missing": data["missing"],
            "checked": data["checked"].isoformat(),
        }))
        os.replace(tmp, UPDATES_CACHE_FILE)
    except OSError:
        pass


def load_update_attempt() -> dict[str, Any]:
    """The last source-check attempt, including failures that must still count toward rate limits"""
    try:
        raw = json.loads(read_text(str(UPDATES_ATTEMPT_FILE)))
        attempted = parse_timestamp(raw.get("attempted", ""))
        if attempted is None:
            return {}
        return {
            "attempted": attempted,
            "missing": [name for name in raw.get("missing", []) if isinstance(name, str)],
            "state": raw.get("state", ""),
        }
    except (ValueError, TypeError, AttributeError):
        return {}


def save_update_attempt(attempted: datetime, missing: list[str], state: str) -> bool:
    """Atomically persist an attempt before starting external queries"""
    try:
        UPDATES_ATTEMPT_FILE.parent.mkdir(parents=True, exist_ok=True)
        temporary = UPDATES_ATTEMPT_FILE.with_suffix(".tmp")
        temporary.write_text(json.dumps({
            "attempted": attempted.isoformat(sep=" "),
            "missing": missing,
            "state": state,
        }))
        os.replace(temporary, UPDATES_ATTEMPT_FILE)
        return True
    except OSError:
        return False


def cached_updates(
    cached: Record,
    attempt: dict[str, Any],
    *,
    rate_limited: bool = False,
    checking: bool = False,
    limiter_error: bool = False,
) -> Record:
    """The last usable result enriched with the current attempt and retry information"""
    now = datetime.now()
    attempted = attempt.get("attempted") or (cached["checked"] if cached else None)
    missing = attempt.get("missing", cached["missing"] if cached else list(UPDATE_SOURCES))
    if cached is not None:
        result = dict(cached)
    else:
        result = {
            "records": [],
            "missing": list(UPDATE_SOURCES),
            "checked": attempted or now,
            "cached": False,
        }
    result["missing"] = missing
    # A complete cache younger than the refresh floor is the best picture that
    # exists: the hourly limiter forbids a new query, so it counts as current.
    # Only missing sources, no cache at all, or data older than the floor are
    # genuinely uncertain.
    tolerance = max(UPDATES_CACHE_SECONDS, float(UPDATES_MIN_INTERVAL_SECONDS))
    result["stale"] = bool(missing) or cached is None or (
        now - cached["checked"]
    ).total_seconds() >= tolerance
    result["attempted"] = attempted
    result["attempt_state"] = attempt.get("state", "")
    result["rate_limited"] = rate_limited
    result["checking"] = checking
    result["limiter_error"] = limiter_error
    result["retry_after_seconds"] = (
        max(0.0, UPDATES_MIN_INTERVAL_SECONDS - (now - attempted).total_seconds())
        if attempted else 0.0
    )
    return result


def freshen_updates(force: bool = False) -> Record:
    """Automatic refreshes run at most hourly; force is a human asking, so it queries now

    The hourly floor exists to stay well inside the AUR request budget for the
    unattended bar poll and the dashboard's background refetch. A person pressing
    the recheck key is not a poll: it happens rarely and they are waiting for an
    answer, so force skips the floor. The lock still applies, so a forced check
    never runs beside another one, and the attempt is still recorded: a manual
    check pushes the next automatic one a full hour out.
    """
    cached = load_updates_cache()
    attempt = load_update_attempt()
    if (not force and cached is not None
            and (datetime.now() - cached["checked"]).total_seconds() < UPDATES_CACHE_SECONDS):
        attempted = attempt.get("attempted")
        state = attempt.get("state")
        if attempted and attempted > cached["checked"] and state in ("failed", "interrupted"):
            rate_limited = (datetime.now() - attempted).total_seconds() < UPDATES_MIN_INTERVAL_SECONDS
            return cached_updates(cached, attempt, rate_limited=rate_limited)
        if state != "running":
            return cached

    try:
        UPDATES_LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
        lock = UPDATES_LOCK_FILE.open("a")
    except OSError:
        return cached_updates(cached, {}, limiter_error=True)

    try:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return cached_updates(cached, load_update_attempt(), checking=True)
        except OSError:
            return cached_updates(cached, load_update_attempt(), limiter_error=True)

        cached = load_updates_cache()
        attempt = load_update_attempt()
        if (not force and cached is not None
                and (datetime.now() - cached["checked"]).total_seconds() < UPDATES_CACHE_SECONDS):
            attempted = attempt.get("attempted")
            state = attempt.get("state")
            if attempted and attempted > cached["checked"] and state in ("failed", "interrupted"):
                rate_limited = (datetime.now() - attempted).total_seconds() < UPDATES_MIN_INTERVAL_SECONDS
                return cached_updates(cached, attempt, rate_limited=rate_limited)
            if state != "running":
                return cached

        last_attempt = attempt.get("attempted") or (cached["checked"] if cached else None)
        if not force and last_attempt:
            elapsed = (datetime.now() - last_attempt).total_seconds()
            if elapsed < UPDATES_MIN_INTERVAL_SECONDS:
                # The lock is ours, so a persisted "running" attempt is orphaned:
                # its process died before recording a result. Count it toward the
                # hourly limit, but don't claim that either source is currently down.
                if attempt.get("state") == "running":
                    attempt = {
                        "attempted": last_attempt,
                        "missing": [name for name, _ in UPDATE_SOURCES],
                        "state": "interrupted",
                    }
                    save_update_attempt(last_attempt, attempt["missing"], "interrupted")
                return cached_updates(
                    cached,
                    attempt or {"attempted": last_attempt, "missing": cached["missing"] if cached else []},
                    rate_limited=True,
                )

        started = datetime.now()
        if not save_update_attempt(started, [name for name, _ in UPDATE_SOURCES],
                                  "running"):
            return cached_updates(cached, attempt, limiter_error=True)

        updates = collect_updates()
        finished = datetime.now()
        if len(updates["missing"]) == len(UPDATE_SOURCES):
            state = "failed"
        elif updates["missing"]:
            state = "partial"
        else:
            state = "success"
        save_update_attempt(finished, updates["missing"], state)
        updates.update({
            "attempted": finished,
            "rate_limited": False,
            "checking": False,
            "limiter_error": False,
            "retry_after_seconds": float(UPDATES_MIN_INTERVAL_SECONDS),
        })
        if state != "failed":
            save_updates_cache(updates)
            return updates
        if cached is not None:
            return cached_updates(
                cached,
                {"attempted": finished, "missing": updates["missing"], "state": state},
            )
        updates["stale"] = True
        updates["cached"] = False
        return updates
    finally:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
        finally:
            lock.close()


def run_interactive(command: Sequence[str]) -> None:
    """Run a command with the live terminal so sudo and pacman can prompt"""
    try:
        subprocess.run(command)
    except OSError as exc:
        print(f"{command[0]}: {exc}")


def wait_keypress() -> None:
    """Wait for a single raw keypress like the old shell pause"""
    try:
        fd = sys.stdin.fileno()
        saved = termios.tcgetattr(fd)
    except OSError:
        return
    try:
        tty.setraw(fd)
        sys.stdin.read(1)
    except OSError:
        pass
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, saved)


def run_updates() -> int:
    """The interactive updater running pacman through sudo then the AUR helper and flatpak needing a terminal"""
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        print("the updater needs a terminal (try it from kitty)", file=sys.stderr)
        return 1
    print("Updating Arch Linux system...")
    run_interactive(("sudo", "pacman", "-Syu"))
    helper = next((name for name in AUR_HELPERS if shutil.which(name)), "")
    if helper:
        print(f"Updating AUR packages... ({helper})")
        run_interactive((helper, "-Syu"))
    else:
        print("Missing AUR Helper. Try installing yay or paru")
    if shutil.which("flatpak"):
        print("Updating Flatpak packages...")
        run_interactive(("flatpak", "update", "-y"))
    print("Done with Arch & AUR updates. Press any key to continue...")
    wait_keypress()
    return 0
