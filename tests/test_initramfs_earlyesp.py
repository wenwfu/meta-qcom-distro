#!/usr/bin/env python3
# Copyright (c) Qualcomm Technologies, Inc. and/or its subsidiaries.
# SPDX-License-Identifier: MIT

"""Exercise the initramfs shell module without accessing host devices."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


REPO = Path(__file__).resolve().parents[1]
MODULE = REPO / "recipes-core/initrdscripts/initramfs-module-earlyesp/earlyesp"
ESP_UUID = "01234567-89ab-cdef-0123-456789abcdef"
OTHER_UUID = "fedcba98-7654-3210-fedc-ba9876543210"

HARNESS = r'''
MODULE_POST_HOOKS=
add_module_post_hook() {
    MODULE_POST_HOOKS="$MODULE_POST_HOOKS $1"
}
msg() {
    printf '%s\n' "$*" >> "$TEST_MESSAGES"
}
udevadm() {
    printf '%s\n' "$*" >> "$TEST_COMMANDS"
    case "$1" in
        trigger) return "$TEST_TRIGGER_STATUS" ;;
        settle) return "$TEST_SETTLE_STATUS" ;;
        *) return 99 ;;
    esac
}
. "$TEST_MODULE"
if earlyesp_enabled; then
    earlyesp_run
    [ "$?" -eq 0 ] || exit 90
fi
if [ -f "$TEST_RULE" ]; then
    printf '%s\n' rule-before-udev
fi
for event in $TEST_EVENTS; do
    for hook in $MODULE_POST_HOOKS; do
        "$hook" "${event%%:*}" "${event#*:}"
        [ "$?" -eq 0 ] || exit 91
    done
done
printf '%s\n' boot-continues
'''


class EarlyEspTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory(prefix="earlyesp-test-")
        self.addCleanup(self.tempdir.cleanup)
        self.root = Path(self.tempdir.name)
        self.sysfs = self.root / "sys/class/block"
        self.rules = self.root / "etc/udev/rules.d"
        self.rule = self.rules / "99-early-esp.rules"
        self.sysfs.mkdir(parents=True)
        self.script = self.root / "earlyesp"
        # Relocate only filesystem boundaries; execute the shipped shell logic.
        self.script.write_text(
            MODULE.read_text()
            .replace("/sys/class/block", str(self.sysfs))
            .replace("/etc/udev/rules.d", str(self.rules))
        )
        self.harness = self.root / "harness.sh"
        self.harness.write_text(HARNESS)

    def device(self, name, uuid=ESP_UUID, partition=True, uevent=True):
        path = self.sysfs / name
        path.mkdir()
        if partition:
            (path / "partition").write_text("1\n")
        if uevent:
            properties = "MAJOR=8\nMINOR=1\nDEVTYPE=partition\n"
            if uuid is not None:
                properties += f"PARTUUID={uuid}\n"
            (path / "uevent").write_text(properties)
        return path

    def run_module(self, uuid=ESP_UUID, events="post:udev", trigger=0,
                   settle=0, shell=None, root_only=None):
        commands = self.root / "commands"
        messages = self.root / "messages"
        commands.write_text("")
        messages.write_text("")
        env = os.environ.copy()
        # Do not inherit a developer's boot parameters into a test fixture.
        for key in list(env):
            if key.startswith("bootparam_"):
                del env[key]
        env.update({
            "TEST_MODULE": str(self.script),
            "TEST_RULE": str(self.rule),
            "TEST_COMMANDS": str(commands),
            "TEST_MESSAGES": str(messages),
            "TEST_TRIGGER_STATUS": str(trigger),
            "TEST_SETTLE_STATUS": str(settle),
            "TEST_EVENTS": events,
        })
        if uuid is not None:
            env["bootparam_initramfs_early_esp_partuuid"] = uuid
        if root_only is not None:
            env["bootparam_initramfs_udev_root_only"] = root_only
        result = subprocess.run(
            (shell or ["/bin/sh"]) + [str(self.harness)], env=env,
            text=True, capture_output=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("boot-continues", result.stdout)
        return commands.read_text().splitlines(), messages.read_text(), result

    def assert_skipped(self, uuid=ESP_UUID):
        commands, messages, result = self.run_module(uuid=uuid)
        self.assertEqual(commands, [])
        self.assertFalse(self.rule.exists())
        self.assertNotIn("rule-before-udev", result.stdout)
        self.assertEqual(messages, "")

    def test_disabled_without_parameter_or_with_off(self):
        self.device("sda1")
        for value in (None, "", "off"):
            with self.subTest(value=value):
                self.assert_skipped(value)

    def test_invalid_uuid_cannot_generate_a_rule(self):
        self.device("sda1")
        for value in (
            "01234567-89ab-cdef-0123-456789abcdeg",
            ESP_UUID.upper(),
            "0123456--89ab-cdef-0123-456789abcdef",
            "01234567-89ab-cdef-0123-456789abcde-",
            ESP_UUID + "extra",
            '01234567-89ab-cdef-0123-456789abcde"',
        ):
            with self.subTest(value=value):
                self.assert_skipped(value)

    def test_missing_partition(self):
        self.assert_skipped()

    def test_other_partition_is_not_selected(self):
        self.device("sda1", OTHER_UUID)
        self.assert_skipped()

    def test_whole_disk_is_not_selected(self):
        self.device("sda", partition=False)
        self.assert_skipped()

    def test_missing_uevent_or_partuuid(self):
        self.device("sda1", uevent=False)
        self.device("sdb1", uuid=None)
        self.assert_skipped()

    def test_duplicate_partuuid_is_ambiguous(self):
        self.device("sda1")
        self.device("nvme0n1p1")
        self.assert_skipped()

    def test_selects_only_configured_partition_and_bounds_settle(self):
        self.device("sda1", OTHER_UUID)
        selected = self.device("nvme0n1p2")
        commands, messages, result = self.run_module()
        self.assertIn("rule-before-udev", result.stdout)
        self.assertEqual(commands, [
            f"trigger --type=devices --action=add {selected}",
            "settle --timeout=5",
        ])
        self.assertEqual(messages, "")

    def test_hook_runs_only_after_udev(self):
        self.device("mmcblk0p1")
        commands, _, _ = self.run_module(
            events="post:earlyesp pre:udev post:rootfs pre:finish post:finish")
        self.assertEqual(commands, [])
        commands, _, _ = self.run_module(
            events="pre:udev post:udev post:rootfs pre:finish")
        self.assertEqual(len(commands), 2)

    def test_works_with_or_without_root_only_boot_option(self):
        self.device("sda1")
        for root_only in (None, "0", "1"):
            with self.subTest(root_only=root_only):
                commands, _, _ = self.run_module(root_only=root_only)
                self.assertEqual(len(commands), 2)

    def test_trigger_failure_continues_without_settle(self):
        self.device("sda1")
        commands, messages, _ = self.run_module(trigger=1)
        self.assertEqual(len(commands), 1)
        self.assertTrue(commands[0].startswith("trigger "))
        self.assertIn("Could not trigger", messages)

    def test_settle_timeout_continues_normal_boot(self):
        self.device("sda1")
        commands, messages, _ = self.run_module(settle=1)
        self.assertEqual(len(commands), 2)
        self.assertIn("did not settle", messages)

    def test_rule_directory_failure_does_not_register_hook(self):
        self.device("sda1")
        (self.root / "etc").write_text("not a directory\n")
        self.assert_skipped()

    def test_rule_write_failure_does_not_register_hook(self):
        self.device("sda1")
        self.rule.mkdir(parents=True)
        commands, _, _ = self.run_module()
        self.assertEqual(commands, [])

    def test_rule_checks_esp_and_vfat_without_forcing_ready(self):
        self.device("sda1")
        self.run_module()
        rule = self.rule.read_text().replace("\\\n", "")
        for match in (
            'ACTION=="add|change"', 'SUBSYSTEM=="block"',
            'ENV{DEVTYPE}=="partition"', f'ENV{{PARTUUID}}=="{ESP_UUID}"',
            'ENV{ID_PART_ENTRY_TYPE}=="c12a7328-f81f-11d2-ba4b-00a0c93ec93b"',
            'ENV{ID_FS_TYPE}=="vfat"', 'TAG+="systemd"',
        ):
            self.assertIn(match, rule)
        self.assertNotIn("SYSTEMD_READY", rule)
        self.assertNotIn(OTHER_UUID, rule)

    @unittest.skipUnless(shutil.which("udevadm"), "host udevadm unavailable")
    def test_generated_rule_passes_udevadm_verify(self):
        help_result = subprocess.run(
            ["udevadm", "verify", "--help"], capture_output=True, timeout=10)
        if help_result.returncode:
            self.skipTest("host udevadm does not support verify")
        self.device("sda1")
        self.run_module()
        result = subprocess.run(
            ["udevadm", "verify", str(self.rule)],
            text=True, capture_output=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @unittest.skipUnless(shutil.which("busybox"), "host BusyBox unavailable")
    def test_busybox_shell_runs_the_module(self):
        self.device("sda1")
        commands, messages, _ = self.run_module(shell=["busybox", "sh"])
        self.assertEqual(len(commands), 2)
        self.assertEqual(messages, "")


if __name__ == "__main__":
    unittest.main()
