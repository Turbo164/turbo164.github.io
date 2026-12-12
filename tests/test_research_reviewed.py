import json
import unittest

from research_engine.reviewed import reviewed_pair


class ReviewedListingsTest(unittest.TestCase):
    def setUp(self):
        self.store = "https://www.modelcarshouston.com/products/porsche?variant=10"
        self.other = "https://www.diecastmodelswholesale.com/green-porsche/"
        self.review = {"manufacturer": "Trends Hobby", "sku": "241086-A",
                       "sources": {self.store: "1:64 Porsche 918 Acid Green",
                                   self.other: "Porsche 918 Acid Green with Carbon Top 1/64"}}
        self.proofs = [dict(url=url, title=title, manufacturer="trendshobby", sku="241086-A",
                            model=title, variant_title="Default Title") for url, title in self.review["sources"].items()]
        self.product = dict(vendor="Trends Hobby", title=self.proofs[0]["title"],
                            variants=[dict(id=10, sku="241086-A", title="Default Title")])

    def match(self):
        def fetch(url):
            return b"product html" if url == self.other else json.dumps(self.product).encode()
        def wholesale_record(html, brand, title):
            return {"sku": "241086-A"} if title == self.proofs[1]["title"] else None
        return reviewed_pair(self.review, self.proofs, fetch, wholesale_record)

    def test_two_live_sources(self):
        matched = self.match()
        self.assertEqual(len(matched), 2)
        self.assertEqual(matched[0]["model"], matched[1]["model"])
        self.assertNotEqual(matched[0]["title"], matched[1]["title"])

    def test_source_changed_color(self):
        self.product["title"] = "1:64 Porsche 918 Black"
        self.assertEqual(self.match(), [])

    def test_third_unreviewed_claim(self):
        self.proofs.append(dict(self.proofs[0], url=self.store + "&new=1"))
        self.assertEqual(self.match(), [])

    def test_shared_sku(self):
        self.product["variants"].append(dict(id=11, sku="241086-A", title="Chase"))
        self.assertEqual(self.match(), [])
