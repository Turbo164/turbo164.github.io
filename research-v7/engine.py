"""V7 shadow engine: factual evidence, durable strategy, no production writes."""
import argparse, collections, concurrent.futures, csv, hashlib, json, pathlib, re, time
import urllib.parse as up
import urllib.request as ur
import urllib.robotparser as rp
from urllib.error import HTTPError, URLError
from html.parser import HTMLParser

from verification import ENGINE_VERSION

def norm(s): return re.sub(r'[^a-z0-9]+','',str(s).lower())
def host(u): return (up.urlsplit(u).hostname or '').removeprefix('www.')
def origin(u):
    parsed = up.urlsplit(u)
    return parsed.scheme, parsed.netloc


def exact(value):
    return ' '.join(str(value or '').casefold().split())


def identity(record):
    variant = exact(record.get('variant') or record.get('editionType'))
    return exact(record.get('manufacturer')), variant if variant not in (
        'regular', 'default title', 'standard', 'unverified') else ''


def candidate_id(record):
    key = (*identity(record), exact(record['productCode']))
    return 'v7-' + hashlib.sha256(json.dumps(key).encode()).hexdigest()[:32]
def useful(u):
    p=up.urlsplit(u)
    return p.scheme=='https' and bool(p.hostname) and not p.username and not re.search(r'\.(?:jpg|jpeg|png|gif|webp|svg|pdf|zip|mp4|css|js)$|/(?:cart|basket|checkout|login|account)(?:/|$)',p.path,re.I)
class Page(HTMLParser):
    def __init__(self):
        super().__init__(); self.links=[]; self.products=[]; self.ld=False; self.buf=[]; self.href=None; self.label=[]
    def handle_starttag(self,t,a):
        a=dict(a)
        if t=='script' and a.get('type')=='application/ld+json': self.ld=True;self.buf=[]
        if t=='a': self.href=a.get('href');self.label=[]
    def handle_data(self,d):
        if self.ld:self.buf.append(d)
        if self.href:self.label.append(d)
    def handle_endtag(self,t):
        if t=='script' and self.ld:
            self.ld=False
            try:self.walk(json.loads(''.join(self.buf)))
            except (ValueError,TypeError):pass
        if t=='a' and self.href:
            self.links.append((self.href,' '.join(self.label)));self.href=None
    def walk(self,o):
        if isinstance(o,list):
            for x in o:self.walk(x)
        elif isinstance(o,dict):
            types = o.get('@type', [])
            if types == 'Product' or (isinstance(types, list) and 'Product' in types):
                self.products.append(o)
            if 'hasVariant' in o:
                children = o['hasVariant']
                for child in children if isinstance(children, list) else [children]:
                    if isinstance(child, dict):
                        self.walk({
                            'name': o.get('name'), 'brand': o.get('brand'),
                            'manufacturer': o.get('manufacturer'), 'url': o.get('url'),
                            **child,
                        })
            for k in ('@graph','itemListElement','item','mainEntity','mainEntityOfPage'):
                if k in o:self.walk(o[k])
def extract(o,source,brand):
    title=str(o.get('name') or '').strip();sku=str(o.get('sku') or '').strip()
    vendor=o.get('brand') or o.get('manufacturer') or ''
    if isinstance(vendor,dict):vendor=vendor.get('name','')
    if not vendor or norm(vendor)!=norm(brand):return None
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._/-]{2,60}',sku):return None
    if o.get('hasVariant'):return None
    variant = ' / '.join(value for key in ('variant', 'color', 'material', 'pattern', 'model')
                         if isinstance(value := o.get(key), str) and value.strip())
    if set(re.findall(r'(?<!\d)1\s*[:/]\s*(\d+)', title + ' ' + variant)) != {'64'}:
        return None
    if re.search(r'\b(?:random|mystery|assortment|bundle|pack|set of|chance)\b',title,re.I):return None
    url=up.urljoin(source,str(o.get('url') or source))
    if not useful(url) or origin(url)!=origin(source):return None
    record = dict(manufacturer=brand, productCode=sku, name=title, sourceUrl=url,
                  variant=variant, evidence='official structured record')
    return {**record, 'id': candidate_id(record)}


