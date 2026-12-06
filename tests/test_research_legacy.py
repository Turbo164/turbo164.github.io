import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from research_engine import legacy


class LegacyArchiveTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "artifact.zip"
        retained = {
            "id": "mini-1",
            "manufacturer": "Example Maker",
            "productCode": "M1",
            "name": "Example Model",
            "sourceUrl": "https://example.com/model?variant=100",
            "variant": "Blue",
            "evidence": "official Shopify record with exact variant URL",
        }
        self.bundle = {
            "state": {
                "round": 48,
                "candidates": {
                    "source-one": retained,
                    "source-two": {**retained, "sourceUrl": "https://example.com/second?variant=100"},
                },
            },
            "report": {
                "round": 48,
                "master_count": 609,
                "mode": "shadow",
                "published": 0,
                "engine_version": "7.1",
                "extracted": 1,
                "stored_observations": 2,
                "shadow_candidates": [retained.copy()],
            },
            "paired": [
                {"round": number, "v6_run": str(100 + number), "v7_run": str(200 + number)}
                for number in range(1, 25)
            ],
        }
        self.bundle["paired"][-1].update({
            "v6_run": legacy.BASELINE_RUN_ID,
            "v7_run": legacy.SHADOW_RUN_ID,
            "master_sha": legacy.CATALOG_COMMIT,
            "v7_engine_version": "7.1",
            "v7_extracted_this_round": 1,
            "v7_shadow_candidate_pool": 1,
        })

    def write_archive(self):
        with ZipFile(self.path, "w") as archive:
            for kind, value in self.bundle.items():
                archive.writestr(f"v7-{kind}.json", json.dumps(value))
        return hashlib.sha256(self.path.read_bytes()).hexdigest()

    def test_preserves_all_observations_and_retained_candidates(self):
        digest = self.write_archive()
        with patch.object(legacy, "ARCHIVE_SHA256", digest):
            actual = legacy.load_v7_archive(self.path)
        self.assertEqual(actual, self.bundle)
        self.assertEqual(actual["report"]["published"], 0)

    def test_rejects_changed_archive(self):
        digest = self.write_archive()
        self.path.write_bytes(self.path.read_bytes() + b"tampered")
        with patch.object(legacy, "ARCHIVE_SHA256", digest):
            with self.assertRaisesRegex(ValueError, "checksum"):
                legacy.load_v7_archive(self.path)

    def test_rejects_catalog_provenance_mismatch(self):
        self.bundle["paired"][-1]["master_sha"] = "0" * 40
        digest = self.write_archive()
        with patch.object(legacy, "ARCHIVE_SHA256", digest):
            with self.assertRaisesRegex(ValueError, "pinned runs and catalog"):
                legacy.load_v7_archive(self.path)

    def test_rejects_candidate_not_present_in_observations(self):
        self.bundle["report"]["shadow_candidates"][0]["variant"] = "Gold"
        digest = self.write_archive()
        with patch.object(legacy, "ARCHIVE_SHA256", digest):
            with self.assertRaisesRegex(ValueError, "stored observations"):
                legacy.load_v7_archive(self.path)

    def test_actual_artifact_when_available(self):
        paths = (legacy.DEFAULT_ARCHIVE, legacy.DEFAULT_ARCHIVE.parents[2] / "turbo164-v7-final.zip")
        path = next((candidate for candidate in paths if candidate.is_file()), None)
        if path is None:
            self.skipTest("V7 artifact absent")
        actual = legacy.load_v7_archive(path)
        self.assertEqual(len(actual["state"]["candidates"]), 342)
        self.assertEqual(len(actual["report"]["shadow_candidates"]), 81)
        self.assertEqual(len(actual["paired"]), 24)
