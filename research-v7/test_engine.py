import tempfile
import unittest
import json
from datetime import datetime, timedelta, timezone
from email.message import Message
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError

import engine
from paired import pair
from verification import product_kind, review_decisions


class Response(BytesIO):
    def __init__(self, url, body, content_type):
        super().__init__(body.encode())
        self.url = url
        self.headers = Message()
        self.headers['Content-Type'] = content_type

    def geturl(self):
        return self.url


class RecoveryTests(unittest.TestCase):
    def test_two_rounds_recover_and_retain_candidates(self):
        root = 'https://example.com'
        base = root + '/collections/removed'
        fallback = root + '/collections/models'
        requested = []

        def open_page(request, timeout):
            url = request.full_url
            requested.append(url)
            if url.endswith('/robots.txt'):
                return Response(url, 'User-agent: *\nDisallow: /private\n', 'text/plain')
            if url == base:
                raise HTTPError(url, 404, 'Not Found', None, None)
            if url in (fallback, root + '/collections'):
                return Response(url, '''<script type="application/ld+json">
                    {"@type":"ProductGroup","name":"1:64 Ford GT","brand":"Example",
                     "hasVariant":[{"@type":"Product","sku":"AB-1","color":"Red"},
                                   {"@type":"Product","sku":"AB1","color":"Blue"}]}
                    </script>''', 'text/html')
            self.fail(f'Unexpected fetch: {url}')

        seeds = [{'brand': 'Example', 'url': base,
                  'fallbacks': ['/private', 'https://external.example/', '/collections/models']}]
        with patch.object(engine.ur, 'build_opener', return_value=Mock(open=open_page)), patch.object(engine.time, 'sleep'):
            first, state = engine.run([{'id': 'master'}], seeds, {})
            second, _ = engine.run([{'id': 'master'}], seeds, state)
        self.assertEqual(requested.count(base), 1)
        self.assertEqual(len(first['shadow_candidates']), 2)
        self.assertEqual(first['shadow_candidates'], second['shadow_candidates'])
        self.assertEqual(second['extracted'], 0)

    def test_bulk_feed_preserves_variant_and_sku(self):
        feed = {'products': [{'handle': 'ford-gt', 'vendor': 'Example', 'title': '1:64 Ford GT',
                              'variants': [{'id': 1, 'sku': 'AB-1', 'title': 'Red'},
                                           {'id': 2, 'sku': 'AB-1', 'title': 'Blue'}]}]}
        records = list(engine.shopify_products(feed, 'https://example.com/collections/v', 'Example'))
        remaining, _ = engine.compare(records, [{'id': 'old', **{
            'manufacturer': 'Example', 'number': 'AB-1', 'variant': 'Red'}}])
        self.assertEqual([r['variant'] for r in remaining], ['Blue'])
        self.assertTrue(remaining[0]['sourceUrl'].endswith('?variant=2'))
        self.assertEqual(len({r['id'] for r in records}), 2)

    def test_shopify_detail_filters_bad_links_and_honors_robots(self):
        root = 'https://example.com'
        base = root + '/collections/models'
        pages = {
            root + '/robots.txt': ('User-agent: *\nDisallow: /products/blocked.js\n', 'text/plain'),
            base + '/products.json?limit=250&page=1': ('{"products":[]}', 'application/json'),
            base: ('<a href="twitter.com/example">Social</a>'
                   '<a href="/products/valid">Car</a><a href="/products/blocked">Car</a>', 'text/html'),
            root + '/products/valid.js': (json.dumps({
                'vendor': 'Example', 'title': '1:64 Ford GT',
                'variants': [{'id': 1, 'sku': 'AB-1', 'title': 'Red'}],
            }), 'application/json'),
            root + '/products/valid': ('', 'text/html'),
            root + '/products/blocked': ('', 'text/html'),
        }

        def open_page(request, timeout):
            body, kind = pages[request.full_url]
            return Response(request.full_url, body, kind)

        with patch.object(engine.ur, 'build_opener', return_value=Mock(open=open_page)), patch.object(engine.time, 'sleep'):
            result = engine.crawl({'brand': 'Example', 'url': base, 'shopify': True}, {}, 8)
        self.assertEqual([record['productCode'] for record in result['records']], ['AB-1'])
        self.assertEqual(result['errors'], [])

    def test_unverified_backlog_is_idempotent(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'backlog.csv'
            path.write_text('Manufacturer,Product Code,Model Name,Color/Variant,Source URL\n'
                            'Example,ABC,Car,Red,https://example.com/car\n', encoding='utf-8')
            state = {}
            engine.import_backlog(path, state)
            engine.import_backlog(path, state)
        self.assertEqual(len(state['legacy_leads']), 1)
        self.assertEqual(engine.migrate(state)['candidates'], {})

    def test_rotation_reaches_all_sources_on_shared_host(self):
        seeds = [{'brand': str(i), 'url': f'https://example.com/{i}'} for i in range(5)]
        state = {}
        with patch.object(engine, 'crawl', return_value=None) as crawl:
            crawl.side_effect = lambda *args: dict(records=[], attempts=1, errors=[], recoveries={})
            for _ in seeds:
                _, state = engine.run([{'id': 'master'}], seeds, state)
        self.assertEqual(set(state['sources']), {s['url'] for s in seeds})

    def test_pairs_require_fresh_unique_baseline_and_matching_catalog(self):
        now = datetime.now(timezone.utc)
        coverage = {
            'version': '6.5', 'research_status': 'completed', 'publication_step_outcome': 'success',
            'catalog_master_commit': 'master', 'run_id': 'baseline',
            'report_completed_at': (now - timedelta(hours=1)).isoformat(),
        }
        report = {'sources': {'example': {'attempts': 1}}, 'extracted': 0, 'shadow_candidates': []}
        baseline = [{'coverage': coverage}]
        self.assertEqual(pair(report, baseline, [], 'new-master', 'shadow', now), [])
        self.assertEqual(pair(report, baseline, [], 'master', 'shadow', now + timedelta(hours=4)), [])
        ledger = pair(report, baseline, [], 'master', 'shadow', now)
        self.assertEqual(ledger[0]['round'], 1)
        self.assertEqual(ledger[0]['v7_engine_version'], '7.0')
        self.assertEqual(pair(report, baseline, ledger, 'master', 'other', now), ledger)


class EvidenceTests(unittest.TestCase):
    def review(self, title, official_title=None, variant='Default Title', official_sku='AB-1'):
        url = 'https://example.com/products/car?variant=1'
        decision = {'title': title, 'sku': 'AB-1', 'manufacturer': 'Example',
                    'reason': 'vehicle make absent or ambiguous', 'source': url}
        observation = {'name': official_title or title, 'productCode': official_sku,
                       'manufacturer': 'Example', 'sourceUrl': url, 'variant': variant,
                       'evidence': 'official Shopify record with exact variant URL'}
        return review_decisions([decision], [observation])[0]

    def test_model_aliases_are_suggestions_until_officially_corroborated(self):
        for title, make, official in (
            ('1/64 LB-WORKS 720S Black', 'McLaren', '1/64 LB-WORKS McLaren 720S Black'),
            ('1/64 RWB 993 Furusato', 'Porsche', '1/64 RWB Porsche 993 Furusato'),
            ('1/64 Vertex Ridge TE3005 Soarer', 'Toyota', '1/64 Vertex Ridge TE3005 Toyota Soarer'),
        ):
            with self.subTest(title=title):
                inferred = self.review(title)
                self.assertEqual(inferred['suggested_vehicle_makes'], [make])
                self.assertIsNone(inferred['corroborated_vehicle_make'])
                self.assertEqual(self.review(title, official)['corroborated_vehicle_make'], make)

    def test_conflicting_make_and_neighboring_sku_do_not_corroborate(self):
        title = '1/64 LB-WORKS 720S Black'
        self.assertIsNone(self.review(title, '1/64 LB-WORKS Toyota 720S Black')['corroborated_vehicle_make'])
        self.assertEqual(self.review(title, official_sku='AB1')['exact_product_evidence'], [])
        self.assertEqual(self.review(title, title.replace('Black', 'White'))['exact_product_evidence'], [])

    def test_multi_car_and_accessory_titles(self):
        self.assertEqual(product_kind('Muscle Cars USA Set B (6-Car Sealed Case)'), 'multi_or_random')
        self.assertEqual(product_kind('Six Car Interlocking Display Case 1:64'), 'accessory')
        self.assertEqual(product_kind('1/64 RWB 993 Liberty Walk with Container Packaging'), 'possible_individual')
        self.assertEqual(product_kind('Johnny Lightning Monkeemobile w/Tin display'), 'possible_individual')

    def test_special_edition_requires_exact_variant_label(self):
        title = '1/64 Toyota Soarer Special Edition'
        self.assertEqual(self.review(title, variant='Chrome Red')['exact_product_evidence'], [])
        self.assertTrue(self.review(title, variant='Chrome Red Special Edition')['exact_product_evidence'])


if __name__ == '__main__':
    unittest.main()
