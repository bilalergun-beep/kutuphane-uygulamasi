"""Experimental catalog adapters. Only exact ISBN MARC records are accepted."""
import os, re, shutil, subprocess, xml.etree.ElementTree as ET
import requests
import metadata

NS={'m':'http://www.loc.gov/MARC21/slim'}
def parse_marc(xml, isbn):
    root=ET.fromstring(xml)
    for rec in root.iter('{'+NS['m']+'}record'):
        def vals(tag, code):
            return [(s.text or '').strip(' /:;,') for f in rec.findall('m:datafield',NS) if f.get('tag')==tag for s in f.findall('m:subfield',NS) if s.get('code')==code and s.text]
        ids=[metadata.isbn_norm(re.split(r'\s|\(',v)[0]) for v in vals('020','a')]
        if isbn not in ids: continue
        def first(tag,code): return next(iter(vals(tag,code)), '')
        year=re.search(r'\b(?:18|19|20)\d{2}\b',first('264','c') or first('260','c'))
        pages=re.search(r'\b(\d+)\s*(?:s\.|p\.|sayfa|pages)',first('300','a'),re.I)
        original=first('041','h'); lang=first('041','a')
        return {'title':first('245','a'),'author':first('100','a'),'publisher':first('264','b') or first('260','b'),'publication_year':year.group() if year else '', 'page_count':pages.group(1) if pages else '', 'notes':'\n'.join(vals('520','a'))[:20000], 'genre':' / '.join(dict.fromkeys(vals('655','a') or vals('650','a')))[:250], 'origin':metadata.classify_origin(original_language=original,translated=bool(original and lang and original!=lang))}
    return {}

def lookup(isbn, source):
    name={'koha':'Halk Kütüphaneleri (KOHA)','odtu':'ODTÜ Kütüphanesi'}[source]
    try:
        endpoint=os.getenv('KOHA_SRU_URL' if source=='koha' else 'ODTU_SRU_URL','').strip()
        if endpoint:
            r=requests.get(endpoint,params={'version':'1.1','operation':'searchRetrieve','query':f'bath.isbn={isbn}','maximumRecords':5,'recordSchema':'marcxml'},timeout=(3,5),headers={'User-Agent':metadata.AGENT})
            r.raise_for_status(); xml=r.content
            if b'diagnostic' in xml and b'MARC21/slim' not in xml: return {},{name:'SRU sorgusu kabul edilmedi.'}
        elif source=='odtu' and shutil.which('yaz-client'):
            commands=f'format xml\nfind @attr 1=7 {isbn}\nshow 1+5\nquit\n'
            p=subprocess.run(['yaz-client','144.122.201.156:2100/biblios'],input=commands,text=True,capture_output=True,timeout=10)
            records=re.findall(r'<record\b[^>]*>.*?</record>',p.stdout,re.S)
            if not records: return {},{name:'MARC kaydı alınamadı; bağlantı veya sonuç kontrol edilmeli.'}
            xml=('<collection xmlns="http://www.loc.gov/MARC21/slim">'+''.join(records)+'</collection>').encode()
        else:
            return {},{name:'Bağlantı yapılandırılmadı (SRU adresi'+(' veya yaz-client' if source=='odtu' else '')+' gerekli).'}
        data=parse_marc(xml,isbn)
        return data,{name:'Bulundu' if data else 'Doğrulanmış ISBN kaydı yok'}
    except requests.HTTPError as e:
        return {},{name:f'HTTP {e.response.status_code}: katalog erişim hatası'}
    except (requests.RequestException, subprocess.TimeoutExpired, OSError, ET.ParseError, ValueError):
        return {},{name:'Katalog bağlantısı veya MARC yanıtı başarısız.'}
