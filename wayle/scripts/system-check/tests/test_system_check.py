"""Regression tests for the health verdicts that should stay independent of the host."""

from __future__ import annotations

import asyncio
import json
from contextlib import redirect_stdout
from datetime import datetime, timedelta
from io import StringIO
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace
from typing import Any
from unittest.mock import call as mock_call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import checks
from const import (
    BTRFS_COUNTERS,
    BTRFS_DEVICE_LABEL,
    SCRUB_STALE_DAYS,
    SCRUB_STALE_GRACE_DAYS,
    STATUS_CRIT,
    STATUS_OK,
    STATUS_WARN,
)
from util import (
    has_actionable_alert,
    has_informational_warning,
    overall_alt,
    recent_age,
    stamp_hours,
    utc_to_local_stamp,
)
import updates as updates_module
from updates import freshen_updates, save_updates_cache


def iso(hours_ago: float = 0) -> str:
    return (datetime.now() - timedelta(hours=hours_ago)).strftime("%a %Y-%m-%d %H:%M:%S CET")


def snapper_timer(**changes: str) -> dict[str, str]:
    timer = {
        "name": "backup",
        "state": "enabled",
        "active": "active",
        "result": "success",
        "exit": "0",
        "started": iso(1),
        "finished": iso(0.9),
    }
    timer.update(changes)
    return timer


class ScrubVerdictTests(unittest.TestCase):
    def test_weekly_scrub_thresholds_allow_one_missed_run(self) -> None:
        self.assertEqual((SCRUB_STALE_DAYS, SCRUB_STALE_GRACE_DAYS), (10, 8))
        info = {"next": iso(-24)}
        self.assertFalse(checks.scrub_stale(info, 10))
        self.assertFalse(checks.scrub_stale(info, 11))
        self.assertTrue(checks.scrub_stale({"next": ""}, 11))
        self.assertTrue(checks.scrub_stale(info, 19))
        due_info = {"next": iso(1)}
        self.assertEqual(checks.scrub_staleness(due_info, 11), STATUS_WARN)
        self.assertEqual(checks.scrub_staleness(info, 19), STATUS_CRIT)

    def test_interrupted_scrub_is_warn_but_errors_remain_critical(self) -> None:
        base = {
            "mount": "/",
            "active": "inactive",
            "result": "exit-code",
            "exit": "1",
            "status": "aborted",
            "errors": "",
            "report": "aborted swept 300GiB",
            "last": iso(1),
            "started": iso(1),
            "finished": iso(0.8),
            "remembered": False,
            "timer": "btrfs-scrub@-.timer",
            "state": "enabled",
            "next": iso(-24),
            "skipped": "",
        }
        self.assertEqual(checks.scrub_judge(base)[2], STATUS_WARN)
        base["errors"] = "csum=2"
        self.assertEqual(checks.scrub_judge(base)[2], STATUS_CRIT)