def shopify_products(payload, source, brand):
    for product in payload.get('products', []):
        handle = product.get('handle', '')
        if not re.fullmatch(r'[a-z0-9-]+', handle):
            continue
        for variant in product.get('variants', []):
            variant_number = str(variant.get('id', ''))
            if not variant_number.isdecimal():
                continue
            variant_title = variant.get('title', '')
            record = extract({
                'name': product.get('title'), 'brand': product.get('vendor'),
                'sku': variant.get('sku'), 'variant': variant_title,
                'url': f'/products/{handle}?variant={variant_number}',
            }, source, brand)
            if record:
                yield {**record, 'evidence': 'official Shopify record with exact variant URL'}


def compare(records,master):
    ids = {x['id'] for x in master}
    codes = {(*identity(x), exact(x[k])) for x in master
             for k in ('number', 'productCode') if x.get(k)}
    uncoded_names = {(*identity(x), exact(x.get('name'))) for x in master
                     if not (x.get('number') or x.get('productCode'))}
    groups=collections.defaultdict(list)
    for x in records:groups[candidate_id(x)].append(x)
    out=[]; reasons=collections.Counter()
    for key,items in groups.items():
        x=items[0]
        if len({exact(y['name']) for y in items})!=1:reasons['conflict']+=1;continue
        if (key in ids or x['id'] in ids or (*identity(x), exact(x['productCode'])) in codes
                or (*identity(x), exact(x['name'])) in uncoded_names):
            reasons['existing']+=1;continue
        out.append({**x, 'id': key})
    return out,dict(reasons)
class SafeRedirect(ur.HTTPRedirectHandler):
    def __init__(self,robot,base,ua):
        self.robot=robot;self.base=base;self.ua=ua
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        if not useful(newurl) or up.urlsplit(newurl).netloc!=up.urlsplit(self.base).netloc or not self.robot.can_fetch(self.ua,newurl):
            return None
        time.sleep(max(2,self.robot.crawl_delay(self.ua) or 0))
        return super().redirect_request(req,fp,code,msg,headers,newurl)
