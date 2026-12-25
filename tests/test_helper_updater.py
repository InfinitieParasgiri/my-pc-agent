"""Unit tests for cached native helper auto-updater."""
import time
import unittest

from backends.helper_updater import CACHE_TTL_SECONDS, should_check_update


class TestHelperUpdater(unittest.TestCase):
    def test_checks_when_binary_missing(self):
        cache = {"checked_at": time.time()}
        self.assertTrue(should_check_update(cache, binary_exists=False))

    def test_skips_when_fresh_cache_and_binary_exists(self):
        now = 1_000_000.0
        cache = {"checked_at": now - 60}
        self.assertFalse(should_check_update(cache, binary_exists=True, now=now))

    def test_checks_when_cache_expired(self):
        now = 1_000_000.0
        cache = {"checked_at": now - CACHE_TTL_SECONDS - 5}
        self.assertTrue(should_check_update(cache, binary_exists=True, now=now))


if __name__ == "__main__":
    unittest.main()