class SnapperTests(unittest.TestCase):
    def test_config_table_parser_handles_unicode_and_ascii_separators(self) -> None:
        unicode_table = "Config │ Subvolume\n───────┼─────────\nroot   │ /\nhome   │ /home\n"
        ascii_table = "Config | Subvolume\n------ | ---------\nroot | /\nhome | /home\n"
        expected = {"root": "/", "home": "/home"}
        self.assertEqual(checks.parse_snapper_configs(unicode_table), expected)
        self.assertEqual(checks.parse_snapper_configs(ascii_table), expected)

    def test_snapper_query_failure_is_not_reported_as_no_configs(self) -> None:
        with patch.object(checks, "run", return_value=(False, "")):
            data = checks.collect_snapper()
        self.assertFalse(data["available"])
        self.assertEqual(checks.snapshot_rows(data), [("SNAPPER", "snapper list-configs unavailable", STATUS_WARN)])

    def test_no_backup_is_neutral_when_user_disabled_that_warning(self) -> None:
        with patch.object(checks, "SNAPPER_REQUIRE_BACKUP", False):
            row = checks.snapper_backup_row([], {}, [])
        self.assertEqual(row[2], "")

    def test_malformed_backup_config_warns_instead_of_disappearing(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "root.json").write_text("{not json")
            with patch.object(checks, "SNAPPER_BACKUP_DIR", Path(directory)):
                targets, errors = checks.snbk_targets()
        self.assertEqual(targets, {})
        self.assertEqual(errors, ["root.json"])
        row = checks.snapper_backup_row([], targets, [], errors)
        self.assertEqual(row[2], STATUS_WARN)
        self.assertIn("root.json", row[1])

    def test_manual_backup_configuration_is_not_claimed_as_healthy(self) -> None:
        configs = [{"config": "root", "subvolume": "/"}]
        targets = {"root": [{
            "config": "root",
            "source-path": "/",
            "target-path": "/backups/root",
            "target-mode": "ssh-push",
            "ssh-host": "nas.example",
            "automatic": False,
        }]}
        row = checks.snapper_backup_row(configs, targets, [])
        self.assertEqual(row[2], "")
        self.assertIn("manual", row[1])

    def test_local_backup_on_source_filesystem_is_not_accepted(self) -> None:
        configs = [{"config": "root", "subvolume": "/"}]
        targets = {
            "root": [{
                "config": "root",
                "source-path": "/",
                "target-path": "/mnt/backup/root",
                "target-mode": "local",
                "automatic": True,
            }]
        }
        timers = [snapper_timer(finished=iso(0.5))]

        with (
            patch.object(checks, "mount_for_path", return_value=SimpleNamespace(fstype="btrfs")),
            patch.object(Path, "stat", return_value=SimpleNamespace(st_dev=42)),
        ):
            row = checks.snapper_backup_row(configs, targets, timers)
        self.assertEqual(row[2], STATUS_WARN)
        self.assertIn("shares source storage", row[1])

    def test_local_backup_requires_btrfs_destination_and_recent_success(self) -> None:
        configs = [{"config": "root", "subvolume": "/"}]
        targets = {
            "root": [{
                "config": "root",
                "source-path": "/",
                "target-path": "/mnt/backup/root",
                "target-mode": "local",
                "automatic": True,
            }]
        }
        timers = [snapper_timer(finished=iso(1))]
        stat = SimpleNamespace(st_dev=42)

        with (
            patch.object(checks, "mount_for_path", return_value=SimpleNamespace(fstype="ext4")),
            patch.object(Path, "stat", return_value=stat),
        ):
            self.assertEqual(checks.snapper_backup_row(configs, targets, timers)[2], STATUS_WARN)

        with (
            patch.object(checks, "mount_for_path", return_value=SimpleNamespace(fstype="btrfs")),
            patch.object(Path, "stat", side_effect=[SimpleNamespace(st_dev=99), SimpleNamespace(st_dev=42)]),
        ):
            with patch.object(checks, "same_block_device", return_value=False):
                self.assertEqual(checks.snapper_backup_row(configs, targets, timers)[2], STATUS_OK)

        timers = [snapper_timer(result="exit-code", finished=iso(1))]
        with (
            patch.object(checks, "mount_for_path", return_value=SimpleNamespace(fstype="btrfs")),
            patch.object(Path, "stat", side_effect=[SimpleNamespace(st_dev=99), SimpleNamespace(st_dev=42)]),
            patch.object(checks, "same_block_device", return_value=False),
        ):
            self.assertEqual(checks.snapper_backup_row(configs, targets, timers)[2], STATUS_CRIT)

    def test_distinct_btrfs_filesystems_on_same_block_device_warn(self) -> None:
        configs = [{"config": "root", "subvolume": "/"}]
        targets = {"root": [{
            "config": "root",
            "source-path": "/",
            "target-path": "/mnt/backup/root",
            "target-mode": "local",
            "automatic": True,
        }]}
        timers = [snapper_timer(finished=iso(0.5))]
        mounts = [
            SimpleNamespace(fstype="btrfs", device="/dev/nvme0n1p2", mountpoint="/"),
            SimpleNamespace(fstype="btrfs", device="/dev/nvme0n1p2", mountpoint="/mnt/backup"),
        ]
        with (
            patch.object(checks, "mount_for_path", side_effect=mounts),
            patch.object(Path, "stat", side_effect=[SimpleNamespace(st_dev=10), SimpleNamespace(st_dev=20)]),
        ):
            row = checks.snapper_backup_row(configs, targets, timers)
        self.assertEqual(row[2], STATUS_WARN)
        self.assertIn("shares source storage", row[1])

    def test_automatic_backup_requires_recent_successful_run(self) -> None:
        configs = [{"config": "root", "subvolume": "/"}]
        targets = {"root": [{
            "config": "root",
            "source-path": "/",
            "target-path": "/mnt/backup/root",
            "target-mode": "ssh-push",
            "ssh-host": "nas.example",
            "automatic": True,
        }]}
        self.assertEqual(checks.snapper_backup_row(configs, targets, [snapper_timer(finished="")])[2], STATUS_WARN)
        self.assertEqual(
            checks.snapper_backup_row(configs, targets, [snapper_timer(finished=iso(30))])[2],
            STATUS_WARN,
        )
        self.assertEqual(
            checks.snapper_backup_row(configs, targets, [snapper_timer(finished=iso(1), exit="2")])[2],
            STATUS_CRIT,
        )
        self.assertEqual(
            checks.snapper_backup_row(configs, targets, [snapper_timer(finished=iso(1))])[2],
            STATUS_OK,
        )


