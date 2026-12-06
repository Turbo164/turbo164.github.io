"""Load the pinned V7 shadow checkpoint as research evidence."""

import hashlib
import io
import json
import os
import zipfile
from pathlib import Path


ARTIFACT_ID = "15966476420"
SHADOW_RUN_ID = "47599995901"
BASELINE_RUN_ID = "47596080308"
CATALOG_COMMIT = "f73942a40822bf24a4464325880f33f593620a07"
CATALOG_COUNT = 609
PAIRED_ROUNDS = 24
ARCHIVE_SHA256 = "b7c53f3a6ffc663cd42669b4160fe64fdc500f08f9d33189631379e660ec7a46"
DEFAULT_ARCHIVE = Path(os.environ.get("TURBO164_V7_ARCHIVE", "v7-final.zip"))
_MEMBERS = {"state": "v7-state.json", "report": "v7-report.json", "paired": "v7-paired.json"}


def load_v7_archive(path=DEFAULT_ARCHIVE):
    """Return the full V7 state, report and paired ledger. Treat records as research only."""
    content = Path(path).read_bytes()
    if hashlib.sha256(content).hexdigest() != ARCHIVE_SHA256:
        raise ValueError(f"V7 artifact {ARTIFACT_ID} checksum does not match the pinned archive")

    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        if sorted(archive.namelist()) != sorted(_MEMBERS.values()):
            raise ValueError("Unexpected V7 archive members")
        bundle = {key: json.loads(archive.read(name)) for key, name in _MEMBERS.items()}

    _validate(bundle)
    return bundle


def _validate(bundle):
    state = bundle["state"]
    report = bundle["report"]
    ledger = bundle["paired"]
    if (
        not isinstance(ledger, list)
        or len(ledger) != PAIRED_ROUNDS
        or any(not isinstance(pair, dict) or pair.get("round") != number
               for number, pair in enumerate(ledger, 1))
        or any(
            not all(isinstance(pair.get(key), str) and pair[key].isdecimal() for pair in ledger)
            or len({pair[key] for pair in ledger}) != len(ledger)
            for key in ("v6_run", "v7_run")
        )
    ):
        raise ValueError("Invalid V7 paired ledger")

    final_pair = ledger[-1]
    if (
        final_pair.get("v7_run") != SHADOW_RUN_ID
        or final_pair.get("v6_run") != BASELINE_RUN_ID
        or final_pair.get("master_sha") != CATALOG_COMMIT
    ):
        raise ValueError("V7 paired ledger does not match the pinned runs and catalog")

    if (
        not isinstance(state, dict)
        or not isinstance(report, dict)
        or report.get("master_count") != CATALOG_COUNT
        or report.get("mode") != "shadow"
        or report.get("published") != 0
        or report.get("engine_version") != "7.1"
        or final_pair.get("v7_engine_version") != report["engine_version"]
        or final_pair.get("v7_extracted_this_round") != report.get("extracted")
        or state.get("round") != report.get("round")
    ):
        raise ValueError("V7 shadow report metadata does not match the checkpoint and paired ledger")

    observations = state.get("candidates")
    candidates = report.get("shadow_candidates")
    if (
        not isinstance(observations, dict)
        or len(observations) != report.get("stored_observations")
        or not isinstance(candidates, list)
        or len(candidates) != final_pair.get("v7_shadow_candidate_pool")
        or not all(isinstance(record, dict) for record in observations.values())
        or any(not isinstance(candidate, dict) or candidate not in observations.values()
               for candidate in candidates)
    ):
        raise ValueError("V7 retained candidates do not match the stored observations")
