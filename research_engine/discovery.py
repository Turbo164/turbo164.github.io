"""Discover exact-SKU leads across manufacturers from mixed retailer feeds."""

import json
import re

from .evidence import product_kind
from .shopify import SKU, norm

STOREFRONTS = (
    "https://www.modelcarshouston.com",
    "https://www.anthonysdiecasts.com.au",
)
SCALE = re.compile(r"(?<!\d)1\s*[:/]\s*(\d{1,3})(?!\d)")
ACCESSORIES = re.compile(r"\b(?:diorama|garage scene|wheel set|figure|figurine|trailer only|additional trailer|display base)\b", re.I)


def identity(brand, sku):
    name = norm(brand)
    if name == "innomodels":
        name = "inno64"
    return name, norm(sku)


def discover(rows, catalog, state, fetch, checked, log):
    """Refresh the front page and advance a separate archive cursor for each store."""
    known_urls = {r["Source URL"] for r in rows}
    known = {identity(r["Manufacturer"], r["Product Code"]) for r in rows}
    catalog_keys = {identity(r.get("manufacturer"), r.get(field))
                    for r in catalog for field in ("number", "productCode") if r.get(field)}
    cursors = state.setdefault("mixed_store_pages", {})
    for store in STOREFRONTS:
        new = set()
        added = 0
        for page in (1, max(2, int(cursors.get(store, 2)))):
            try:
                products = json.loads(fetch(f"{store}/products.json?limit=250&page={page}"))["products"]
                if not isinstance(products, list):
                    raise ValueError("invalid product feed")
            except (OSError, RuntimeError, ValueError, KeyError) as error:
                log.append([store, "fresh feed unavailable", page, str(error)])
                break
            for product in products:
                brand = str(product.get("vendor") or "").strip()
                title = str(product.get("title") or "").strip()
                handle = product.get("handle") or ""
                if not brand or not re.fullmatch(r"[\w-]+", handle) or ACCESSORIES.search(title):
                    continue
                for variant in product.get("variants") or []:
                    sku = str(variant.get("sku") or "").strip()
                    vid = str(variant.get("id") or "")
                    label = str(variant.get("title") or "")
                    description = f"{title} {label}"
                    if not SKU.fullmatch(sku) or not vid.isdigit() or set(SCALE.findall(description)) != {"64"}:
                        continue
                    if product_kind(description) != "possible_individual":
                        continue
                    key = identity(brand, sku)
                    url = f"{store}/products/{handle}?variant={vid}"
                    if key in catalog_keys or url in known_urls:
                        continue
                    if key not in known:
                        new.add(key)
                    known.add(key)
                    known_urls.add(url)
                    rows.append({"Check Date (Bangkok)": checked, "Manufacturer": brand,
                                 "Product Code": sku, "Model Name": title, "Color/Variant": label,
                                 "Source URL": url, "Image Status": "MISSING PHOTO",
                                 "GitHub Status": "NEEDS VERIFICATION", "Verification": "NEEDS VERIFICATION",
                                 "Notes": "Mixed-brand storefront listing; exact product evidence required",
                                 "First Seen Date": checked, "Last Checked Date": checked})
                    added += 1
            if page > 1:
                cursors[store] = page + 1 if len(products) == 250 else 2
        log.append([store, "new manufacturer/SKU pairs", len(new), "new source listings", added])
