import unittest

from research_engine.evidence import corroborate_make, product_kind


class ProductKindTests(unittest.TestCase):
    def test_multi_car_and_random_listings(self):
        for title in (
            "Muscle Cars USA Set B (6-Car Sealed Case)",
            "1/64 12 PK",
            "1/64 LB-WORKS 720S (chance of chase)",
        ):
            with self.subTest(title=title):
                self.assertEqual(product_kind(title), "multi_or_random")

    def test_packed_model_is_distinct_from_accessory(self):
        self.assertEqual(product_kind("Six Car Interlocking Display Case 1:64"), "accessory")
        self.assertEqual(product_kind("Carpsule 1/64 Model Car Bag Charm"), "accessory")
        self.assertEqual(
            product_kind("1/64 RWB 993 Liberty Walk with Container Packaging"), "possible_individual"
        )
        self.assertEqual(
            product_kind("1/64 Porsche 993 w/ minimal display case"), "possible_individual"
        )


class MakeEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.row = {
            "manufacturer": "Tarmac Works",
            "productCode": "T64-106-BK",
            "sourceUrl": "https://www.tarmacworks.com/products/lb-works-720s?variant=122",
            "name": "1/64 LB-WORKS 720S Black",
            "variant": "Default Title",
        }

    def proof(self, **values):
        return {
            **self.row, "name": "1/64 McLaren LB-WORKS 720S Black", "available": False, **values,
        }

    def test_requires_explicit_official_make_and_preserves_candidate_identity(self):
        self.assertEqual(corroborate_make(self.row), self.row)
        self.assertEqual(corroborate_make(self.row, [self.row]), self.row)
        enriched = corroborate_make(self.row, [self.proof()])
        self.assertEqual(enriched, {
            **self.row, "verifiedMake": "McLaren", "makeEvidence": self.row["sourceUrl"],
        })
        self.assertNotIn("verifiedMake", self.row)

    def test_porsche_and_toyota_named_in_product_context(self):
        examples = (
            ("1/64 RWB 993 Furusato", "1/64 RWB Porsche 993 Furusato", "Porsche"),
            ("1/64 VERTEX Ridge TE3005 Soarer", "1/64 VERTEX Ridge TE3005 Toyota Soarer", "Toyota"),
        )
        for title, proof_title, make in examples:
            with self.subTest(title=title):
                enriched = corroborate_make({**self.row, "name": title}, [self.proof(name=proof_title)])
                self.assertEqual(enriched["verifiedMake"], make)

    def test_exact_sku_variant_context_scale_and_safe_url_are_required(self):
        for changes in (
            {"productCode": "T64106BK"},
            {"variant": "Chase"},
            {"name": "1/64 McLaren LB-WORKS 720S White"},
            {"name": "1/64 LB-WORKS 720S Black McLaren"},
            {"name": "1/43 McLaren LB-WORKS 720S Black"},
            {"sourceUrl": self.row["sourceUrl"].replace("variant=122", "variant=123")},
            {"sourceUrl": self.row["sourceUrl"].replace("variant=122", "variant=122&variant=123")},
            {"sourceUrl": self.row["sourceUrl"].replace("tarmacworks.com", "tarmacworks.com.example.org")},
            {"sourceUrl": self.row["sourceUrl"].replace("https://", "http://")},
            {"sourceUrl": self.row["sourceUrl"].replace("https://", "https://user@")},
            {"sourceUrl": "https://www.tarmacworks.com/collections/?variant=122"},
        ):
            with self.subTest(changes=changes):
                self.assertEqual(corroborate_make(self.row, [self.proof(**changes)]), self.row)

    def test_support_from_an_independent_retailer_and_conflicting_claims(self):
        retailer = self.proof(sourceUrl="https://www.modelcarworld.com/en/prod/1007872/mclaren-720s")
        enriched = corroborate_make(self.row, [retailer])
        self.assertEqual(enriched["makeEvidence"], retailer["sourceUrl"])
        conflict = self.proof(name="1/64 Porsche LB-WORKS 720S Black")
        self.assertEqual(corroborate_make(self.row, [retailer, conflict]), self.row)
        self.assertEqual(corroborate_make(self.row, [conflict, retailer]), self.row)

    def test_special_edition_needs_matching_variant_label(self):
        row = {**self.row, "name": self.row["name"] + " Special Edition"}
        proof = self.proof(name=self.proof()["name"] + " Special Edition")
        self.assertEqual(corroborate_make(row, [proof]), row)
        row["variant"] = proof["variant"] = "Black Special Edition"
        self.assertEqual(corroborate_make(row, [proof])["verifiedMake"], "McLaren")

    def test_existing_make_evidence_is_preserved(self):
        row = {**self.row, "verifiedMake": "McLaren", "makeEvidence": "https://existing.example/model"}
        self.assertEqual(corroborate_make(row, [self.proof()]), row)


if __name__ == "__main__":
    unittest.main()
