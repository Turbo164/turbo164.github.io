"""Exact manufacturer product verification used by discovery and V7 replay."""

import json
import re
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, build_opener
from urllib.parse import parse_qs, urlsplit, urlunsplit


HOSTS = {
    "tarmacworks": "tarmacworks.com",
    "kaidohouse": "kaidohouse.com",
    "autoworld": "autoworldstore.com",
    "johnnylightning": "autoworldstore.com",
}
SKU = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{2,60}")


class OfficialProductRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        original = urlsplit(req.full_url)
        target = urlsplit(newurl)
        if target.scheme != "https" or target.netloc != original.netloc:
            raise HTTPError(newurl, code, "official product left its HTTPS origin", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


official_product_open = build_opener(OfficialProductRedirect).open


def norm(value):
    return re.sub(r"[^a-z0-9]", "", str(value or "").casefold())


def variant_label(value):
    label = str(value or "").strip().casefold()
    return "" if label in ("", "default title", "regular", "standard") else label


def official_product(brand, url):
    page = urlsplit(url)
    return (
        page.scheme == "https"
        and page.hostname
        and page.hostname.removeprefix("www.") == HOSTS.get(norm(brand))
        and page.netloc in (page.hostname, page.hostname + ":443")
        and re.fullmatch(r"/products/[^/]+", page.path)
    )


def exact_official(brand, url):
    variant_ids = parse_qs(urlsplit(url).query, keep_blank_values=True).get("variant", [])
    return bool(
        official_product(brand, url)
        and len(variant_ids) == 1
        and re.fullmatch(r"[0-9]+", variant_ids[0])
    )


def official_variants(brand, sku, url, fetch, checked):
    if not official_product(brand, url):
        return []
    page = urlsplit(url)
    endpoint = urlunsplit((page.scheme, page.netloc, page.path + ".js", "", ""))
    product = json.loads(fetch(endpoint))
    if not isinstance(product, dict) or not isinstance(product.get("variants"), list):
        raise ValueError("invalid official product response")
    if norm(product.get("vendor")) != norm(brand):
        return []
    title = str(product.get("title") or "").strip()
    matches = []
    for variant in product["variants"]:
        if not isinstance(variant, dict):
            raise ValueError("invalid official product variant")
        label = str(variant.get("title") or "").strip()
        variant_id = str(variant.get("id") or "")
        description = f"{title} {label}"
        if (
            str(variant.get("sku") or "").strip().casefold() != sku.casefold()
            or not re.fullmatch(r"[0-9]+", variant_id)
            or set(re.findall(r"(?<!\d)1\s*[:/]\s*(\d{1,3})(?!\d)", description)) != {"64"}
            or re.search(r"\b(bundle|combo|multipack|assortment|trading.card|gift.set|set of|case of|multi.pack|2.pack|3.pack)\b", description, re.I)
        ):
            continue
        matches.append({
            "manufacturer": brand,
            "productCode": sku,
            "name": title,
            "variant": label,
            "sourceUrl": urlunsplit((page.scheme, page.netloc, page.path, "variant=" + variant_id, "")),
            "method": "official-exact-v63",
            "checked": checked,
            "verification": "Official SKU and scale matched; edition, release and identity review pending",
        })
    return matches
