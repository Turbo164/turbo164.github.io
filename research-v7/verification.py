"""Review V6.5 decisions against V7 product evidence without changing pairing metrics."""
import collections
import re

ENGINE_VERSION = '7.1'

# Model names can suggest a make. Only an explicit, consistent make on an
# official exact product record can corroborate it.
MODEL_MAKES = {
    'McLaren': r'720s',
    'Porsche': r'rwb\s+993',
    'Toyota': r'soarer|supra\s*\(a90\)',
    'Nissan': r'nismo\s+gt-r|skyline\s+er34|silvia\s*\(s\s*14\)',
    'Chevrolet': r'corvette\s+z06',
    'Eagle': r'talon\s+tsi',
}
PACK = re.compile(
    r'\b(?:\d+|two|three|four|five|six|twelve)[ -]+(?:cars?|packs?|pieces?|vehicles?)\b'
    r'|\b(?:multipack|multi-pack|assortment|bundle|sealed case|set of|case of|mystery|random|chance)\b'
    r'|\b\d+\s*(?:pk|pcs)\b', re.I
)
ACCESSORY = re.compile(r'\b(?:bag charm|(?:interlocking )?display case)\b', re.I)
EDITION = re.compile(
    r'\b(?:chase|exclusive|special edition|limited edition|anniversary|black tire edition|blister)\b',
    re.I,
)


def wording(value):
    return ' '.join(str(value or '').casefold().split())


def matches(title, expression):
    return re.search(rf'\b(?:{expression})\b', title, re.I)


def title_without_make(title):
    makes = '|'.join(map(re.escape, MODEL_MAKES))
    return wording(re.sub(rf'\b(?:{makes})\b', '', title, flags=re.I))


def product_kind(title):
    # A named model supplied with a display accessory still needs its own SKU.
    if ACCESSORY.search(re.split(r'\b(?:with|w/)\s*', title, maxsplit=1, flags=re.I)[0]):
        return 'accessory'
    if PACK.search(title):
        return 'multi_or_random'
    return 'possible_individual'


def review_decisions(decisions, observations):
    by_sku = collections.defaultdict(list)
    for record in observations:
        if record.get('evidence') in (
            'official structured record', 'official Shopify record with exact variant URL'
        ):
            by_sku[wording(record['manufacturer']), wording(record['productCode'])].append(record)

    reviewed = []
    for decision in decisions:
        title = decision['title']
        key = wording(decision['manufacturer']), wording(decision['sku'])
        kind = product_kind(title)
        suggested = {
            make for make, model in MODEL_MAKES.items()
            if matches(title, re.escape(make)) or matches(title, model)
        }
        # Preserve SKU punctuation and require the original variant-specific URL
        # and product title to agree. An unrelated color or edition is no match.
        matched = [
            record for record in by_sku[key]
            if record['sourceUrl'] == decision.get('source')
            and title_without_make(record['name']) == title_without_make(title)
            and product_kind(record['name']) == 'possible_individual'
        ]
        explicit = {
            make for make in MODEL_MAKES if any(matches(record['name'], re.escape(make)) for record in matched)
        }
        labels = {wording(record.get('variant')) for record in matched}
        special = {wording(label) for label in EDITION.findall(title)}
        if special:
            matched = [
                record for record in matched
                if record['evidence'] == 'official Shopify record with exact variant URL'
                and re.search(r'[?&]variant=\d+(?:&|$)', record['sourceUrl'])
                and special <= {wording(label) for label in EDITION.findall(record.get('variant') or '')}
            ]
        verified = kind == 'possible_individual' and bool(matched) and len(labels) == 1
        reviewed.append({
            'sku': decision['sku'], 'manufacturer': decision['manufacturer'], 'title': title,
            'prior_reason': decision['reason'], 'product_kind': kind,
            'suggested_vehicle_makes': sorted(suggested) if kind == 'possible_individual' else [],
            'corroborated_vehicle_make': next(iter(explicit)) if verified and len(explicit) == 1
            and explicit == suggested else None,
            'exact_product_evidence': sorted({record['sourceUrl'] for record in matched}) if verified else [],
        })
    return reviewed
