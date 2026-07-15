"""Tests for `aperta.sumo_env`.

The version-query/hash tests need a real ``netconvert``; they skip when SUMO is
not installed so the suite stays green on machines without the toolchain. The
error-path tests run everywhere.

Run with:
    python -m unittest tests.test_sumo_env
"""

from __future__ import annotations

import unittest

from aperta.sumo_env import (
    PINNED_SUMO_VERSION,
    SumoNotFoundError,
    resolve_sumo,
)

try:
    import sumolib  # noqa: F401

    _HAVE_SUMO = True
except ImportError:  # pragma: no cover - env dependent
    _HAVE_SUMO = False


class ResolveSumoErrorPathTest(unittest.TestCase):
    def test_explicit_missing_path_raises(self) -> None:
        with self.assertRaises(SumoNotFoundError):
            resolve_sumo(r"C:\definitely\not\here\netconvert.exe")


@unittest.skipUnless(_HAVE_SUMO, "sumolib / netconvert not installed")
class ResolveSumoLiveTest(unittest.TestCase):
    def test_resolves_pinned_netconvert(self) -> None:
        env = resolve_sumo()
        self.assertTrue(env.netconvert.lower().endswith("netconvert.exe")
                        or env.netconvert.endswith("netconvert"))
        self.assertEqual(env.version, PINNED_SUMO_VERSION)
        self.assertTrue(env.version_matches_pin)
        self.assertTrue(env.sha256.startswith("sha256:"))
        self.assertEqual(len(env.sha256), len("sha256:") + 64)

    def test_to_dict_is_serializable(self) -> None:
        data = resolve_sumo().to_dict()
        self.assertEqual(
            set(data),
            {"netconvert", "version", "version_matches_pin", "sha256", "sumo_home"},
        )

    def test_require_pin_passes_on_match(self) -> None:
        env = resolve_sumo(require_pin=True)
        self.assertEqual(env.version, PINNED_SUMO_VERSION)


if __name__ == "__main__":
    unittest.main()
