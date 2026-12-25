"""Conservative work-level origin lookup; no inference from author name or edition language."""
import requests
from metadata import norm

API='https://www.wikidata.org/w/api.php'
HEADERS={'User-Agent':'KutuphaneMetadata/1.0 (library catalog metadata lookup)'}

def get(**params):
    r=requests.get(API,params={'format':'json',**params},headers=HEADERS,timeout=(2,3)); r.raise_for_status(); return r.json()

def ids(entity, prop):
    return {c.get('mainsnak',{}).get('datavalue',{}).get('value',{}).get('id') for c in entity.get('claims',{}).get(prop,[]) if c.get('rank')!='deprecated' and isinstance(c.get('mainsnak',{}).get('datavalue',{}).get('value'),dict)}-{None}

def names(entity):
    return {norm(v.get('value','')) for v in entity.get('labels',{}).values()} | {norm(v.get('value','')) for group in entity.get('aliases',{}).values() for v in group}

def lookup(title,author):
    try:
        hits=get(action='wbsearchentities',search=title,language='tr',limit=5).get('search',[])
        keys=[x['id'] for x in hits if x.get('id')]
        if not keys: return '', 'Sonuç yok'
        works=get(action='wbgetentities',ids='|'.join(keys),props='labels|aliases|claims').get('entities',{})
        candidates=[w for w in works.values() if norm(title) in names(w) and ids(w,'P50') and ids(w,'P407')]
        authors=set().union(*(ids(w,'P50') for w in candidates)) if candidates else set()
        if not authors: return '', 'Doğrulanmış eser bulunamadı'
        people=get(action='wbgetentities',ids='|'.join(sorted(authors)[:50]),props='labels|aliases').get('entities',{})
        matches=[w for w in candidates if len(ids(w,'P50'))==1 and any(norm(author) in names(people.get(i,{})) for i in ids(w,'P50'))]
        # P407 is language of work; reject edition entities and ambiguous matches.
        matches=[w for w in matches if 'Q3331189' not in ids(w,'P31') and not ids(w,'P629') and ids(w,'P31') & {'Q571','Q7725634','Q8261','Q47461344','Q49084','Q25379','Q1279564'}]
        if len(matches)!=1: return '', 'Kesin eser/yazar eşleşmesi yok'
        langs=ids(matches[0],'P407')
        if len(langs)!=1: return '', 'Özgün dil belirsiz'
        return ('Yerli' if langs=={'Q256'} else 'Yabancı'), 'Eser ve yazar eşleşti; eser dili esas alındı'
    except (requests.RequestException,ValueError,KeyError,TypeError):
        return '', 'Bağlantı veya veri hatası'