def crawl(seed,previous,budget):
    brand=seed['brand'];base=seed['url'];ua='Turbo164Research/7.0 (+https://turbo164.github.io/)'
    robot=rp.RobotFileParser()
    class NoRedirect(ur.HTTPRedirectHandler):
        def redirect_request(self,*a,**k):return None
    opener=ur.build_opener(NoRedirect())
    feed_path = up.urlsplit(base).path.rstrip('/') + '/products.json' if seed.get('shopify') else None
    feed = up.urljoin(base, feed_path + '?limit=250&page=1') if feed_path else None
    detail_pattern = re.compile(r'(?:/collections/[\w-]+)?/products/([\w-]+)(\.js)?/?')
    def crawlable(url):
        path = up.urlsplit(url).path
        if feed_path and '/products/' in path:
            return bool(detail_pattern.fullmatch(path)) and origin(url) == origin(base)
        if feed_path and '/collections/' in path:
            return bool(re.fullmatch(r'/collections/[\w-]+(?:/products\.json)?/?', path)) and useful(url)
        return useful(url)

    queue=collections.deque(dict.fromkeys(([feed] if feed else [])+[base]+previous.get('queue',[])))
    seen=set(previous.get('seen',[]))
    missing=set(previous.get('missing', []))
    if previous.get('rounds', 0) and previous['rounds'] % 6 == 0:
        seen.difference_update([base, feed])
        missing.difference_update([base, feed])
    records=[];errors=[];attempts=0
    recoveries = {}
    feed_pages = set()
    def snapshot():
        return dict(queue=list(queue), seen=sorted(seen), missing=sorted(missing),
                    records=records, errors=errors, attempts=attempts, recoveries=recoveries)
    try:
        with opener.open(ur.Request(up.urljoin(base,'/robots.txt'),headers={'User-Agent':ua}),timeout=15) as f:robot.parse(f.read(500000).decode('utf8','replace').splitlines())
    except (URLError, OSError) as e:
        errors.append('robots unavailable: '+str(e))
        return snapshot()
    opener=ur.build_opener(SafeRedirect(robot,base,ua))
    while queue and attempts<budget:
        u=queue.popleft()
        if u in seen or u in missing or not crawlable(u) or origin(u)!=origin(base) or not robot.can_fetch(ua,u):continue
        attempts+=1
        try:
            time.sleep(max(2,robot.crawl_delay(ua) or 0))
            with opener.open(ur.Request(u,headers={'User-Agent':ua,'Accept':'application/json,text/html,application/xhtml+xml'}),timeout=15) as f:
                seen.add(u)
                detail = detail_pattern.fullmatch(up.urlsplit(u).path) if feed_path else None
                if detail and detail[2]:
                    try:
                        product = json.loads(f.read(2_000_000))
                        records.extend(shopify_products({'products': [{**product, 'handle': detail[1]}]},
                                                        f.geturl(), brand))
                    except (ValueError, TypeError, AttributeError) as e:
                        errors.append(f'invalid product feed {u}: {e}')
                    continue
                if feed_path and up.urlsplit(u).path == feed_path and f.headers.get_content_type() == 'application/json':
                    try:
                        payload = json.loads(f.read(8_000_000))
                        products = payload['products']
                        fingerprint = hashlib.sha256(json.dumps(products).encode()).hexdigest()
                        if products and fingerprint not in feed_pages:
                            feed_pages.add(fingerprint)
                            records.extend(shopify_products(payload, f.geturl(), brand))
                            page = int(up.parse_qs(up.urlsplit(u).query)['page'][0])
                            if len(products) >= 250 and page < 100:
                                queue.appendleft(f'{feed.split("?")[0]}?limit=250&page={page+1}')
                    except (ValueError, TypeError, KeyError, AttributeError) as e:
                        errors.append(f'invalid collection feed {u}: {e}')
                    continue
                if f.headers.get_content_type() not in ('text/html','application/xhtml+xml'):continue
                p=Page();p.feed(f.read(4000000).decode('utf8','replace'))
                resolved = f.geturl()
            for o in p.products:
                x=extract(o,resolved,brand)
                if x:records.append(x)
            # Prioritize product detail links over generic navigation.
            for href,label in sorted(p.links,key=lambda pair:('/products/' not in pair[0], '1:64' not in pair[1])):
                v=up.urljoin(resolved,href).split('#')[0]
                detail = detail_pattern.fullmatch(up.urlsplit(v).path) if feed_path else None
                if detail and not detail[2] and origin(v) == origin(base):
                    endpoint = up.urljoin(base, f'/products/{detail[1]}.js')
                    if endpoint not in seen and endpoint not in missing and endpoint not in queue and robot.can_fetch(ua, endpoint):
                        queue.appendleft(endpoint)
                if (crawlable(v) and origin(v)==origin(base) and v not in seen and v not in missing
                        and v not in queue and robot.can_fetch(ua,v)
                        and re.search(r'product|catalog|collection|release|archive|page=|1-64|1:64',v+' '+label,re.I)):
                    queue.append(v)
        except HTTPError as e:
            errors.append(str(e))
            if e.code == 404:
                missing.add(u)
                path = up.urlsplit(u).path.rstrip('/')
                alternatives = [*seed.get('fallbacks', []), path.rpartition('/')[0] or '/']
                recoveries[u] = []
                for alternative in reversed(alternatives):
                    v = up.urljoin(base, alternative)
                    if (crawlable(v) and origin(v) == origin(base) and v not in seen and v not in missing
                            and robot.can_fetch(ua, v)):
                        if v not in queue:
                            queue.appendleft(v)
                        recoveries[u].insert(0, v)
            elif e.code in (403, 429) or e.code >= 500:
                queue.appendleft(u)
                break
        except (URLError, OSError) as e:
            errors.append(str(e))
            queue.appendleft(u)
            break
    return snapshot()
def migrate(state):
    """Import prior crawl state and candidate queues without losing conflicting evidence."""
    stored = {}
    legacy = [*state.pop('backlog', []), *state.pop('shadow_candidates', [])]
    legacy.extend(record for source in state.get('sources', {}).values()
                  for record in source.pop('records', []))
    for record in [*state.get('candidates', {}).values(), *legacy]:
        if not all(record.get(k) for k in ('manufacturer', 'productCode', 'name', 'sourceUrl')):
            state.setdefault('unmapped_backlog', []).append(record)
            continue
        key = (candidate_id(record), exact(record['name']), record['sourceUrl'])
        stored[json.dumps(key)] = record
    state.update(version=2, candidates=stored)
    return state


def import_backlog(path, state):
    with pathlib.Path(path).open(newline='', encoding='utf-8-sig') as stream:
        reader = csv.DictReader(stream)
        fields = ('Manufacturer', 'Product Code', 'Model Name', 'Color/Variant', 'Source URL')
        if not set(fields).issubset(reader.fieldnames or []):
            raise ValueError('Missing V6.5 backlog columns')
        leads = state.setdefault('legacy_leads', {})
        for row in reader:
            key = json.dumps([row[field] for field in fields])
            leads.setdefault(key, row)


