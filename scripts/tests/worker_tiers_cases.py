#!/usr/bin/env python3
"""Offline tests for the local Claude worker tier configuration."""

import json
import pathlib
import tempfile
import unittest

import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import agentops_worker_tiers as tiers


class WorkerTierCases(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = pathlib.Path(self.temp.name) / "workers.json"

    def tearDown(self):
        self.temp.cleanup()

    def write(self, value):
        self.path.write_text(json.dumps(value), encoding="utf-8")

    def test_loads_ordered_tiers(self):
        self.write(
            {
                "tiers": {
                    "low": ["glm-5"],
                    "high": ["deepseek-v4.1-flash", "glm-5.3-flash"],
                    "max": ["glm-5.4", "deepseek-v4-pro"],
                },
                "workers": {},
            }
        )
        loaded = tiers.load_tiers(str(self.path))
        self.assertEqual(loaded["high"], ["deepseek-v4.1-flash", "glm-5.3-flash"])
        self.assertEqual(tiers.tier_models(loaded, "low"), ["glm-5"])

    def test_rejects_missing_tier(self):
        self.write({"tiers": {"low": ["glm-5"]}, "workers": {}})
        with self.assertRaisesRegex(tiers.TierConfigError, "high"):
            tiers.load_tiers(str(self.path))

    def test_rejects_empty_duplicate_and_unknown_models(self):
        cases = (
            {"low": [], "high": ["m"], "max": ["m"]},
            {"low": ["m", "m"], "high": ["m"], "max": ["m"]},
            {"low": ["m"], "high": [""], "max": ["m"]},
            {"low": ["m"], "high": ["m"], "max": ["m"], "extra": ["m"]},
        )
        for value in cases:
            self.write({"tiers": value, "workers": {}})
            with self.assertRaises(tiers.TierConfigError):
                tiers.load_tiers(str(self.path))

    def test_rejects_invalid_tier_name(self):
        with self.assertRaisesRegex(tiers.TierConfigError, "tier must be one"):
            tiers.tier_models(
                {"low": ["m"], "high": ["m"], "max": ["m"]},
                "medium",
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
