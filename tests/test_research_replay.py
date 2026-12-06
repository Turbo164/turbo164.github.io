import json
import unittest
from unittest.mock import Mock

from research_engine import replay, shopify


CHECKED = "2026-12-06T10:00:00+07:00"


def observation(number=1):
    return {
        "id": f"v7-example-{number}",
        "manufacturer": "Tarmac Works",
        "productCode": f"T64-EX-{number}",
        "name": f"1:64 Example Model {number}",
        "variant": "Blue",
        "sourceUrl": f"https://www.tarmacworks.com/products/model-{number}?variant={100 + number}",
        "evidence": "official Shopify record with exact variant URL",
    }


def product_payload(row, **changes):
    return {
        "vendor": row["manufacturer"],
        "title": row["name"],
        "variants": [{
            "sku": row["productCode"],
            "title": row["variant"],
            "id": int(row["sourceUrl"].split("variant=")[-1]),
        }],
        **changes,
    }


def checkpoint(rows):
    return {
        "state": {"candidates": {row["id"]: row for row in rows}, "legacy_leads": {}},
        "report": {"shadow_candidates": rows},
        "paired": [],
    }


class ShopifyExactTests(unittest.TestCase):
    def test_accepts_only_exact_official_product_urls(self):
        row = observation()
        self.assertTrue(shopify.exact_official(row["manufacturer"], row["sourceUrl"]))
        for url in (
            "http://www.tarmacworks.com/products/model-1?variant=101",
            "https://www.tarmacworks.com.example.org/products/model-1?variant=101",
            "https://www.tarmacworks.com/collections/model-1?variant=101",
            "https://www.tarmacworks.com/products/model-1?variant=101&variant=102",
            "https://www.tarmacworks.com/products/model-1?variant=101&variant=",
            "https://www.tarmacworks.com/products/model-1?variant=chase",
            "https://www.tarmacworks.com/products/model-1",
        ):
            with self.subTest(url=url):
                self.assertFalse(shopify.exact_official(row["manufacturer"], url))

    def test_verifier_rejects_unsafe_identity_mixed_scale_and_bundle(self):
        row = observation()
        for changes in (
            {"vendor": "Different Brand"},
            {"title": "1:64 and 1:43 Example Model 1"},
            {"title": "1:64 Example Model 1 bundle"},
            {"variants": [{"id": 101, "sku": "T64EX1", "title": "Blue"}]},
        ):
            with self.subTest(changes=changes):
                fetch = Mock(return_value=json.dumps(product_payload(row, **changes)))
                self.assertEqual(shopify.official_variants(
                    row["manufacturer"], row["productCode"], row["sourceUrl"], fetch, CHECKED,
                ), [])


class ReplayTests(unittest.TestCase):
    def setUp(self):
        self.row = observation()
        self.archive = checkpoint([self.row])

    def run_with(self, payload):
        return replay.replay(
            self.archive, [], Mock(return_value=json.dumps(payload)), checked=CHECKED,
        )

    def test_live_exact_product_and_variant_enter_publication_review(self):
        fetch = Mock(return_value=json.dumps(product_payload(self.row)))
        candidates, report = replay.replay(self.archive, [], fetch, checked=CHECKED)
        fetch.assert_called_once_with("https://www.tarmacworks.com/products/model-1.js")
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0]["sourceUrl"], self.row["sourceUrl"])
        self.assertEqual(candidates[0]["productCode"], self.row["productCode"])
        self.assertEqual(candidates[0]["v7Observation"], self.row["id"])
        self.assertEqual(candidates[0]["checked"], CHECKED)
        self.assertIn("review pending", candidates[0]["verification"])
        self.assertEqual(report["counts"], {"live exact match for publication review": 1})

    def test_changed_title_variant_id_or_variant_label_blocks_reused_sku(self):
        live = product_payload(self.row)
        for changes in (
            {"title": "1:64 Unrelated Model With Reused SKU"},
            {"variants": [{**live["variants"][0], "id": 102}]},
            {"variants": [{**live["variants"][0], "title": "Gold"}]},
        ):
            with self.subTest(changes=changes):
                candidates, report = self.run_with({**live, **changes})
                self.assertEqual(candidates, [])
                self.assertEqual(report["counts"], {"product title or exact variant changed": 1})

    def test_changed_sku_or_ambiguous_same_sku_variants_block_review(self):
        live = product_payload(self.row)
        variant = live["variants"][0]
        for variants in (
            [{**variant, "sku": "T64-EX-2"}],
            [variant, {**variant, "id": 102, "title": "Gold"}],
        ):
            with self.subTest(variants=variants):
                candidates, report = self.run_with({**live, "variants": variants})
                self.assertEqual(candidates, [])
                self.assertEqual(report["counts"], {"exact SKU missing or ambiguous at source": 1})
                expected_conflicts = [("tarmacworks", "t64ex1")] if len(variants) > 1 else []
                self.assertEqual(report["conflicting_exact_codes"], expected_conflicts)

    def test_malformed_product_response_does_not_abort_replay(self):
        for payload in (None, [], {"vendor": "Tarmac Works", "variants": None},
                        {"vendor": "Tarmac Works", "variants": [None]}):
            with self.subTest(payload=payload):
                candidates, report = self.run_with(payload)
                self.assertEqual(candidates, [])
                self.assertEqual(report["counts"], {"source unavailable": 1})

    def test_source_error_is_a_reported_rejection(self):
        fetch = Mock(side_effect=TimeoutError("manufacturer request timed out"))
        candidates, report = replay.replay(self.archive, [], fetch, checked=CHECKED)
        self.assertEqual(candidates, [])
        self.assertEqual(report["attempts"], 1)
        self.assertEqual(report["counts"], {"source unavailable": 1})
        self.assertEqual(report["decisions"][0]["error"], "manufacturer request timed out")

    def test_existing_catalog_number_prevents_duplicate_without_source_access(self):
        catalog = [{"manufacturer": "Tarmac Works", "number": "T64-EX-1"}]
        fetch = Mock()
        candidates, report = replay.replay(self.archive, catalog, fetch, checked=CHECKED)
        fetch.assert_not_called()
        self.assertEqual(candidates, [])
        self.assertEqual(report["counts"], {"existing catalog SKU": 1})

    def test_bounded_replay_rotates_through_all_candidates(self):
        rows = [observation(number) for number in (1, 2, 3)]
        archive = checkpoint(rows)
        start = 0
        for number, row in enumerate(rows, 1):
            with self.subTest(number=number):
                fetch = Mock(return_value=json.dumps(product_payload(row)))
                candidates, report = replay.replay(archive, [], fetch, checked=CHECKED, start=start, limit=1)
                fetch.assert_called_once_with(f"https://www.tarmacworks.com/products/model-{number}.js")
                self.assertEqual([candidate["v7Observation"] for candidate in candidates], [row["id"]])
                self.assertEqual(report["attempts"], 1)
                self.assertEqual(report["counts"]["pending live recheck"], 2)
                start = report["next_start"]
        self.assertEqual(start, 0)

    def test_offline_archive_evidence_cannot_enter_publication_review(self):
        candidates, report = replay.replay(self.archive, [], None, checked=CHECKED)
        self.assertEqual(candidates, [])
        self.assertEqual(report["attempts"], 0)
        self.assertEqual(report["counts"], {"pending live recheck": 1})
