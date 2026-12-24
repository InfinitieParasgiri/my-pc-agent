"""Unit tests for safety gates, cancellation, AX diffing, and cross-platform backend selection."""
import tempfile
import unittest
from pathlib import Path

from ax_diff import AxStateTracker, UiElement
from backends import get_backend
from safety import (
    ActionCancelled,
    CancellationController,
    SafetyPolicy,
    SafetyViolation,
)


class TestSafetyPolicy(unittest.TestCase):
    def setUp(self):
        self.policy = SafetyPolicy()

    def test_blocks_password_manager_app(self):
        with self.assertRaises(SafetyViolation):
            self.policy.check_app(app_name="1Password")

    def test_blocks_sensitive_window_title(self):
        with self.assertRaises(SafetyViolation):
            self.policy.check_app(app_name="Safari", window_title="My Banking Dashboard")

    def test_allows_normal_app(self):
        self.policy.check_app(app_name="Calculator", window_title="Calculator")

    def test_blocks_dangerous_hotkey_order_independent(self):
        with self.assertRaises(SafetyViolation):
            self.policy.check_hotkey(["Delete", "alt", "control"])

    def test_blocks_macos_lock_screen(self):
        with self.assertRaises(SafetyViolation):
            self.policy.check_hotkey(["cmd", "ctrl", "q"])

    def test_allows_normal_hotkey(self):
        self.policy.check_hotkey(["command", "c"])

    def test_override_disables_blocks(self):
        permissive = SafetyPolicy(allow_override=True)
        permissive.check_app(app_name="1Password", window_title="Password")
        permissive.check_hotkey(["ctrl", "alt", "delete"])


class TestCancellation(unittest.TestCase):
    def test_trigger_and_reset(self):
        with tempfile.TemporaryDirectory() as tmp:
            flag = Path(tmp) / "cancel"
            ctrl = CancellationController(flag)
            self.assertFalse(ctrl.is_cancelled())
            ctrl.check()

            ctrl.trigger("Esc pressed")
            self.assertTrue(ctrl.is_cancelled())
            self.assertTrue(flag.exists())
            with self.assertRaises(ActionCancelled):
                ctrl.check()

            ctrl.reset()
            self.assertFalse(ctrl.is_cancelled())
            self.assertFalse(flag.exists())

    def test_external_cancel_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            flag = Path(tmp) / "cancel"
            flag.write_text("12345:External Esc\n", encoding="utf-8")
            ctrl = CancellationController(flag)
            self.assertTrue(ctrl.is_cancelled())
            self.assertIn("External Esc", ctrl.last_reason)


class TestAxDiff(unittest.TestCase):
    def test_full_then_diff_and_ref_lookup(self):
        tracker = AxStateTracker()
        snap1 = [
            UiElement(ref="", role="Button", title="OK", bounds=(10, 20, 80, 30), depth=1),
            UiElement(ref="", role="TextField", title="Search", value="", bounds=(10, 60, 200, 28), depth=1),
        ]
        res1 = tracker.record("win:1", snap1, diff_only=True)
        self.assertEqual(res1["mode"], "full")
        self.assertEqual(res1["count"], 2)
        self.assertIn("[e1]", res1["tree"])
        self.assertEqual(tracker.get_element("e1").center, (50, 35))

        snap2 = [
            UiElement(ref="", role="Button", title="OK", bounds=(10, 20, 80, 30), depth=1),
            UiElement(ref="", role="TextField", title="Search", value="hello", bounds=(10, 60, 200, 28), depth=1),
            UiElement(ref="", role="Button", title="Cancel", bounds=(100, 20, 80, 30), depth=1),
        ]
        res2 = tracker.record("win:1", snap2, diff_only=True)
        self.assertEqual(res2["mode"], "diff")
        self.assertEqual(res2["added"], 1)
        self.assertEqual(res2["changed"], 1)
        self.assertEqual(res2["removed"], 0)
        self.assertIn("+ [e3]", res2["tree"])
        self.assertIn("~ [e2]", res2["tree"])

        # Unchanged snapshot returns minimal message
        snap3 = [
            UiElement(ref="", role="Button", title="OK", bounds=(10, 20, 80, 30), depth=1),
            UiElement(ref="", role="TextField", title="Search", value="hello", bounds=(10, 60, 200, 28), depth=1),
            UiElement(ref="", role="Button", title="Cancel", bounds=(100, 20, 80, 30), depth=1),
        ]
        res3 = tracker.record("win:1", snap3, diff_only=True)
        self.assertEqual(res3["tree"], "(no UI changes)")


class TestBackendFactory(unittest.TestCase):
    def test_selects_expected_backends(self):
        self.assertEqual(get_backend("darwin").name, "macos")
        self.assertEqual(get_backend("win32").name, "windows")
        self.assertEqual(get_backend("linux").name, "linux")
        self.assertEqual(get_backend("freebsd").name, "fallback")

    def test_capabilities_shape(self):
        for plat in ("darwin", "win32", "linux", "freebsd"):
            caps = get_backend(plat).capabilities()
            self.assertIn("backend", caps)
            self.assertIn("native_ax_tree", caps)
            self.assertIn("native_window_capture", caps)


if __name__ == "__main__":
    unittest.main()
