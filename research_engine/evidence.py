"""Conservative screening and make corroboration for 1:64 product evidence."""

import re
from urllib.parse import parse_qs, urlsplit

from .shopify import HOSTS


_MULTI_OR_RANDOM = re.compile(
    r"\b(?:\d+|two|three|four|five|six|twelve)[ -]+(?:cars?|packs?|pieces?|vehicles?)\b"
    r"|\b(?:multi[ -]?pack|assortment|bundle|sealed case|set of|case of|mystery|random|chance)\b"
    r"|\b\d+\s*(?:pk|pcs)\b",
    re.IGNORECASE,
)
_ACCESSORY = re.compile(r"\b(?:bag charm|(?:interlocking )?display case)\b", re.IGNORECASE)
_WITH = re.compile(r"\b(?:with\s+|w/\s*)", re.IGNORECASE)
_SCALE = re.compile(r"(?<!\d)1\s*[:/]\s*(\d{1,3})(?!\d)")
_EDITION = re.compile(
    r"\b(?:chase|exclusive|special edition|limited edition|anniversary|black tire edition|blister)\b",
    re.IGNORECASE,
)

# Each entry pairs a narrowly scoped model clue with evidence that spells out its make.
_MAKE_PATTERNS = {
    "McLaren": (r"720s", r"mclaren (?:lb works )?720s|lb works mclaren 720s"),
    "Porsche": (r"rwb 993", r"porsche rwb 993|rwb porsche 993"),
    "Toyota": (r"soarer|supra a90", r"toyota (?:vertex ridge te\d+ )?soarer|toyota supra a90"),
    "Nissan": (
        r"nismo gt r|skyline er34|silvia s\s*14",
        r"nissan (?:nismo gt r|skyline er34|silvia s\s*14)",
    ),
    "Chevrolet": (r"corvette z06", r"chevrolet corvette z06"),
    "Eagle": (r"talon tsi", r"eagle talon tsi"),
}
_STRUCTURED_HOSTS = {
    "minigt": "minigt.tsm-models.com", "inno64": "inno-models.com", "arbox": "armodel.com.cn",
    "poprace": "poprace.net", "ignitionmodel": "ig-model.com", "greenlight": "greenlightcollectibles.com",
    "m2machines": "m2machines.com", "tiny": "tiny.com.hk",
}
_DEFAULT_VARIANTS = {"", "default title", "regular", "standard"}


def product_kind(title):
    """Screen titles for clear accessories and multi-car or randomized products."""
    if _ACCESSORY.search(_WITH.split(title, maxsplit=1)[0]):
        return "accessory"
    if _MULTI_OR_RANDOM.search(title):
        return "multi_or_random"
    return "possible_individual"


def _wording(value):
    return " ".join(str(value or "").casefold().split())


def _title_key(title):
    return " ".join(re.findall(r"[^\W_]+", title.casefold()))


def _has(words, pattern):
    return re.search(rf"\b(?:{pattern})\b", words) is not None


def _variant_key(row):
    variant = _wording(row.get("variant"))
    return "" if variant in _DEFAULT_VARIANTS else variant


def _https_url(value):
    try:
        url = urlsplit(value or "")
        if url.scheme == "https" and url.hostname and not url.username and not url.password:
            if url.port in (None, 443):
                return url
    except (TypeError, ValueError):
        pass
    return None


def _variant_id(url):
    values = parse_qs(url.query, keep_blank_values=True).get("variant", [])
    if len(values) == 1 and re.fullmatch(r"[0-9]+", values[0]):
        return values[0]
    return None


def _product_source(brand, url, reference):
    host = url.hostname.removeprefix("www.")
    if HOSTS.get(brand) == host:
        return bool(re.fullmatch(r"/products/[A-Za-z0-9_-]+/?", url.path) and _variant_id(url))
    if _STRUCTURED_HOSTS.get(brand) == host:
        return bool(re.search(r"/(?:products?|item|detail|p)/[^/]+", url.path))
    # This retailer already provides product-specific make evidence in the production workflow.
    return (host == "modelcarworld.com" and host != reference.hostname.removeprefix("www.")
            and bool(re.fullmatch(r"/(?:[a-z]{2}/)?prod/[0-9]+/[^/]+/?", url.path)))


def _same_link_variant(url, reference):
    if url.hostname.removeprefix("www.") != reference.hostname.removeprefix("www."):
        return True
    return url.path.rstrip("/") == reference.path.rstrip("/") and _variant_id(url) == _variant_id(reference)


def corroborate_make(row, evidence=()):
    """Return a copy of a candidate with a make only when exact product evidence supports it."""
    enriched = dict(row)
    if row.get("verifiedMake") or row.get("makeEvidence"):
        return enriched
    title = str(row.get("name") or "")
    brand = re.sub(r"[^a-z0-9]", "", _wording(row.get("manufacturer")))
    sku = _wording(row.get("productCode"))
    url = _https_url(row.get("sourceUrl"))
    variant = _variant_key(row)
    if not (brand and sku and url and product_kind(f"{title} {variant}") == "possible_individual"
            and set(_SCALE.findall(f"{title} {variant}")) == {"64"}):
        return enriched

    words = _title_key(title)
    if any(_has(words, re.escape(make.casefold())) for make in _MAKE_PATTERNS):
        return enriched
    suggested = [(make, context) for make, (clue, context) in _MAKE_PATTERNS.items() if _has(words, clue)]
    if len(suggested) != 1:
        return enriched
    make, explicit_context = suggested[0]
    make_word = re.compile(rf"\b{re.escape(make.casefold())}\b")
    special = {match.casefold() for match in _EDITION.findall(title)}
    if not special <= {match.casefold() for match in _EDITION.findall(variant)}:
        return enriched

    sources = set()
    for item in evidence or ():
        if (_wording(item.get("manufacturer")) != _wording(row.get("manufacturer"))
                or _wording(item.get("productCode")) != sku or _variant_key(item) != variant):
            continue
        link = _https_url(item.get("sourceUrl"))
        if not link or not _product_source(brand, link, url):
            continue
        proof_title = str(item.get("name") or "")
        proof_words = _title_key(proof_title)
        if (product_kind(f"{proof_title} {variant}") != "possible_individual"
                or set(_SCALE.findall(f"{proof_title} {variant}")) != {"64"}
                or _title_key(make_word.sub("", proof_words)) != words
                or not _same_link_variant(link, url)):
            return enriched
        if _has(proof_words, explicit_context):
            sources.add(item["sourceUrl"])
    if sources:
        enriched.update(verifiedMake=make, makeEvidence=min(sources))
    return enriched
