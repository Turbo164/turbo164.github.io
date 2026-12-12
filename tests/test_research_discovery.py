import json
import unittest

from research_engine.discovery import STOREFRONTS, discover


class DiscoveryTest(unittest.TestCase):
    def test_fresh_pages_rotate_and_preserve_independent_sources(self):
        vehicle = {"vendor": "New Brand", "title": "1:64 Subaru WRX Blue", "handle": "subaru",
                   "variants": [{"title": "Blue", "id": 123, "sku": "WRX-Blue"}]}
        existing = dict(vehicle, vendor="INNO Models", handle="existing")
        catalog = [{"manufacturer": "INNO64", "productCode": "WRX-Blue"}]
        rows, state, log, urls = [], {}, [], []

        def fetch(url):
            urls.append(url)
            payload = [vehicle, existing, dict(vehicle, title="1:43 Subaru WRX")]
            if url.endswith("page=2"):
                payload = [existing] * 250
            return json.dumps({"products": payload})

        discover(rows, catalog, state, fetch, "first", log)
        self.assertEqual(len(rows), 2)
        self.assertEqual([entry[2] for entry in log], [1, 0])
        discover(rows, catalog, state, fetch, "second", log)
        self.assertEqual(len(rows), 2)
        for store in STOREFRONTS:
            self.assertEqual(urls.count(store + "/products.json?limit=250&page=1"), 2)
            self.assertIn(store + "/products.json?limit=250&page=3", urls)

    def test_unavailable_source_does_not_stop_next_store(self):
        urls = []
        def fetch(url):
            urls.append(url)
            raise OSError("unavailable")

        log = []
        discover([], [], {}, fetch, "today", log)
        self.assertEqual(len(urls), len(STOREFRONTS))
        self.assertEqual(sum(entry[1] == "fresh feed unavailable" for entry in log), 2)