class DeviceMonitoringTests(unittest.TestCase):
    def test_missing_device_stats_is_visible_and_warns(self) -> None:
        data = {
            "stats": {},
            "changed": {},
            "reasons": {},
            "damaged": {},
            "failures": ["/mnt/sata"],
            "complete": False,
        }
        rows = checks.device_rows(data)
        self.assertEqual(rows[0][0], BTRFS_DEVICE_LABEL)
        self.assertEqual(rows[0][2], STATUS_WARN)
        self.assertIn("/mnt/sata", rows[0][1])

    def test_partial_poll_does_not_overwrite_device_baseline(self) -> None:
        output = "\n".join(f"[/dev/test].{counter:<16} 0" for counter in BTRFS_COUNTERS)
        with (
            patch.object(checks, "btrfs_mounts", return_value=["/mnt/good", "/mnt/missing"]),
            patch.object(checks, "run", side_effect=[(True, output), (False, "")]),
            patch.object(checks, "load_device_watch", return_value={"devices": {}, "changed": {}, "reasons": {}}),
            patch.object(checks, "btrfs_damaged_files", return_value={}),
            patch.object(checks, "save_device_watch") as save_watch,
        ):
            data = checks.collect_devices()
        self.assertEqual(data["failures"], ["/mnt/missing"])
        self.assertFalse(data["complete"])
        save_watch.assert_not_called()

    def test_counter_reset_warns_but_a_fresh_increase_crits(self) -> None:
        device = "/dev/test"
        counters = dict.fromkeys(BTRFS_COUNTERS, 0)
        counters["corruption_errs"] = 3
        self.assertEqual(checks.device_judge(device, counters, datetime.now(), "reset")[2], STATUS_WARN)
        self.assertEqual(checks.device_judge(device, counters, datetime.now(), "rise")[2], STATUS_CRIT)


class BtrfsSpaceTests(unittest.TestCase):
    def test_metadata_usage_parser_and_headroom_verdicts(self) -> None:
        output = """Overall:
    Device unallocated: 1073741824
Metadata,DUP: Size:10737418240, Used:9663676416
"""
        parsed = checks.parse_btrfs_usage(output)
        self.assertEqual(parsed["profile"], "DUP")
        self.assertEqual(parsed["metadata_total"], 10 * 1024**3)
        self.assertEqual(parsed["metadata_used"], 9 * 1024**3)
        data = {"spaces": [{
            "mount": "/", "profile": "DUP", "metadata_total": 10 * 1024**3,
            "metadata_used": 9 * 1024**3, "unallocated": 1024**3,
            "headroom": 1_610_612_736, "used_percent": 90,
        }], "failures": []}
        self.assertEqual(checks.btrfs_space_rows(data)[0][2], STATUS_WARN)

    def test_unavailable_metadata_stats_warn(self) -> None:
        row = checks.btrfs_space_rows({"spaces": [], "failures": ["/mnt/sata"]})[0]
        self.assertEqual(row[2], STATUS_WARN)
        self.assertIn("/mnt/sata", row[1])


