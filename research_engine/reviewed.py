"""Recheck human-reviewed retailer title differences for an exact product variant."""

import json
from urllib.parse import parse_qs, urlsplit, urlunsplit

from .shopify import norm, variant_label


def reviewed_pair(review, observations, fetch, wholesale_record):
    """Fail closed if any observation disagrees with the reviewed source, title or variant."""
    sources = review["sources"]
    if not observations or set(sources) != {p["url"] for p in observations}:
        return []
    manufacturer, sku = review["manufacturer"], review["sku"]
    by_host = {}
    for proof in observations:
        url = proof["url"]
        page = urlsplit(url)
        if (page.scheme != "https" or page.hostname is None or page.username or page.password
                or proof["manufacturer"] != norm(manufacturer) or proof["sku"].casefold() != sku.casefold()
                or proof["title"] != sources[url] or variant_label(proof["variant_title"])):
            return []
        by_host[page.hostname.removeprefix("www.")] = proof
    if len(by_host) < 2 or len(by_host) != len(sources):
        return []
    for host, proof in by_host.items():
        url = proof["url"]
        if host == "diecastmodelswholesale.com":
            product = wholesale_record(fetch(url).decode(), manufacturer, proof["title"])
            if not product or product["sku"].casefold() != sku.casefold():
                return []
        elif host in {"modelcarshouston.com", "anthonysdiecasts.com.au"}:
            page = urlsplit(url)
            ids = parse_qs(page.query).get("variant", [])
            endpoint = urlunsplit((page.scheme, page.netloc, page.path + ".js", "", ""))
            product = json.loads(fetch(endpoint))
            if norm(product.get("vendor")) != norm(manufacturer) or product.get("title") != proof["title"]:
                return []
            matches = [v for v in product["variants"] if str(v.get("sku", "")).casefold() == sku.casefold()]
            if len(matches) != 1 or ids != [str(matches[0]["id"])] or variant_label(matches[0].get("title")):
                return []
        else:
            return []
    # Preserve both original titles and URLs in the publication evidence.
    proofs = list(by_host.values())
    return [dict(proof, model=proofs[0]["model"]) for proof in proofs]
