"""Apply the production publication checks, with a read-only catalog rehearsal."""

import argparse
import csv
import json
import pathlib
import re
import subprocess
import urllib.parse

from .evidence import product_kind
from .shopify import exact_official, norm

def git(*args):
  return subprocess.check_output(['git',*args],encoding='utf-8').strip()

def explicit_eagle_make(candidate, title, url):
  return (candidate.get('method') == 'official-exact-v63'
          and norm(candidate.get('manufacturer')) == 'autoworld'
          and exact_official('autoworld', url)
          and re.search(r'\bEagle Talon TSi\b', title, re.I))

def duplicate_key(brand,sku):
  return (norm(brand),norm(sku))

def tarmac_base_sku(manufacturer, sku):
  if norm(manufacturer) == 'tarmacworks':
    return re.sub(r' \(ST\)$', '', sku, flags=re.I)
  return sku

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--research-dir', type=pathlib.Path, default=pathlib.Path('research'))
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--catalog-ref', default='HEAD')
    args = parser.parse_args(argv)
    root = args.research_dir
    report = {'published': None, 'status': 'not started', 'mode': 'dry-run' if args.dry_run else 'publish'}

    assert duplicate_key('Tarmac Works','ABC-001')!=duplicate_key('Tarmac Works','ABC-002')
    assert duplicate_key('Tarmac Works','ABC-001')==duplicate_key('Tarmac Works','abc-001')
    assert exact_official('kaidohouse','https://www.kaidohouse.com/products/test?variant=1')
    assert not exact_official('kaidohouse','https://kaidohouse.com.evil.example/products/test?variant=1')
    print('Publication identity regression assertions passed')
    try:
      p=pathlib.Path('catalog.json')
      if args.dry_run:
        base = git('rev-parse','--verify',args.catalog_ref + '^{commit}')
        original = json.loads(git('show',base + ':catalog.json'))
      else:
        git('fetch','origin','main')
        git('checkout','--detach','origin/main')
        base = git('rev-parse','HEAD')
        original = json.loads(p.read_text(encoding='utf-8'))
      assert isinstance(original,list)
      ids={x['id'] for x in original}
      assert len(ids)==len(original)
      codes={(norm(x.get('manufacturer')),norm(x.get(k))) for x in original for k in ('number','productCode') if x.get(k)}
      model_codes = {duplicate_key(x.get('manufacturer'), tarmac_base_sku(x.get('manufacturer'), str(x[k])))
                     for x in original for k in ('number','productCode') if x.get(k)}
      # Names and shared page URLs are not identities when exact SKUs differ.
      unresolved_names={(norm(x.get('manufacturer')),norm(x.get('name'))) for x in original if not (x.get('number') or x.get('productCode'))}
      existing_urls={(norm(x.get('manufacturer')),str(x.get('sourceUrl') or '')) for x in original if x.get('sourceUrl')}
      candidate_claims={}
      blocked={}
      decisions=[]
      additions=[]
      makes=['Mercedes-Benz','Alfa Romeo','Land Rover','Aston Martin','Volkswagen','Porsche','Ferrari','Nissan','Toyota','Honda','Mitsubishi','Subaru','Mazda','BMW','Audi','Ford','Chevrolet','Dodge','Lamborghini','McLaren','Hyundai','Lancia','Fiat','Peugeot','Renault','Bentley','Lotus','Pagani','Bugatti','Suzuki','Isuzu','Volvo','Acura','Lexus','Datsun','Jaguar','Pontiac','Cadillac']
      makes += ["Koenigsegg","Saab","Opel","Chrysler","Jeep","Buick","Plymouth","Oldsmobile","Lincoln","Mercury","AMC","Holden","Rover","MG","Austin","Alpine","Citroën","Citroen","De Tomaso","Maserati","Rolls-Royce","Tesla","Hummer","GMC","Ram","Studebaker","Hudson","Packard","Shelby","Scion","Infiniti","Genesis","Daihatsu","Hino","Kenworth","Peterbilt","Mack","Freightliner","International","MAN","Scania"]
      aliases = {"Chevy":"Chevrolet","Mercedes-AMG":"Mercedes-Benz"}
      def recognize_make(title):
        found={m for m in makes if re.search(r'\b'+re.escape(m)+r'\b',title,re.I)}
        found.update(m for a,m in aliases.items() if re.search(r'\b'+re.escape(a)+r'\b',title,re.I))
        if 'Land Rover' in found: found.discard('Rover')
        return sorted(found)
      assert recognize_make('1981 Chevy Silverado')==['Chevrolet']
      assert recognize_make('Mercedes-AMG GT3')==['Mercedes-Benz']
      assert recognize_make('Koenigsegg Gemera')==['Koenigsegg']
      assert recognize_make('Land Rover Defender')==['Land Rover']
      assert len(recognize_make('Ford Chevrolet'))==2
      candidates=json.loads((root/'final-publication-review.json').read_text())+json.loads((root/'cross-publication-review.json').read_text())
      conflicts_file = root/'official-sku-conflicts.json'
      official_conflicts = {tuple(key) for key in json.loads(conflicts_file.read_text())} if conflicts_file.exists() else set()
      for x in candidates:
        k=duplicate_key(x.get('manufacturer'),x.get('productCode'))
        candidate_claims.setdefault(k,set()).add((norm(x.get('name')),norm(x.get('variant')) if str(x.get('variant') or '').lower() not in ('','default title','regular','standard') else ''))
      for x in candidates:
        sku=str(x.get('productCode') or '').strip()
        title=str(x.get('name') or '').strip()
        variant=str(x.get('variant') or '').strip()
        url=str(x.get('sourceUrl') or '')
        manufacturer=str(x.get('manufacturer') or '').strip()
        key=(norm(manufacturer),norm(sku))
        def reject(reason):
          decision = {'sku': sku, 'manufacturer': manufacturer, 'reason': reason, 'title': title, 'source': url}
          if x.get('v7Observation'):
            decision['v7_observation'] = x['v7Observation']
          decisions.append(decision)
        base_sku = tarmac_base_sku(manufacturer, sku)
        validated_sku = base_sku if x.get('method') == 'official-exact-v63' and exact_official(manufacturer,url) else sku
        model_key = duplicate_key(manufacturer,base_sku)
        if not manufacturer or not sku or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._/-]{2,60}',validated_sku) or set(re.findall(r'(?<!\d)1\s*[:/]\s*(\d{1,3})(?!\d)',title+' '+variant))!={'64'}:
          reject('missing valid SKU or explicit 1:64 scale')
          continue
        if x.get('method')=='cross-source-exact-v61':
          evidence=x.get('proofs',[])
          if len(evidence)!=2: continue
          a,b=evidence
          if any(p.get('manufacturer')!=key[0] or str(p.get('sku','')).casefold()!=sku.casefold() or urllib.parse.urlsplit(p.get('url','')).scheme!='https' for p in evidence): continue
          if a.get('host')==b.get('host') or a.get('model')!=b.get('model') or len(a.get('model',''))<10 or a.get('variant')!=b.get('variant'): continue
          if a.get('url')!=url or b.get('url')!=x.get('corroboratingSource') or a.get('title')!=title or a.get('variant_title')!=variant: continue
        elif x.get('method')=='official-structured-v65':
          hosts={'minigt':'minigt.tsm-models.com','inno64':'inno-models.com','arbox':'armodel.com.cn','poprace':'poprace.net','ignitionmodel':'ig-model.com','greenlight':'greenlightcollectibles.com','m2machines':'m2machines.com','tiny':'tiny.com.hk'}
          parsed=urllib.parse.urlsplit(url)
          if parsed.scheme!='https' or (parsed.hostname or '').removeprefix('www.')!=hosts.get(key[0]) or variant: continue
        elif x.get('method')!='official-exact-v63' or not exact_official(key[0],url):
          reject('missing approved exact product evidence')
          continue
        if key in official_conflicts or len(candidate_claims.get(key,()))!=1:
          blocked[sku]='conflicting candidate identities'
          reject(blocked[sku])
          continue
        if model_key in model_codes or key in codes or (key[0],norm(title)) in unresolved_names:
          reject('existing SKU or unresolved existing name')
          continue
        if (key[0],url) in existing_urls:
          reject('existing exact source URL')
          continue
        kind = product_kind(title+' '+variant)
        if kind != 'possible_individual':
          reject(kind)
          continue
        if re.search(r'\b(bundle|combo|set of|multipack|assortment|trading.card|gift.set|case of)\b',title,re.I): continue
        if re.search(r'\b(display case|sealed case|[2-9][ -]car (?:set|case)|[2-9][ -]pack|ignition model)\b',title,re.I):
          reject('non-individual vehicle or manufacturer attribution requires review')
          continue
        if base_sku != sku and (not re.match(r'^T64', base_sku, re.I) or 'tarmac works' not in title.casefold()):
          reject('manufacturer attribution requires review')
          continue
        found=recognize_make(title)
        if not found and explicit_eagle_make(x,title,url): found=['Eagle']
        if not found and x.get('verifiedMake') in (*makes, 'Eagle') and x.get('makeEvidence'): found=[x['verifiedMake']]
        if len(found)!=1:
          reject('vehicle make absent or ambiguous')
          continue
        if re.search(r'\b(random|mystery|chance|assortment|choose|bundle|set of)\b',title+' '+variant,re.I): continue
        # A distinct exact SKU is required; ambiguous shared-SKU chase variants remain pending.
        make=found[0]
        edition='Unverified'
        for pattern,label in [(r'\bchase\b','Chase'),(r'\bevent (?:special|exclusive)\b','Event Exclusive'),(r'\bexclusive\b','Exclusive'),(r'\blimited edition\b','Limited Edition'),(r'\bspecial edition\b','Special Edition')]:
          if re.search(pattern,title+' '+variant,re.I): edition=label;break
        release='Preorder' if re.search(r'\bpre[- ]?order\b',title,re.I) else 'Unverified'
        ident=re.sub(r'[^a-z0-9]+','-',manufacturer.lower()).strip('-')+'-'+norm(sku)
        if ident in ids:
          reject('existing catalog ID')
          continue
        addition={'id':ident,'number':sku,'productCode':sku,'brand':make,'vehicleMake':make,'manufacturer':manufacturer,'name':title,'variant':variant if variant.lower() not in ('','default title','regular','standard') else edition,'editionType':edition,'release':release,'sourceUrl':url,'verification':x.get('verification','Exact SKU and scale confirmed; edition and release may remain unverified.')}
        if x.get('corroboratingSource') or x.get('makeEvidence'): addition['verificationSource']=x.get('corroboratingSource') or x.get('makeEvidence')
        model_codes.add(model_key)
        additions.append(addition)
        ids.add(ident);codes.add(key);existing_urls.add((key[0],url))
      report['candidate_decisions']=decisions
      report['eligible']=len(additions)
      report['conflicting_candidates']=blocked
      report['catalog_base_commit']=base
      report['catalog_base_count']=len(original)
      if args.dry_run:
        report.update(published=0,status='read-only rehearsal completed',catalog_count=len(original),eligible_additions=additions)
      elif additions:
        merged=original+additions
        p.write_text(json.dumps(merged,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        assert json.loads(p.read_text(encoding='utf-8'))[:len(original)]==original
        assert len({x['id'] for x in merged})==len(merged)
        git('config','user.name','github-actions[bot]')
        git('config','user.email','41898282+github-actions[bot]@users.noreply.github.com')
        git('add','--','catalog.json')
        assert git('diff','--cached','--name-only')=='catalog.json'
        git('commit','-m','Turbo164: add verified missing 1:64 models')
        commit=git('rev-parse','HEAD')
        git('push','origin','HEAD:refs/heads/main')
        git('fetch','origin','main')
        remote=json.loads(git('show','origin/main:catalog.json'))
        assert all(x in remote for x in additions)
        assert all(x in remote for x in original), 'Existing catalog entries not preserved in readback'
        (root/'catalog-master.json').write_text(json.dumps(remote,ensure_ascii=False,indent=2))
        report.update(published=len(additions),status='verified readback',commit=commit,additions=additions,catalog_count=len(remote))
      else:
        report.update(published=0,status='no eligible additions',catalog_count=len(original))
        (root/'catalog-master.json').write_text(json.dumps(original,ensure_ascii=False,indent=2))
      # Reconcile only exact source/SKU matches, preserving all historical identity fields.
      if report['published']:
        for filename in ('cumulative-master.csv','pilot-leads.csv'):
          f=root/filename
          if not f.exists(): continue
          with f.open(encoding='utf-8-sig',newline='') as inp:
            reader=csv.DictReader(inp);fields=reader.fieldnames;records=list(reader)
          for row in records:
            for entry in additions:
              if row['Manufacturer'].casefold()==entry['manufacturer'].casefold() and row['Product Code'].casefold()==entry['productCode'].casefold() and row['Source URL'] in (entry['sourceUrl'],entry.get('verificationSource')):
                row['GitHub Status']='ALREADY IN GITHUB';row['GitHub Model ID']=entry['id'];row['Verification']=entry['verification']
          temp=f.with_suffix('.tmp')
          with temp.open('w',encoding='utf-8',newline='') as out:
            writer=csv.DictWriter(out,fieldnames=fields);writer.writeheader();writer.writerows(records)
          temp.replace(f)
    except Exception as e:
      report['status']='deferred or uncertain; do not retry blindly'
      report['error']=str(e)
      raise
    finally:
      (root/'publication-result.json').write_text(json.dumps(report,indent=2))
      print(json.dumps(report))


if __name__ == '__main__':
    main()
