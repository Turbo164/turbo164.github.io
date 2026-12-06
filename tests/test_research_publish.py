import contextlib
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from research_engine.publish import main


class ReadOnlyPublicationTests(unittest.TestCase):
    def test_dry_run_uses_same_gate_without_touching_catalog(self):
        official = {
            "manufacturer": "Auto World",
            "productCode": "T164-TEST-EAGLE",
            "sourceUrl": "https://www.autoworldstore.com/products/test-eagle?variant=7654321",
            "method": "official-exact-v63",
            "name": "1:64 Eagle Talon TSi Blue",
            "variant": "Default Title",
        }
        rows = [
            official,
            {**official, "productCode": "T164-TEST-UNVERIFIED", "method": None},
            {**official, "productCode": "T164-TEST-SET", "name": "1:64 Eagle Talon TSi 2-Car Pack",
             "sourceUrl": official["sourceUrl"] + "2"},
            {**official, "productCode": "T164-TEST-AMBIG", "name": "1:64 Eagle Blue",
             "sourceUrl": official["sourceUrl"] + "3"},
            {**official, "productCode": "T164-TEST-CONFLICT", "sourceUrl": official["sourceUrl"] + "4"},
        ]
        catalog = Path("catalog.json").read_bytes()
        head = subprocess.check_output(["git", "rev-parse", "HEAD"])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "final-publication-review.json").write_text(json.dumps(rows), encoding="utf-8")
            (root / "cross-publication-review.json").write_text("[]", encoding="utf-8")
            (root / "official-sku-conflicts.json").write_text('[["autoworld", "t164testconflict"]]', encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                main(["--dry-run", "--research-dir", directory])
            report = json.loads((root / "publication-result.json").read_text(encoding="utf-8"))
        self.assertEqual(report["published"], 0)
        self.assertEqual(report["eligible"], 1)
        self.assertEqual(report["eligible_additions"][0]["vehicleMake"], "Eagle")
        self.assertEqual(
            {row["reason"] for row in report["candidate_decisions"]},
            {"missing approved exact product evidence", "multi_or_random", "vehicle make absent or ambiguous",
             "conflicting candidate identities"},
        )
        self.assertEqual(Path("catalog.json").read_bytes(), catalog)
        self.assertEqual(subprocess.check_output(["git", "rev-parse", "HEAD"]), head)


if __name__ == "__main__":
    unittest.main()