class SmartAndKernelTests(unittest.TestCase):
    def test_temperature_reading_is_not_mistaken_for_smart_failure(self) -> None:
        message = (
            "Device: /dev/sda [SAT], SMART Usage Attribute: 194 "
            "Temperature_Celsius changed from 68 to 67"
        )
        self.assertEqual(checks.smartd_temperature(message), ("/dev/sda", 67))
        self.assertEqual(checks.smartd_event_severity(message), "")
        self.assertEqual(
            checks.smartd_self_test("Device: /dev/sda [SAT], previous self-test completed without error"),
            ("/dev/sda", "self", "without error"),
        )

    def test_smart_failures_and_kernel_hardware_errors_are_classified(self) -> None:
        self.assertEqual(
            checks.smartd_event_severity("Device: /dev/sda, SMART overall-health self-assessment test result: FAILED"),
            STATUS_CRIT,
        )
        self.assertEqual(
            checks.kernel_hardware_event("EDAC MC0: 1 UE memory error"),
            (STATUS_CRIT, "hardware error"),
        )
        self.assertEqual(
            checks.kernel_hardware_event("pcieport 0000:00:01.2: AER: Corrected error received"),
            (STATUS_WARN, "corrected hardware error"),
        )
        self.assertIsNone(checks.kernel_hardware_event("MCE: In-kernel MCE decoding enabled"))

    def test_stale_smartd_temperature_is_not_misreported_as_current(self) -> None:
        def rows(age_hours: int) -> list[checks.Row]:
            return checks.hardware_rows({
                "smartd": {"ActiveState": "active"},
                "devices": [{
                    "device": "/dev/sda", "model": "", "temperature": 70,
                    "temperature_source": "smartd", "temperature_time": iso(age_hours),
                    "warn_temp": 50, "crit_temp": 60, "self_test": "", "status": STATUS_CRIT,
                }],
                "events": [],
            })

        recent = rows(1)[1]
        stale = rows(24 * 6)[1]
        self.assertEqual(recent[2], STATUS_CRIT)
        self.assertEqual(stale[2], "")
        self.assertIn("last logged 70°C", stale[1])

    def test_old_critical_hardware_log_downgrades_to_warning(self) -> None:
        rows = checks.hardware_rows({
            "smartd": {"ActiveState": "active"},
            "devices": [],
            "events": [{
                "status": STATUS_CRIT,
                "age_hours": 48,
                "time": iso(48),
                "device": "/dev/nvme0",
                "kind": "NVMe health error",
                "message": "controller reported an error",
            }],
        })
        event = rows[-1]
        self.assertEqual(event[2], STATUS_WARN)


