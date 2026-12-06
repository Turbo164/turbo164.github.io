"""Recheck archived V7 leads with the normal exact-product verifier."""

import argparse
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import time
from urllib import error, request, robotparser
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

from .evidence import product_kind
from .legacy import (
    ARCHIVE_SHA256, ARTIFACT_ID, CATALOG_COMMIT, DEFAULT_ARCHIVE, SHADOW_RUN_ID,
    load_v7_archive,
)
from .shopify import SKU, exact_official, norm, official_product_open, official_variants, variant_label


def replay(archive, catalog, fetch, *, checked, start=0, limit=None, deadline=None, retained_only=False):
    retained = archive["report"]["shadow_candidates"]
    retained_ids = {row["id"] for row in retained}
    observations = archive["state"]["candidates"].values()
    rows = retained + ([] if retained_only else [row for row in observations if row["id"] not in retained_ids])
    catalog_keys = {
        (norm(item.get("manufacturer")), norm(item[field]))
        for item in catalog for field in ("number", "productCode") if item.get(field)
    }
    attempts = 0
    next_start = start
    decisions = []
    candidates = []
    conflicts = set()
    for step in range(len(rows)):
        index = (start + step) % len(rows)
        row = rows[index]
        brand, sku, url = row["manufacturer"], row["productCode"], row["sourceUrl"]
        decision = {
            "id": row["id"], "manufacturer": brand, "sku": sku, "title": row["name"],
            "source": url, "retained": row["id"] in retained_ids,
        }
        kind = product_kind(f"{row['name']} {row['variant']}")
        if (norm(brand), norm(sku)) in catalog_keys:
            reason = "existing catalog SKU"
        elif kind != "possible_individual":
            reason = kind
        elif not SKU.fullmatch(sku) or not exact_official(brand, url):
            reason = "missing supported exact variant identity"
        elif fetch is None or (limit is not None and attempts >= limit) or (deadline and time.monotonic() >= deadline):
            reason = "pending live recheck"
        else:
            attempts += 1
            next_start = (index + 1) % len(rows)
            try:
                matches = official_variants(brand, sku, url, fetch, checked)
            except (OSError, ValueError, RuntimeError) as exc:
                reason = "source unavailable"
                decision["error"] = str(exc)
            else:
                variant_id = parse_qs(urlsplit(url).query)["variant"]
                if len(matches) != 1:
                    reason = "exact SKU missing or ambiguous at source"
                    if len(matches) > 1:
                        conflicts.add((norm(brand), norm(sku)))
                else:
                    match = matches[0]
                    if (
                        parse_qs(urlsplit(match["sourceUrl"]).query)["variant"] != variant_id
                        or norm(match["name"]) != norm(row["name"])
                        or variant_label(match["variant"]) != variant_label(row["variant"])
                    ):
                        reason = "product title or exact variant changed"
                    else:
                        reason = "live exact match for publication review"
                        candidates.append({**match, "v7Observation": row["id"]})
        decisions.append({**decision, "reason": reason})
    report = {
        "artifact_id": ARTIFACT_ID,
        "archive_sha256": ARCHIVE_SHA256,
        "shadow_run": SHADOW_RUN_ID,
        "archive_catalog_commit": CATALOG_COMMIT,
        "checked": checked,
        "archived_observations": len(observations),
        "retained_candidates": len(retained),
        "migrated_leads": len(archive["state"]["legacy_leads"]),
        "pairs": len(archive["paired"]),
        "attempts": attempts,
        "counts": dict(Counter(row["reason"] for row in decisions)),
        "decisions": decisions,
        "conflicting_exact_codes": sorted(conflicts),
        "next_start": next_start,
    }
    return candidates, report


def rehearsal_fetch():
    """Read public product endpoints for the local rehearsal with robots checks."""
    agent = "Turbo164Research/1.0 (+https://turbo164.github.io/)"
    policies = {}
    last_request = {}

    def fetch(url):
        page = urlsplit(url)
        origin = f"{page.scheme}://{page.netloc}"
        if origin not in policies:
            rules = robotparser.RobotFileParser(origin + "/robots.txt")
            try:
                with request.urlopen(request.Request(rules.url, headers={"User-Agent": agent}), timeout=12) as response:
                    rules.parse(response.read(1_000_000).decode("utf-8", "replace").splitlines())
            except error.HTTPError as exc:
                if exc.code != 404:
                    raise
                rules.allow_all = True
            policies[origin] = rules
        rules = policies[origin]
        if not rules.can_fetch(agent, url):
            raise RuntimeError("robots disallows")
        delay = max(2, rules.crawl_delay(agent) or 0)
        time.sleep(max(0, last_request.get(origin, 0) + delay - time.monotonic()))
        last_request[origin] = time.monotonic()
        with official_product_open(request.Request(url, headers={"User-Agent": agent}), timeout=12) as response:
            return response.read(8_000_000)

    return fetch


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--archive", type=Path, default=DEFAULT_ARCHIVE)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--all-observations", action="store_true")
    args = parser.parse_args()
    candidates, report = replay(
        load_v7_archive(args.archive), json.loads(args.catalog.read_text(encoding="utf-8")),
        rehearsal_fetch() if args.live else None,
        checked=datetime.now(ZoneInfo("Asia/Bangkok")).isoformat(),
        retained_only=not args.all_observations,
    )
    args.output.mkdir(parents=True, exist_ok=True)
    for name, data in (
        ("final-publication-review.json", candidates),
        ("cross-publication-review.json", []),
        ("official-sku-conflicts.json", report["conflicting_exact_codes"]),
        ("v7-research-replay.json", report),
    ):
        (args.output / name).write_text(json.dumps(data, indent=2), encoding="utf-8")
    print(json.dumps({key: value for key, value in report.items() if key != "decisions"}))


if __name__ == "__main__":
    main()
