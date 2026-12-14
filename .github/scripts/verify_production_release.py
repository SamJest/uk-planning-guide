from collections import Counter
"""Verify an exact production patch without regenerating or dropping the corpus."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import json
import re
from pathlib import Path
import subprocess
import sys
from urllib.parse import urljoin, urlsplit, unquote
import xml.etree.ElementTree as ET
from lxml import html

ROOT=Path(__file__).resolve().parents[2]
BASE_URL='https://ukplanningguide.co.uk'
MANIFEST=ROOT/'.github/releases/2026-11-09.json'
SEARCH_MANIFEST=ROOT/'.github/releases/2026-11-28.json'
PILOT_MANIFEST=ROOT/'.github/releases/2026-12-02.json'
DOWNLOADS_MANIFEST=ROOT/'.github/releases/2026-12-03-downloads.json'
EDITORIAL_MANIFEST=ROOT/'.github/releases/2026-12-03-editorial.json'
FEES_MANIFEST=ROOT/'.github/releases/2026-12-07-england-fees.json'
COUNCIL_MANIFEST=ROOT/'.github/releases/2026-12-08-council-sources.json'
COUNCIL_NEXT_MANIFEST=ROOT/'.github/releases/2026-12-09-council-sources.json'
IPSWICH_MANIFEST=ROOT/'.github/releases/2026-12-11-ipswich-sources.json'
ENQUIRY_ASSET='assets/js/planning-route-check.js'
QUERIES=['//script[@src]/@src','//form/@action','//link[@rel="canonical"]/@href','//meta[@name="robots" or @name="googlebot"]/@content']

def git(*args):return subprocess.check_output(['git',*args],cwd=ROOT)
def blobs(revision,paths):
    paths=sorted(set(paths))
    request=''.join(revision+':'+path+'\n' for path in paths).encode()
    result=subprocess.run(['git','cat-file','--batch'],input=request,capture_output=True,cwd=ROOT,check=True)
    stream=io.BytesIO(result.stdout);output={}
    for path in paths:
        header=stream.readline().split()
        assert len(header)==3 and header[1]==b'blob', 'Missing baseline object: '+path
        output[path]=stream.read(int(header[2]))
        assert stream.read(1)==b'\n'
    return output
def sha(raw):return hashlib.sha256(raw.replace(b'\r\n',b'\n')).hexdigest()
def contracts(before,after):
    old,new=html.fromstring(before),html.fromstring(after)
    for query in QUERIES:
        if old.xpath(query)!=new.xpath(query):raise ValueError('Preservation failed: '+query)
    if len(old.xpath('//h1'))!=len(new.xpath('//h1')):raise ValueError('H1 count changed')

def self_test():
    original=b'<html><head><link rel="canonical" href="https://ukplanningguide.co.uk/a/"><script src="/app.js"></script></head><body><h1>A</h1><form action="/submit"></form></body></html>'
    contracts(original,original.replace(b'<h1>A',b'<h1>Improved A'))
    for before,after in [(b'/app.js',b'/other.js'),(b'/submit',b'/elsewhere'),(b'https://ukplanningguide.co.uk/a/',b'https://ukplanningguide.co.uk/b/')]:
        try:contracts(original,original.replace(before,after))
        except ValueError:continue
        raise AssertionError('A deliberate contract mutation passed')


COUNCIL_SOURCE_RULES={
    'https://www.chelmsford.gov.uk/media/gdyak1jg/local-validation-list-february-2024.pdf': (
        'chelmsford','https://www.chelmsford.gov.uk/planning-and-building-control/planning-advice-and-permissions/how-to-make-a-planning-application/submitting-a-planning-application/',
        'Chelmsford planning application checklist'),
    'https://www.ipswich.gov.uk/planning-and-building-control/planning-policy/ipswich-local-plan/adopted-ipswich-local-plan-review': (
        'ipswich','https://www.ipswich.gov.uk/planning-and-building-control/planning-policy/ipswich-local-plan/adopted-ipswich-local-plan-0',None),
    'https://www.ipswich.gov.uk/planning-and-building-control/planning-guidance/planning-application-fees-and-pre-application': (
        'ipswich','https://www.ipswich.gov.uk/planning-and-building-control/planning-guidance/planning-application-fees-and-pre-application',None),
}

def council_source_refresh(path, original):
    scope=Path(path).parts
    assert bool(set(scope)&{'chelmsford','ipswich'})
    edits=[]
    pattern=r'<a class="official-source-link" href="([^"]+)" data-source-link="true">\s*<strong>([^<]+)</strong>\s*<span>([^<]+)</span>\s*<span>([^<]+)</span>\s*</a>'
    def replace(match):
        href,title,label,_=match.groups()
        if href not in COUNCIL_SOURCE_RULES or COUNCIL_SOURCE_RULES[href][0] not in scope or ' | Last reviewed ' not in label:
            return match[0]
        _,url,name=COUNCIL_SOURCE_RULES[href]
        text=match[0].replace('href="'+href+'"','href="'+url+'"',1)
        if name: text=text.replace('<strong>'+title+'</strong>','<strong>'+name+'</strong>',1)
        text=text.replace('<span>'+label+'</span>','<span>'+label.split(' | Last reviewed ',1)[0]+' | Source checked 4 December 2026</span>',1)
        assert text!=match[0]
        edits.append(href)
        return text
    revised=re.sub(pattern,replace,original.decode())
    if scope[0]=='hmos' and 'ipswich' in scope:
        old,new=list(COUNCIL_SOURCE_RULES.items())[1]
        anchor=f'<a class="editorial-source-link" href="{old}">Adopted Ipswich Local Plan Review 2018-2036</a>'
        if anchor in revised:
            assert revised.count(anchor)==1
            revised=revised.replace(anchor,anchor.replace(old,new[1]))
            edits.append(old)
    return revised.encode(), edits


COUNCIL_NEXT_RULES={
    'https://www.tandridge.gov.uk/apply': (
        'tandridge','https://www.tandridge.gov.uk/Planning-and-building/Planning-applications-and-enforcement/Need-information-before-you-make-an-application',
        'Tandridge pre-application advice and fees'),
    'https://www.cardiff.gov.uk/ENG/resident/Planning/Local-Development-Plan/Pages/default.aspx': (
        'cardiff','https://www.cardiff.gov.uk/article/3459/Local-Development-Plan',None),
}

def council_next_refresh(path, original):
    scope=Path(path).parts
    assert bool(set(scope)&{'tandridge','cardiff'})
    edits=[]
    pattern=r'<a class="official-source-link" href="([^"]+)" data-source-link="true">\s*<strong>([^<]+)</strong>\s*<span>([^<]+)</span>\s*<span>([^<]+)</span>\s*</a>'
    def replace(m):
        url,title,label,_=m.groups()
        if url not in COUNCIL_NEXT_RULES or COUNCIL_NEXT_RULES[url][0] not in scope:
            return m[0]
        tag=' | Last reviewed ' if ' | Last reviewed ' in label else ' | Source check date not evidenced in this checkout'
        assert tag in label, (path, label)
        _,dest,name=COUNCIL_NEXT_RULES[url]
        new=m[0].replace('href="'+url+'"','href="'+dest+'"',1)
        if name: new=new.replace('<strong>'+title+'</strong>','<strong>'+name+'</strong>',1)
        new=new.replace('<span>'+label+'</span>','<span>'+label.split(tag,1)[0]+' | Source checked 8 December 2026</span>',1)
        edits.append((url,m[0],new))
        return new
    result=re.sub(pattern,replace,original.decode())
    if scope[0]=='hmos' and 'cardiff' in scope:
        url=list(COUNCIL_NEXT_RULES)[1]
        anchor=f'<a class="editorial-source-link" href="{url}">Adopted Local Development Plan (LDP)</a>'
        if anchor in result:
            assert result.count(anchor)==1
            new=anchor.replace(url,COUNCIL_NEXT_RULES[url][1])
            result=result.replace(anchor,new,1)
            edits.append((url,anchor,new))
    return result.encode(), edits

old,dest='https://www.ipswich.gov.uk/planning-and-building-control/development-management/applying-planning-permission','https://www.ipswich.gov.uk/planning-and-building-control/planning-guidance/applying-planning-permission'
old_date='Householder guidance | Last reviewed 5 April 2026'
new_date='Householder guidance | Source checked 11 December 2026'
card=re.compile(r'<a class="official-source-link" href="'+re.escape(old)+r'" data-source-link="true">\s*<strong>Applying for planning permission</strong>\s*<span>'+re.escape(old_date)+r'</span>\s*<span>[^<]+</span>\s*</a>')
link=f'<p><a class="editorial-source-link" href="{old}">Applying for planning permission</a></p>'
queries=['//script/@src','//form/@action','//link[@rel="canonical"]/@href','//meta[@name="robots" or @name="googlebot"]/@content','//@id','//h1/text()','//meta[starts-with(@property,"og:")]/@content','//script[@type="application/ld+json"]/text()','//a[contains(@href,"payhip.com")]/@href']

def ipswich_refresh(path, data):
    assert 'ipswich' in Path(path).parts
    source=data.decode()
    matches=card.findall(source)
    assert len(matches)==1, path
    context=source.count(link)
    assert 0<=context<=1
    result=source.replace(matches[0],matches[0].replace(old,dest,1).replace(old_date,new_date,1),1)
    if context: result=result.replace(link,link.replace(old,dest,1),1)
    assert old not in result, path
    a,b=html.fromstring(data),html.fromstring(result.encode())
    assert all(a.xpath(q)==b.xpath(q) for q in queries),path
    return result.encode(),context

def active_late_manifest():
    for candidate in (IPSWICH_MANIFEST,ROOT/'.github/releases/2026-12-13-search.json'):
        if candidate.is_file():
            return candidate
    return None

def main(source,index=False):
    self_test()
    pilot_release=PILOT_MANIFEST.is_file()
    search_release=SEARCH_MANIFEST.is_file()
    downloads_release=DOWNLOADS_MANIFEST.is_file()
    editorial_release=EDITORIAL_MANIFEST.is_file()
    fees_release=FEES_MANIFEST.is_file()
    council_release=COUNCIL_MANIFEST.is_file()
    council_next_release=COUNCIL_NEXT_MANIFEST.is_file()
    current=active_late_manifest()
    ipswich_active=current==IPSWICH_MANIFEST
    search_active=current==ROOT/'.github/releases/2026-12-13-search.json'
    manifest=current if current is not None else COUNCIL_NEXT_MANIFEST if council_next_release else COUNCIL_MANIFEST if council_release else FEES_MANIFEST if fees_release else EDITORIAL_MANIFEST if editorial_release else DOWNLOADS_MANIFEST if downloads_release else PILOT_MANIFEST if pilot_release else SEARCH_MANIFEST if search_release else MANIFEST
    release=json.loads(manifest.read_text(encoding='utf-8'))
    base=release['production_base']
    source=Path(source).resolve()
    sys.path.insert(0,str(source))
    from components.project_checklists import render_checklist
    assert subprocess.check_output(['git','-C',str(source),'rev-parse','HEAD'],text=True).strip()==release['tested_source_sha']
    if pilot_release:
        # Preserve the previous release records and executable QA workflow.
        immutable={'.github/releases/2026-11-09.json','.github/releases/2026-11-28.json',
                   '.github/releases/protected-urls.json','.github/workflows/production-release-qa.yml'}
        if downloads_release: immutable.add('.github/releases/2026-12-02.json')
        if editorial_release: immutable.add('.github/releases/2026-12-03-downloads.json')
        if fees_release: immutable.add('.github/releases/2026-12-03-editorial.json')
        if council_release: immutable.add('.github/releases/2026-12-07-england-fees.json')
        if council_next_release: immutable.add('.github/releases/2026-12-08-council-sources.json')
        if search_active or ipswich_active: immutable.add('.github/releases/2026-12-09-council-sources.json')
        if ipswich_active: immutable.add('.github/releases/2026-12-13-search.json')
        for path,baseline in blobs(base,immutable).items():
            assert (ROOT/path).read_bytes().replace(b'\r\n',b'\n')==baseline.replace(b'\r\n',b'\n'), path
        assert not release['new_urls']
    before=set(git('ls-tree','-r','--name-only',base).decode().splitlines())
    after=set(git('ls-files').decode().splitlines())
    diff_args=['diff','--name-only',base]+(['--cached'] if index else ['HEAD'])
    changed=set(git(*diff_args).decode().splitlines())
    declared={c['path']:c for c in release['changes']}
    assert changed==set(declared)|set(release['metadata_files']), 'Unexpected or missing change outside the exact release manifest'
    if ipswich_active:
        assert release['metadata_files']==['.github/releases/2026-12-11-ipswich-sources.json', '.github/scripts/verify_production_release.py']
        assert len(declared)==79 and all(r['source_cards']==1 for r in declared.values())
        assert sum(r['context_links'] for r in declared.values())==71
        assert all(p in before and p.endswith('/index.html') for p in declared)
        assert not release['new_urls']
    elif search_active:
        assert release['metadata_files']==['.github/releases/2026-12-13-search.json', '.github/scripts/verify_production_release.py']
        assert len(declared)==5 and not release['new_urls']
        assert all(p in before and p.startswith(('loft-conversions/', 'fences-and-walls/')) and p.endswith('/index.html') for p in declared)
    elif council_next_release:
        assert release['metadata_files']==['.github/releases/2026-12-09-council-sources.json', '.github/scripts/verify_production_release.py']
        assert len(declared)==112 and sum(r['source_cards'] for r in declared.values())==116
        assert all(p in before and p.endswith('/index.html') for p in declared)
        assert not release['new_urls']
    elif council_release:
        assert release['metadata_files']==['.github/releases/2026-12-08-council-sources.json', '.github/scripts/verify_production_release.py']
        assert len(declared)==116 and sum(r['source_cards'] for r in declared.values())==125
        assert all(p in before and p.endswith('/index.html') for p in declared)
        assert not release['new_urls']
    elif fees_release:
        assert release['metadata_files']==['.github/releases/2026-12-07-england-fees.json',
                                           '.github/scripts/verify_production_release.py']
        assert set(declared)=={'rear-extensions/index.html'}
        assert not release['new_urls']
    elif editorial_release:
        assert release['metadata_files']==['.github/releases/2026-12-03-editorial.json',
                                           '.github/scripts/verify_production_release.py']
        assert declared and all(path.endswith('/index.html') and path in before for path in declared)
        assert not release['new_urls']
    if downloads_release and not (editorial_release or fees_release or council_release or council_next_release or ipswich_active or search_active):
        assert len(declared)==12 and len(release['offers'])==6
        assert set(release['offers'])|{v['sample_path'] for v in release['offers'].values()}==set(declared)
        assert not release['new_urls']
    old_html={p for p in before if p.endswith('.html')};new_html={p for p in after if p.endswith('.html')}
    assert old_html==new_html and len(new_html)==release['html_after']==release['html_before']==35220
    assert not before-after, 'Production file deleted'
    xml_paths={p for p in before if p=='sitemap.xml' or p.startswith('sitemaps/') and p.endswith('.xml')}
    baseline_blobs=blobs(base,(set(declared)&before)|xml_paths|{'index.html'})
    changed_docs={}
    print(f'Checking {len(declared)} exact file changes in {manifest.name}...',flush=True)
    council_edits=Counter()
    next_edits=Counter()
    ipswich_edits=Counter()
    for path,record in declared.items():
        old=baseline_blobs[path] if path in before else None
        new=(ROOT/path).read_bytes()
        assert (sha(old) if old is not None else None)==record['before_sha256'], 'Baseline hash mismatch: '+path
        assert sha(new)==record['after_sha256'], 'Candidate hash mismatch: '+path
        if ipswich_active:
            assert old is not None
            contracts(old,new)
            expected,context=ipswich_refresh(path,old)
            assert new==expected and context==record['context_links'], 'Unexpected Ipswich change: '+path
            ipswich_edits.update(cards=1,context=context)
            changed_docs[path]=html.fromstring(new)
            continue
        if council_next_release and not search_active:
            assert old is not None
            contracts(old,new)
            expected, edits=council_next_refresh(path,old)
            assert new==expected and len(edits)==record['source_cards'], 'Unexpected council edit: '+path
            next_edits.update(url for url,_,_ in edits)
            assert all(('href="'+url+'"').encode() not in new for url in COUNCIL_NEXT_RULES), 'Stale council URL: '+path
            changed_docs[path]=html.fromstring(new)
            continue
        if council_release and not search_active:
            assert old is not None
            contracts(old,new)
            expected, edits=council_source_refresh(path,old)
            assert new==expected and len(edits)==record['source_cards'], 'Unexpected council edit: '+path
            council_edits.update(edits)
            assert all(url.encode() not in new for url in list(COUNCIL_SOURCE_RULES)[:2]), 'Stale council URL: '+path
            changed_docs[path]=html.fromstring(new)
            continue
        if fees_release and not search_active:
            contracts(old,new)
            pattern=rb'<!-- UPG England planning fees 2026-12 -->\n.*?<!-- /UPG England planning fees 2026-12 -->\n\n'
            restored,n=re.subn(pattern,b'',new,flags=re.S)
            assert n==1 and restored==old, 'Unexpected content changed outside fee note'
            doc=html.fromstring(new)
            notes=doc.xpath('//section[@data-upg-england-fees="2026-12"]')
            assert len(notes)==1
            assert notes[0].xpath('.//a/@href')==['https://www.gov.uk/government/publications/planning-application-fees']
            assert not notes[0].xpath('.//form|.//script|.//iframe')
            copy=notes[0].text_content()
            assert all(x in copy for x in ['England','8 December 2026','£575','£310','£548','£249'])
            changed_docs[path]=doc
            continue
        if editorial_release:
            assert old is not None
            contracts(old,new)
            old_doc,doc=html.fromstring(old),html.fromstring(new)
            for query in ['//form','//script[not(@type="application/ld+json")]',
                          '//section[@data-upg-download-offer]','//style','//*[@id]/@id']:
                def stable(d):
                    return [html.tostring(x,with_tail=False) if hasattr(x,'tag') else str(x) for x in d.xpath(query)]
                assert stable(old_doc)==stable(doc), f'Editorial change to protected elements: {path} -> {query}'
            assert doc.xpath('normalize-space(//title)') and doc.xpath('normalize-space(//h1)')
            assert len(doc.xpath('//head/meta[@name="description"]'))==1
            for obj in doc.xpath('//script[@type="application/ld+json"]/text()'):
                json.loads(obj)
            changed_docs[path]=doc
            continue
        if downloads_release:
            if path in release['offers']:
                expected=release['offers'][path]
                assert old is not None
                contracts(old,new)
                doc=html.fromstring(new)
                offer=doc.xpath('//section[@data-upg-download-offer]')
                assert len(offer)==1 and offer[0].get('data-upg-download-offer')==expected['sku']
                refs=offer[0].xpath('.//a/@href')
                assert refs==['/'+expected['sample_path'],expected['checkout']]
                assert re.fullmatch(r'https://payhip\.com/b/[A-Za-z0-9]+',refs[1])
                assert ('£'+expected['price']) in ' '.join(offer[0].xpath('.//a/text()'))
                assert not offer[0].xpath('.//script|.//form|.//iframe')
                strip_offer,count=re.subn(rb'<!-- UPG optional download: [a-z0-9-]+ -->.*?<!-- /UPG optional download -->\n',b'',new,flags=re.S)
                assert count==1
                strip_css,count=re.subn(rb'<style>\n\.upg-download-offer\{.*?</style>\n',b'',strip_offer,flags=re.S)
                assert count==1 and strip_css==old, 'Existing page content changed: '+path
                changed_docs[path]=doc
            else:
                assert old is None and re.fullmatch(r'downloads/ukpg-samples/[a-z0-9-]+-sample\.pdf',path)
                assert new.startswith(b'%PDF-') and new.rstrip().endswith(b'%%EOF')
            continue
        if pilot_release:
            assert old is not None
            if path.endswith('.html'):
                contracts(old,new)
                doc=html.fromstring(new)
                if path=='index.html':
                    assert not doc.xpath('//a[@href="/tools/planning-route-check/"]')
                    assert len(doc.xpath('//a[@href="/england/tools/planning-route-check/"]'))==4
                else:
                    assert len(doc.xpath('//div[@data-seo-pilot="2026-12"]'))==1
                    assert len(doc.xpath('//div[@data-seo-pilot="2026-12"]//li'))==3
                    assert doc.xpath('//div[@data-seo-pilot="2026-12"]//a[starts-with(@href,"https://")]')
                    assert doc.xpath('//title/text()')==doc.xpath('//h1/text()')
                changed_docs[path]=doc
            elif path==ENQUIRY_ASSET:
                subprocess.run(['node',str(ROOT/'.github/scripts/seo_pilot_enquiry.cjs'),str(ROOT/path)],check=True)
            else:
                raise AssertionError('Unexpected pilot file type: '+path)
            continue
        if search_release:
            if path.endswith('.html'):
                assert old is not None
                contracts(old,new)
                changed_docs[path]=html.fromstring(new)
            else:
                assert path=='assets/css/planning-journey.css' and old is None
            continue
        expected=source/path if record['kind'].startswith('recovered-reviewed-content') or record['kind']=='substantive-survey-lastmod' else source/'artifacts/phase-0-canary-site'/path
        expected_bytes=expected.read_bytes().replace(b'\r\n',b'\n')
        if record['kind'].startswith('source-checked-canary-with-preserved-checklist'):
            assert path in {'garden-rooms/index.html','england/projects/garden-rooms/index.html'}
            expected_bytes=expected_bytes.replace(b'</h1>',b'</h1>'+render_checklist('garden-rooms').encode(),1)
            assert new.count(b'id="project-evidence-checklist"')==1
        if record['kind'].endswith('-editorial-date'):
            assert b'Preparation guidance added 27 October 2026' in expected_bytes
            text=expected_bytes.decode('utf-8')
            text=re.sub(r'("dateModified":\s*")[^"]+(")',r'\g<1>2026-10-27\2',text)
            text=re.sub(r'(Content updated</strong>)\s*[^<]+',r'\g<1>27 October 2026',text)
            expected_bytes=text.encode('utf-8')
        if record['kind']=='substantive-survey-lastmod':
            pattern=rb'(<loc>https://ukplanningguide.co.uk/england/projects/garden-rooms/</loc>\s*<lastmod>)[^<]+(</lastmod>)'
            expected_bytes,count=re.subn(pattern,rb'\g<1>2026-10-27\2',expected_bytes)
            assert count==1
        assert sha(expected_bytes)==record['after_sha256'], 'Published bytes differ from the tested source: '+path
        if path.endswith('.html'):
            assert old is not None
            contracts(old,new)
            changed_docs[path]=html.fromstring(new)
    if ipswich_active:
        assert ipswich_edits=={'cards':79,'context':71}
    elif council_next_release and not search_active:
        assert list(next_edits.get(key,0) for key in COUNCIL_NEXT_RULES)==[107,9]
    elif council_release and not search_active:
        assert list(council_edits.get(key,0) for key in COUNCIL_SOURCE_RULES)==[92,9,24]
    # Every changed internal destination must exist in the retained full site.
    directories={str(Path(p).parent).replace('\\','/') for p in after}
    for path,doc in changed_docs.items():
        url=BASE_URL+'/'+path.removesuffix('index.html')
        for href in doc.xpath('//a/@href|//script/@src|//img/@src|//link/@href'):
            target=urlsplit(urljoin(url,href))
            if target.scheme not in {'https','http'} or target.netloc!='ukplanningguide.co.uk':continue
            target_path=unquote(target.path).strip('/')
            assert target_path in after or target_path in directories or not target_path, f'Broken changed link: {path} -> {href}'
    def metadata(path):
        doc=html.parse(str(ROOT/path))
        # Plain strings release each parsed document; lxml smart strings would
        # otherwise retain tens of thousands of complete DOM trees in memory.
        return BASE_URL+'/'+path.removesuffix('index.html'),[str(v) for v in doc.xpath('//link[@rel="canonical"]/@href')],' '.join(doc.xpath('//meta[@name="robots" or @name="googlebot"]/@content')).lower()
    with ThreadPoolExecutor(max_workers=4) as pool:
        emitted={}
        for count,(url,canonical,robots) in enumerate(pool.map(metadata,sorted(new_html)),1):
            emitted[url]=(canonical,robots)
            if count%5000==0:print(f'Validated metadata {count}/{len(new_html)}',flush=True)
    def sitemap_set(files,baseline=False):
        result=set()
        for p in sorted(files):
            if not (p=='sitemap.xml' or p.startswith('sitemaps/') and p.endswith('.xml')):continue
            doc=ET.fromstring(baseline_blobs[p] if baseline else (ROOT/p).read_bytes())
            if doc.tag.rsplit('}',1)[-1]!='urlset':continue
            for node in doc.findall('.//{*}url/{*}loc'):
                value=(node.text or '').strip()
                assert value not in result,'Duplicate sitemap URL: '+value
                result.add(value)
        return result
    old_urls=sitemap_set(before,True);new_urls=sitemap_set(after)
    assert old_urls==new_urls and len(new_urls)==release['sitemap_urls_after']==35195
    for url in new_urls:
        assert url in emitted and emitted[url][0]==[url] and 'noindex' not in emitted[url][1], 'Invalid full-site sitemap target: '+url
    protected=json.loads((ROOT/'.github/releases/protected-urls.json').read_text(encoding='utf-8'))
    assert len(protected)==len(set(protected))==975
    assert sum(url in emitted for url in protected)==954
    assert all(BASE_URL+urlsplit(url).path.rstrip('/')+'/' in emitted for url in protected)
    if not (search_release or pilot_release):
        assert (ROOT/'index.html').read_bytes().replace(b'\r\n',b'\n')==baseline_blobs['index.html'], 'Unapproved homepage refresh'
    report={'status':'passed','production_base':base,'tested_source_sha':release['tested_source_sha'],'changed_public_files':len(declared),'changed_html':len(changed_docs),'html_before':len(old_html),'html_after':len(new_html),'sitemap_urls':len(new_urls),'protected_sample':975,'existing_url_deletions':0,'canonical_script_form_robots_changes':0,'new_downloads':release['new_urls']}
    (ROOT/'release-qa-result.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,indent=2))

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--source',required=True);parser.add_argument('--index',action='store_true')
    args=parser.parse_args();main(args.source,args.index)