class UpdateAvailabilityTests(unittest.TestCase):
    def test_checkupdates_exit_two_means_up_to_date_not_source_failure(self) -> None:
        old_cache = {
            "records": [{"package": "old-package", "manager": "PACMAN"}],
            "missing": [],
            "checked": datetime.now() - timedelta(hours=2),
        }
        sources = (("PACMAN", ("checkupdates",)), ("AUR", ("yay", "-Qua")))

        def fake_run(command, _timeout):
            if command[0] == "checkupdates":
                return 2, "", ""          # successful query, nothing to upgrade
            return 1, "", "error: rate limited"  # a real AUR failure explains itself

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cache_path = root / "updates.json"
            with (
                patch("updates.UPDATES_CACHE_FILE", cache_path),
                patch("updates.UPDATES_ATTEMPT_FILE", root / "attempt.json"),
                patch("updates.UPDATES_LOCK_FILE", root / "updates.lock"),
                patch("updates.UPDATE_SOURCES", sources),
                patch("updates.run_detail", side_effect=fake_run),
            ):
                save_updates_cache(old_cache)
                result = freshen_updates(force=True)
                stored = json.loads(cache_path.read_text())
        self.assertEqual(result["records"], [])
        self.assertEqual(result["missing"], ["AUR"])
        self.assertFalse(result["stale"])
        self.assertEqual(stored["records"], [])
        self.assertEqual(stored["missing"], ["AUR"])

    def test_silent_aur_exit_one_means_up_to_date_not_source_failure(self) -> None:
        sources = (("PACMAN", ("checkupdates",)), ("AUR", ("yay", "-Qua")))

        def fake_run(command, _timeout):
            if command[0] == "checkupdates":
                return 0, "linux 6.1 -> 6.2", ""
            return 1, "", ""  # yay inherits pacman -Qu's exit 1 for "nothing to upgrade"

        with (
            patch("updates.UPDATE_SOURCES", sources),
            patch("updates.run_detail", side_effect=fake_run),
            patch("updates.attach_descriptions"),
        ):
            result = updates_module.collect_updates()
        self.assertEqual(result["missing"], [])
        self.assertEqual([record["package"] for record in result["records"]], ["linux"])

    def test_talkative_aur_exit_one_is_still_a_source_failure(self) -> None:
        sources = (("AUR", ("yay", "-Qua")),)

        with (
            patch("updates.UPDATE_SOURCES", sources),
            patch("updates.run_detail", return_value=(1, "", "error: status code 429")),
        ):
            result = updates_module.collect_updates()
        self.assertEqual(result["missing"], ["AUR"])
        self.assertEqual(result["records"], [])

    def test_forced_check_refreshes_disk_cache(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cache_path = root / "updates.json"
            result = {
                "records": [{"package": "linux", "manager": "PACMAN"}],
                "missing": [],
                "checked": datetime.now(),
                "cached": False,
                "stale": False,
            }
            with (
                patch("updates.UPDATES_CACHE_FILE", cache_path),
                patch("updates.UPDATES_ATTEMPT_FILE", root / "attempt.json"),
                patch("updates.UPDATES_LOCK_FILE", root / "updates.lock"),
                patch("updates.collect_updates", return_value=result),
            ):
                refreshed = freshen_updates(force=True)
                stored = json.loads(cache_path.read_text())
        self.assertEqual(refreshed["records"], result["records"])
        self.assertEqual(stored["records"], result["records"])

    def test_total_source_failure_preserves_last_good_cache(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cached = {
                "records": [{"package": "linux", "manager": "PACMAN"}],
                "missing": [],
                "checked": datetime.now() - timedelta(hours=2),
                "cached": True,
                "stale": False,
            }
            failed = {"records": [], "missing": ["PACMAN", "AUR"], "checked": datetime.now()}
            with (
                patch("updates.UPDATES_CACHE_FILE", root / "updates.json"),
                patch("updates.UPDATES_ATTEMPT_FILE", root / "attempt.json"),
                patch("updates.UPDATES_LOCK_FILE", root / "updates.lock"),
                patch("updates.load_updates_cache", return_value=cached),
                patch("updates.collect_updates", return_value=failed),
                patch("updates.save_updates_cache") as save_cache,
            ):
                result = freshen_updates(force=True)
        self.assertEqual(result["records"], cached["records"])
        self.assertEqual(result["missing"], ["PACMAN", "AUR"])
        self.assertTrue(result["stale"])
        save_cache.assert_not_called()

    def test_automatic_refresh_is_rate_limited_to_one_attempt_per_hour(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cached = {
                "records": [{"package": "linux", "manager": "PACMAN"}],
                "missing": [],
                "checked": datetime.now() - timedelta(minutes=40),
                "cached": True,
                "stale": False,
            }
            with (
                patch("updates.UPDATES_CACHE_FILE", root / "updates.json"),
                patch("updates.UPDATES_ATTEMPT_FILE", root / "attempt.json"),
                patch("updates.UPDATES_LOCK_FILE", root / "updates.lock"),
                patch("updates.load_updates_cache", return_value=cached),
                patch("updates.load_update_attempt", return_value={
                    "attempted": datetime.now() - timedelta(minutes=20), "missing": [], "state": "success",
                }),
                patch("updates.collect_updates") as collect,
            ):
                result = freshen_updates()
        collect.assert_not_called()
        self.assertTrue(result["rate_limited"])
        self.assertGreater(result["retry_after_seconds"], 35 * 60)

    def test_manual_refresh_bypasses_the_hourly_limit(self) -> None:
        fresh = {
            "records": [{"package": "linux", "manager": "PACMAN"}, {"package": "yay", "manager": "AUR"}],
            "missing": [],
            "checked": datetime.now(),
            "cached": False,
            "stale": False,
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cached = {
                "records": [{"package": "linux", "manager": "PACMAN"}],
                "missing": [],
                "checked": datetime.now() - timedelta(minutes=40),
                "cached": True,
                "stale": False,
            }
            with (
                patch("updates.UPDATES_CACHE_FILE", root / "updates.json"),
                patch("updates.UPDATES_ATTEMPT_FILE", root / "attempt.json"),
                patch("updates.UPDATES_LOCK_FILE", root / "updates.lock"),
                patch("updates.load_updates_cache", return_value=cached),
                patch("updates.load_update_attempt", return_value={
                    "attempted": datetime.now() - timedelta(minutes=20), "missing": [], "state": "success",
                }),
                patch("updates.collect_updates", return_value=fresh) as collect,
            ):
                result = freshen_updates(force=True)
                attempt = json.loads((root / "attempt.json").read_text())
        collect.assert_called_once_with()
        self.assertFalse(result["rate_limited"])
        self.assertEqual(len(result["records"]), 2)
        # the manual query still counts, so the next automatic check waits an hour
        self.assertEqual(attempt["state"], "success")

    def test_rate_limited_complete_cache_is_not_marked_stale(self) -> None:
        checked = datetime.now() - timedelta(minutes=40)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cached = {
                "records": [{"package": "linux", "manager": "PACMAN"}],
                "missing": [],
                "checked": checked,
                "cached": True,
                "stale": False,
            }
            with (
                patch("updates.UPDATES_CACHE_FILE", root / "updates.json"),
                patch("updates.UPDATES_ATTEMPT_FILE", root / "attempt.json"),
                patch("updates.UPDATES_LOCK_FILE", root / "updates.lock"),
                patch("updates.load_updates_cache", return_value=cached),
                patch("updates.load_update_attempt", return_value={
                    "attempted": checked, "missing": [], "state": "success",
                }),
                patch("updates.collect_updates") as collect,
            ):
                result = freshen_updates()
        collect.assert_not_called()
        self.assertTrue(result["rate_limited"])
        self.assertFalse(result["stale"])
        self.assertEqual(result["missing"], [])
        self.assertEqual(len(result["records"]), 1)

    def test_bar_shows_plain_count_while_the_hourly_limit_blocks_a_recheck(self) -> None:
        import bar

        limited = {
            "records": [{"package": "linux", "manager": "PACMAN"},
                        {"package": "yay", "manager": "AUR"}],
            "missing": [],
            "checked": datetime.now() - timedelta(minutes=40),
            "attempted": datetime.now() - timedelta(minutes=40),
            "attempt_state": "success",
            "cached": True,
            "stale": False,
            "rate_limited": True,
            "checking": False,
            "limiter_error": False,
            "retry_after_seconds": 20 * 60.0,
        }
        output = StringIO()
        with (
            patch.object(bar, "SECTIONS", []),
            patch.object(bar, "freshen_updates", return_value=limited),
            redirect_stdout(output),
        ):
            bar.main()
        payload = json.loads(output.getvalue())
        self.assertEqual(payload["text"], "2")
        self.assertIn("hourly limit", payload["tooltip"])

    def test_orphaned_in_progress_attempt_is_recovered_without_network(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cache = {
                "records": [{"package": "old-package", "manager": "PACMAN"}],
                "missing": [],
                "checked": datetime.now() - timedelta(hours=2),
                "cached": True,
                "stale": False,
            }
            attempted = datetime.now() - timedelta(minutes=20)
            (root / "attempt.json").write_text(json.dumps({
                "attempted": attempted.isoformat(sep=" "),
                "missing": ["PACMAN", "AUR"],
                "state": "running",
            }))
            with (
                patch("updates.UPDATES_CACHE_FILE", root / "updates.json"),
                patch("updates.UPDATES_ATTEMPT_FILE", root / "attempt.json"),
                patch("updates.UPDATES_LOCK_FILE", root / "updates.lock"),
                patch("updates.load_updates_cache", return_value=cache),
                patch("updates.collect_updates") as collect,
            ):
                result = freshen_updates()
                attempt = json.loads((root / "attempt.json").read_text())
        collect.assert_not_called()
        self.assertEqual(result["attempt_state"], "interrupted")
        self.assertTrue(result["rate_limited"])
        self.assertEqual(attempt["state"], "interrupted")

    def test_refresh_skips_network_if_another_process_holds_the_lock(self) -> None:
        import fcntl

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            lock_path = root / "updates.lock"
            lock_path.touch()
            with lock_path.open("a") as held:
                fcntl.flock(held.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                with (
                    patch("updates.UPDATES_CACHE_FILE", root / "updates.json"),
                    patch("updates.UPDATES_ATTEMPT_FILE", root / "attempt.json"),
                    patch("updates.UPDATES_LOCK_FILE", lock_path),
                    patch("updates.collect_updates") as collect,
                ):
                    result = freshen_updates(force=True)
            collect.assert_not_called()
        self.assertTrue(result["checking"])

    def test_bar_uses_question_mark_without_any_update_source_or_cache(self) -> None:
        import bar

        unknown = {"records": [], "missing": ["PACMAN", "AUR"], "checked": datetime.now(),
                   "cached": False, "stale": True}
        output = StringIO()
        with (
            patch.object(bar, "SECTIONS", []),
            patch.object(bar, "freshen_updates", return_value=unknown),
            redirect_stdout(output),
        ):
            bar.main()
        payload = json.loads(output.getvalue())
        self.assertEqual(payload["text"], "?")
        self.assertIn("sources unavailable", payload["tooltip"])

    def test_bar_does_not_claim_zero_when_a_source_is_missing(self) -> None:
        partial = {
            "records": [],
            "missing": ["AUR"],
            "checked": datetime.now(),
            "cached": False,
            "stale": False,
        }
        import bar

        output = StringIO()
        with (
            patch.object(bar, "SECTIONS", []),
            patch.object(bar, "freshen_updates", return_value=partial),
            redirect_stdout(output),
        ):
            bar.main()
        payload = json.loads(output.getvalue())
        self.assertEqual(payload["text"], "?")
        self.assertIn("AUR", payload["tooltip"])

    def test_tui_u_forces_a_refresh_and_updates_its_cache_view(self) -> None:
        try:
            import tui
        except ImportError:
            self.skipTest("Textual is an optional TUI dependency")

        fresh = {
            "records": [{"package": "linux", "manager": "PACMAN"}],
            "missing": [],
            "checked": datetime.now(),
            "cached": False,
            "stale": False,
        }
        recent_cache = {**fresh, "records": [], "cached": True}
        from checks import SECTIONS

        async def exercise() -> None:
            app = tui.CheckApp()
            async with app.run_test(size=(120, 40)) as pilot:
                await pilot.pause(0.5)
                await pilot.press("u")
                await pilot.pause(0.5)
                self.assertEqual(app.data[len(SECTIONS)]["records"], fresh["records"])

        with (
            patch.object(tui, "load_updates_cache", return_value=recent_cache),
            patch.object(tui, "freshen_updates", return_value=fresh) as refresh,
        ):
            asyncio.run(exercise())
        refresh.assert_called_once_with(force=True)

    def test_tui_background_refetch_keeps_the_hourly_limit(self) -> None:
        try:
            import tui
        except ImportError:
            self.skipTest("Textual is an optional TUI dependency")

        aged = {
            "records": [],
            "missing": [],
            "checked": datetime.now() - timedelta(minutes=40),
            "cached": True,
            "stale": False,
        }

        async def exercise() -> None:
            app = tui.CheckApp()
            async with app.run_test(size=(120, 40)) as pilot:
                await pilot.pause(0.5)

        with (
            patch.object(tui, "load_updates_cache", return_value=aged),
            patch.object(tui, "freshen_updates", return_value=aged) as refresh,
        ):
            asyncio.run(exercise())
        # the aged cache triggers the periodic refetch, which must defer to the limiter
        self.assertTrue(refresh.called)
        for call in refresh.call_args_list:
            self.assertEqual(call, mock_call(force=False))


class SnapperTimelineScopeTests(unittest.TestCase):
    """A config whose timeline is switched off must not be reported as broken"""

    @staticmethod
    def _journal(messages: list[str]) -> list[dict[str, str]]:
        return [{"MESSAGE": message} for message in reversed(messages)]  # newest first

    def _data(self, announced: set[str], armed: bool = True) -> dict[str, Any]:
        return {
            "available": True,
            "timers": [{"name": "timeline", "active": "active" if armed else "inactive"}],
            "timeline_configs": announced,
        }

    def test_last_run_names_the_configs_that_create_timeline_snapshots(self) -> None:
        messages = [
            "Started Timeline of Snapper Snapshots.",
            "Running timeline for 'home'.",
            "Running timeline for 'root'.",
            "snapper-timeline.service: Deactivated successfully.",
            "Started Timeline of Snapper Snapshots.",
            "Running timeline for 'home'.",
            "snapper-timeline.service: Deactivated successfully.",
        ]
        with patch("checks.journal_entries", return_value=self._journal(messages)):
            self.assertEqual(checks.timeline_configs(), {"home"})

    def test_unreadable_journal_leaves_the_timer_as_the_only_judge(self) -> None:
        with patch("checks.journal_entries", return_value=[]):
            self.assertEqual(checks.timeline_configs(), set())
        # unknown means the check still warns, so a broken timeline is never hidden
        self.assertTrue(checks.timeline_expected(self._data(set()), "root"))

    def test_skipped_config_is_neutral_while_an_enrolled_one_still_warns(self) -> None:
        data = self._data({"home"})
        self.assertFalse(checks.timeline_expected(data, "root"))
        self.assertTrue(checks.timeline_expected(data, "home"))
        entry = {"config": "root", "folder": "/.snapshots", "sealed": "", "broken": 0, "leaked": [],
                 "snapshots": [{"date": "2026-12-09 15:23:48", "type": "single",
                                "cleanup": "number", "num": "924", "pre_num": ""}]}
        off = checks.snapshot_judge(entry, False)
        self.assertIn("timeline off", off[1])
        self.assertEqual(off[2], STATUS_OK)
        broken = checks.snapshot_judge(entry, True)
        self.assertIn("no timeline snap", broken[1])
        self.assertEqual(broken[2], STATUS_WARN)

    def test_disarmed_timer_still_means_no_expectation(self) -> None:
        self.assertFalse(checks.timeline_expected(self._data({"home"}, armed=False), "home"))


class SnapperClockTests(unittest.TestCase):
    def test_snapshot_dates_are_read_as_utc_not_local(self) -> None:
        from datetime import timezone

        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory) / "7"
            folder.mkdir()
            taken = datetime.now(timezone.utc).replace(microsecond=0)
            (folder / "info.xml").write_text(
                "<?xml version='1.0'?><snapshot><num>7</num>"
                f"<date>{taken.strftime('%Y-%m-%d %H:%M:%S')}</date>"
                "<type>single</type><cleanup>timeline</cleanup></snapshot>"
            )
            info = checks.snapshot_info(folder)
        # a snapshot taken right now must read as minutes old, not as the UTC offset
        self.assertLess(stamp_hours(info["date"]), 0.2)
        self.assertEqual(recent_age(info["date"]), "0s")

    def test_non_utc_text_is_left_alone(self) -> None:
        self.assertEqual(utc_to_local_stamp(""), "")
        self.assertEqual(utc_to_local_stamp("Mon 2026-11-09 08:04:52 CET"),
                         "Mon 2026-11-09 08:04:52 CET")


class AlertPolicyTests(unittest.TestCase):
    def test_zombie_warning_is_visible_but_does_not_flip_bar_to_alert(self) -> None:
        statuses = [("ZOMBIES", STATUS_WARN), ("SCRUB", STATUS_OK)]
        self.assertFalse(has_actionable_alert(statuses))
        self.assertTrue(has_informational_warning(statuses))
        self.assertEqual(overall_alt(statuses), "ok")

    def test_critical_or_actionable_warning_still_alerts(self) -> None:
        self.assertTrue(has_actionable_alert([("DISK", STATUS_WARN)]))
        self.assertTrue(has_actionable_alert([("SCRUB", STATUS_CRIT)]))
        self.assertFalse(has_informational_warning([("SNAPPER", STATUS_WARN), ("DISK", STATUS_WARN)]))


if __name__ == "__main__":
    unittest.main()
