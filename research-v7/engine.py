"""V7 shadow engine: factual evidence, durable strategy, no production writes."""
import argparse, collections, concurrent.futures, datetime, hashlib, json, pathlib, re, time
import urllib.parse as up
import urllib.request as ur
import urllib.robotparser as rp
from html.parser import HTMLParser

def norm(s): return re.sub(r'[^a-z0-9]+','',str(s).lower())
def host(u): return (up.urlsplit(u).hostname or '').removeprefix('www.')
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
            if o.get('@type')=='Product':self.products.append(o)
            for k in ('@graph','itemListElement','item','mainEntity'):
                if k in o:self.walk(o[k])
def extract(o,source,brand):
    title=str(o.get('name') or '').strip();sku=str(o.get('sku') or '').strip()
    vendor=o.get('brand') or o.get('manufacturer') or ''
    if isinstance(vendor,dict):vendor=vendor.get('name','')
    if not vendor or norm(vendor)!=norm(brand):return None
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._/-]{2,60}',sku):return None
    if set(re.findall(r'(?<!\d)1\s*[:/]\s*(\d+)',title))!={'64'}:return None
    if o.get('hasVariant') or o.get('isVariantOf') or o.get('productGroupID'):return None
    if re.search(r'\b(?:random|mystery|assortment|bundle|pack|set of|chance)\b',title,re.I):return None
    url=up.urljoin(source,str(o.get('url') or source))
    if not useful(url) or host(url)!=host(source):return None
    return dict(manufacturer=brand,productCode=sku,name=title,sourceUrl=url,variant='',evidence='official structured record',id=norm(brand)+'-'+norm(sku))
def compare(records,master):
    ids={x['id'] for x in master}; codes={(norm(x.get('manufacturer')),norm(x.get(k))) for x in master for k in ('number','productCode') if x.get(k)}
    names={(norm(x.get('manufacturer')),norm(x.get('name'))) for x in master}
    groups=collections.defaultdict(list)
    for x in records:groups[x['id']].append(x)
    out=[]; reasons=collections.Counter()
    for key,items in groups.items():
        x=items[0]; pair=(norm(x['manufacturer']),norm(x['productCode']))
        if len({norm(y['name']) for y in items})!=1:reasons['conflict']+=1;continue
        if key in ids or pair in codes or (pair[0],norm(x['name'])) in names:reasons['existing']+=1;continue
        out.append(x)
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
    queue=list(dict.fromkeys(previous.get('queue',[])+[base])); seen=set(previous.get('seen',[])); records=[];errors=[];attempts=0
    try:
        with opener.open(ur.Request(up.urljoin(base,'/robots.txt'),headers={'User-Agent':ua}),timeout=15) as f:robot.parse(f.read(500000).decode('utf8','replace').splitlines())
    except Exception as e:return dict(queue=queue,seen=list(seen),records=[],errors=['robots unavailable: '+str(e)],attempts=0)
    opener=ur.build_opener(SafeRedirect(robot,base,ua))
    while queue and attempts<budget:
        u=queue.pop(0)
        if u in seen or not useful(u) or host(u)!=host(base) or not robot.can_fetch(ua,u):continue
        attempts+=1
        try:
            time.sleep(max(2,robot.crawl_delay(ua) or 0))
            with opener.open(ur.Request(u,headers={'User-Agent':ua,'Accept':'text/html,application/xhtml+xml'}),timeout=15) as f:
                if f.headers.get_content_type() not in ('text/html','application/xhtml+xml'):continue
                p=Page();p.feed(f.read(4000000).decode('utf8','replace'))
            seen.add(u)
            for o in p.products:
                x=extract(o,u,brand)
                if x:records.append(x)
            # Prioritize product detail links over generic navigation.
            for href,label in sorted(p.links,key=lambda pair:('/products/' not in pair[0], '1:64' not in pair[1])):
                v=up.urljoin(u,href).split('#')[0]
                if useful(v) and host(v)==host(base) and v not in seen and v not in queue and re.search(r'product|catalog|collection|release|archive|page=|1-64|1:64',v+' '+label,re.I):queue.append(v)
        except Exception as e:
            errors.append(str(e))
            if '403' in str(e) or '429' in str(e):break
    return dict(queue=queue[:3000],seen=sorted(seen),records=records,errors=errors,attempts=attempts)
def run(master,seeds,state):
    assert isinstance(master,list) and master and len({x['id'] for x in master})==len(master)
    old=state.get('sources',{}); ordered=sorted(seeds,key=lambda s:(old.get(s['url'],{}).get('rounds',0)>0,-old.get(s['url'],{}).get('yield',0),old.get(s['url'],{}).get('rounds',0)))
    selected=ordered[:4];records=[];stats={}
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        jobs=[pool.submit(crawl,s,old.get(s['url'],{}),32 if old.get(s['url'],{}).get('yield',0)>0 else 24) for s in selected]
        for s,j in zip(selected,jobs):
            result=j.result();records.extend(result.pop('records'));prior=old.get(s['url'],{})
            result['rounds']=prior.get('rounds',0)+1
            result['yield']=0
            old[s['url']]=result;stats[s['url']]={'attempts':result['attempts'],'errors':result['errors']}
    candidates,reasons=compare(records,master)
    for s in selected:
        old[s['url']]['yield']=sum(host(x['sourceUrl'])==host(s['url']) for x in candidates)/max(1,old[s['url']]['attempts'])
    return {'master_count':len(master),'extracted':len(records),'shadow_candidates':candidates,'rejections':reasons,'sources':stats,'published':0,'mode':'shadow'}, {'sources':old}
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
    p=argparse.ArgumentParser();p.add_argument('--test',action='store_true');p.add_argument('--master');p.add_argument('--seeds');p.add_argument('--state',default='v7-state.json');p.add_argument('--report',default='v7-report.json');a=p.parse_args()
    if a.test:test()
    else:
        load=lambda f:json.loads(pathlib.Path(f).read_text())
        state=load(a.state) if pathlib.Path(a.state).exists() else {}
        report,state=run(load(a.master),load(a.seeds),state)
        pathlib.Path(a.state).write_text(json.dumps(state,indent=2));pathlib.Path(a.report).write_text(json.dumps(report,indent=2));print(json.dumps({k:v for k,v in report.items() if k!='shadow_candidates'}))