def run(master,seeds,state):
    assert isinstance(master,list) and master and len({x['id'] for x in master})==len(master)
    state = migrate(state)
    old = state.setdefault('sources', {})
    round_number = state.get('round', 0) + 1
    ordered = sorted(seeds, key=lambda s: (old.get(s['url'], {}).get('last_round', 0),
                                          old.get(s['url'], {}).get('rounds', 0), s['url']))
    selected = []
    origins = set()
    for seed in ordered:
        if host(seed['url']) not in origins and len(selected) < 4:
            selected.append(seed)
            origins.add(host(seed['url']))
    records=[];stats={}
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        jobs=[pool.submit(crawl,s,old.get(s['url'],{}),32 if old.get(s['url'],{}).get('yield',0)>0 else 24) for s in selected]
        for s,j in zip(selected,jobs):
            result=j.result();records.extend(result.pop('records'));prior=old.get(s['url'],{})
            result['rounds']=prior.get('rounds',0)+1
            result['last_round'] = round_number
            result['yield']=0
            old[s['url']]=result
            stats[s['url']] = {key: result[key] for key in ('attempts', 'errors', 'recoveries')}
    current_candidates, _ = compare(records, master)
    state['backlog'] = records
    migrate(state)
    candidates,reasons=compare(state['candidates'].values(),master)
    for s in selected:
        old[s['url']]['yield']=sum(exact(x['manufacturer']) == exact(s['brand'])
                                  and origin(x['sourceUrl']) == origin(s['url'])
                                  for x in current_candidates)/max(1,old[s['url']]['attempts'])
    state['round'] = round_number
    return {'engine_version':ENGINE_VERSION,'master_count':len(master),'extracted':len(records),'shadow_candidates':candidates,
            'stored_observations':len(state['candidates']), 'round':round_number,
            'rejections':reasons,'sources':stats,'published':0,'mode':'shadow'}, state


def atomic_json(path, value):
    target = pathlib.Path(path)
    pending = target.with_name(target.name + '.tmp')
    pending.write_text(json.dumps(value, indent=2) + '\n', encoding='utf-8')
    pending.replace(target)
def test():
    o={'name':'1:64 Ford GT Red','sku':'ABC123','brand':'Example','url':'/products/abc'}
    x=extract(o,'https://example.com/catalog','Example');assert x
    assert not extract({**o,'name':'1:43 Ford GT'},'https://example.com/catalog','Example')
    assert not extract({**o,'brand':'Other'},'https://example.com/catalog','Example')
    assert not extract({**o,'hasVariant':[1]},'https://example.com/catalog','Example')
    assert not extract({**o,'url':'https://evil.example/product'},'https://example.com/catalog','Example')
    assert not useful('https://example.com/images/car.jpg')
    assert compare([x],[{'id':'old','manufacturer':'Example','number':'ABC123'}])[0]==[]
    assert compare([x,{**x,'name':'1:64 Ford GT Blue'}],[])[0]==[]
    assert len(compare([x,x],[])[0])==1
    assert not useful('http://example.com/products/car')
    assert not useful('https://example.com/cart')
    robot=rp.RobotFileParser();robot.parse(['User-agent: *','Disallow: /private'])
    redirect=SafeRedirect(robot,'https://example.com/','Turbo164Research')
    req=ur.Request('https://example.com/')
    assert redirect.redirect_request(req,None,301,'',{},'https://other.example/product') is None
    assert redirect.redirect_request(req,None,301,'',{},'https://example.com/private') is None
    print('13 regression assertions passed')
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--test',action='store_true');p.add_argument('--master');p.add_argument('--seeds');p.add_argument('--backlog');p.add_argument('--state',default='v7-state.json');p.add_argument('--report',default='v7-report.json');a=p.parse_args()
    if a.test:test()
    else:
        load=lambda f:json.loads(pathlib.Path(f).read_text(encoding='utf-8-sig'))
        state=load(a.state) if pathlib.Path(a.state).exists() else {}
        if a.backlog:
            import_backlog(a.backlog, state)
        report,state=run(load(a.master),load(a.seeds),state)
        report['migrated_leads'] = len(state.get('legacy_leads', {}))
        atomic_json(a.state, state)
        atomic_json(a.report, report)
        print(json.dumps({k:v for k,v in report.items() if k!='shadow_candidates'}))
