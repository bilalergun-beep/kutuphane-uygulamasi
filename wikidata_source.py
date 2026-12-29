"""Bounded Wikidata lookup: exact ISBN or verified work title and author."""
import os, re, time
import requests
from metadata import norm, isbn_norm

API = 'https://www.wikidata.org/w/api.php'
HEADERS = {'User-Agent': os.getenv('WIKIDATA_USER_AGENT', 'KutuphaneMetadata/1.1 (library catalog lookup; contact: https://github.com/bilalergun-beep/kutuphane-uygulamasi)')}
WORK_TYPES = {'Q571','Q7725634','Q8261','Q47461344','Q49084','Q25379','Q1279564'}

def values(e,p):
    return [c.get('mainsnak',{}).get('datavalue',{}).get('value') for c in e.get('claims',{}).get(p,[]) if c.get('rank')!='deprecated']
def ids(e,p):
    return {v['id'] for v in values(e,p) if isinstance(v,dict) and 'id' in v}
def names(e):
    return {norm(v.get('value','')) for v in e.get('labels',{}).values()} | {norm(v.get('value','')) for group in e.get('aliases',{}).values() for v in group} | {norm(v.get('text','')) for p in ('P1476','P1680') for v in values(e,p) if isinstance(v,dict)}

def lookup(title,author,isbn='', alternate_titles=()):
    deadline=time.monotonic()+20
    stage='başlangıç'; calls=0; author_info='yazar araması yapılmadı'
    def get(**params):
        nonlocal calls
        remaining=deadline-time.monotonic()
        if remaining<=0 or calls>=18: raise requests.Timeout()
        calls+=1
        r=requests.get(API,params={'format':'json','maxlag':5,**params},headers=HEADERS,timeout=(min(2,remaining),min(3,remaining)))
        r.raise_for_status(); data=r.json()
        if 'error' in data: raise ValueError('API: '+str(data['error'].get('code','unknown'))[:60])
        return data
    def entities(keys):
        keys=sorted(set(keys))[:50]
        return get(action='wbgetentities',ids='|'.join(keys),props='labels|aliases|claims').get('entities',{}) if keys else {}
    def search(query,lang='tr'):
        return {x['id'] for x in get(action='wbsearchentities',search=query,language=lang,limit=8).get('search',[]) if x.get('id')}
    try:
        keys=set(); exact=set(); isbn=isbn_norm(isbn)
        titles=list(dict.fromkeys(x.strip() for x in (title,*alternate_titles) if isinstance(x,str) and x.strip()))[:3]
        title_norms={norm(x) for x in titles}
        if len(isbn) in (10,13):
            stage='ISBN arama'
            prop='P212' if len(isbn)==13 else 'P957'
            # Wikidata stores ISBN strings with or without hyphens; verify actual claim below.
            result=get(action='query',list='search',srsearch=f'haswbstatement:{prop}={isbn}',srnamespace=0,srlimit=8)
            keys.update(x['title'] for x in result.get('query',{}).get('search',[]) if re.fullmatch(r'Q\d+',x.get('title','')))
        stage='eser adı arama'
        for name in titles:
            keys.update(search(name,'tr' if name==title else 'en'))
        if not keys and title:
            keys.update(search(title,'en'))
        if not keys and author:
            stage='eser ve yazar arama'
            result=get(action='query',list='search',srsearch=title+' '+author,srnamespace=0,srlimit=8)
            keys.update(x['title'] for x in result.get('query',{}).get('search',[]) if re.fullmatch(r'Q\d+',x.get('title','')))
        if not keys and author:
            stage='yazar arama'
            author_keys=search(author,'en') | search(author,'tr')
            author_records=entities(author_keys)
            verified=[q for q,e in author_records.items() if norm(author) in names(e) and 'Q5' in ids(e,'P31')]
            author_info=f'Yazar: {author}; {len(verified)} doğrulanmış aday'
            # Search the author's works, but require title/ISBN evidence below.
            for q in verified[:2]:
                stage='yazarın eserleri'
                result=get(action='query',list='search',srsearch=f'haswbstatement:P50={q}',srnamespace=0,srlimit=20)
                keys.update(x['title'] for x in result.get('query',{}).get('search',[]) if re.fullmatch(r'Q\d+',x.get('title','')))
                for name in titles[:2]:
                    result=get(action='query',list='search',srsearch=f'haswbstatement:P50={q} {name}',srnamespace=0,srlimit=8)
                    keys.update(x['title'] for x in result.get('query',{}).get('search',[]) if re.fullmatch(r'Q\d+',x.get('title','')))
        stage='eser kayıtları'
        records=entities(keys)
        for q,e in records.items():
            if isbn and any(isbn_norm(v)==isbn for p in ('P212','P957') for v in values(e,p) if isinstance(v,str)): exact.add(q)
        linked=set().union(*(ids(e,'P629') for q,e in records.items() if q in exact or bool(title_norms & names(e)))) if records else set()
        if linked:
            stage='özgün eser kayıtları'; records.update(entities(linked))
        candidates=[e for q,e in records.items() if (q in exact or q in linked or bool(title_norms & names(e))) and not ids(e,'P629') and 'Q3331189' not in ids(e,'P31') and ids(e,'P31') & WORK_TYPES and ids(e,'P50')]
        if not candidates: return '', f'Doğrulanabilir eser yok ({len(keys)} aday); aranan: {", ".join(titles)}; {author_info}'
        stage='yazar doğrulama'
        people=entities(set().union(*(ids(e,'P50') for e in candidates)))
        matches=[e for e in candidates if norm(author) and ((len(ids(e,'P50'))==1 and any(norm(author) in names(people.get(q,{})) for q in ids(e,'P50'))) or any(norm(author)==norm(', '.join(order)) for order in _author_orders(e,people)))]
        if not matches: return '', 'Eser bulundu; yazar eşleşmedi'
        langs=[ids(e,'P407') for e in matches]
        if any(len(x)!=1 for x in langs) or len(set.union(*langs))!=1: return '', 'Özgün eser dili eksik veya çelişkili'
        return ('Yerli' if langs[0]=={'Q256'} else 'Yabancı'), f'Eser/yazar doğrulandı; yazar: {author}; özgün dil: {next(iter(langs[0]))}; aranan: {", ".join(titles)}'
    except requests.HTTPError as exc:
        return '', f'{stage}: HTTP {exc.response.status_code if exc.response is not None else "?"}'
    except requests.Timeout:
        return '', f'{stage}: zaman aşımı / sorgu süresi sınırı'
    except requests.ConnectionError:
        return '', f'{stage}: bağlantı kurulamadı'
    except requests.RequestException:
        return '', f'{stage}: ağ veya HTTP yanıt hatası'
    except (ValueError,KeyError,TypeError,AttributeError) as exc:
        return '', f'{stage}: '+(str(exc) if str(exc).startswith('API: ') else 'veri biçimi hatası')

def _author_orders(e,people):
    from itertools import permutations
    authors=ids(e,'P50')
    if not 1<len(authors)<=3: return []
    labels=[people.get(q,{}).get('labels',{}).get('tr',people.get(q,{}).get('labels',{}).get('en',{})).get('value','') for q in authors]
    return permutations(labels) if all(labels) else []


def catalog_titles(isbn, author, title=""):
    """Use ISBN-matched Open Library work titles only, never arbitrary search hits."""
    isbn=isbn_norm(isbn)
    if len(isbn) not in (10,13) or not norm(author): return [], 'ISBN/yazar eksik'
    try:
        r=requests.get('https://openlibrary.org/search.json',params={'q':'isbn:'+isbn,'fields':'key,title,author_name,isbn','limit':5},headers=HEADERS,timeout=(2,3))
        r.raise_for_status()
        titles=[]
        for doc in r.json().get('docs',[]):
            if isbn not in {isbn_norm(x) for x in doc.get('isbn',[])}: continue
            authors=doc.get('author_name',[])
            if norm(', '.join(authors))!=norm(author): continue
            name=doc.get('title','')
            if isinstance(name,str) and name.strip(): titles.append(name.strip())
            key=doc.get('key','')
            if re.fullmatch(r'/works/OL\d+W',key):
                try:
                    wr=requests.get('https://openlibrary.org'+key+'.json',headers=HEADERS,timeout=(2,3))
                    if wr.ok:
                        work=wr.json()
                        for alt in [work.get('title'), *work.get('other_titles',[])]:
                            if isinstance(alt,str) and alt.strip(): titles.append(alt.strip())
                except (requests.RequestException,ValueError,TypeError): pass
        alternatives=list(dict.fromkeys(x for x in titles if norm(x)!=norm(title)))[:2]
        return alternatives, ('ISBN/yazar doğrulandı; alternatif: '+', '.join(alternatives)) if alternatives else ('ISBN/yazar doğrulandı; farklı eser adı yok' if titles else 'Doğrulanmış alternatif ad yok')
    except requests.RequestException as exc:
        return [], 'Open Library alternatif ad bağlantı hatası'
    except (ValueError,TypeError,AttributeError):
        return [], 'Open Library alternatif ad veri hatası'


def author_origin(author):
    """Exact human name/alias, unambiguous citizenship; no edition-language guess."""
    if not norm(author): return '', 'Yazar eksik'
    try:
        keys=set()
        for lang in ('tr','en'):
            r=requests.get(API,params={'format':'json','action':'wbsearchentities','search':author,'language':lang,'limit':8},headers=HEADERS,timeout=(2,3)); r.raise_for_status()
            keys.update(x['id'] for x in r.json().get('search',[]) if re.fullmatch(r'Q\d+',x.get('id','')))
        if not keys: return '', 'Yazar bulunamadı'
        r=requests.get(API,params={'format':'json','action':'wbgetentities','ids':'|'.join(sorted(keys)),'props':'labels|aliases|claims'},headers=HEADERS,timeout=(2,3)); r.raise_for_status()
        matches=[e for e in r.json().get('entities',{}).values() if norm(author) in names(e) and 'Q5' in ids(e,'P31')]
        if len(matches)!=1: return '', 'Yazar eşleşmesi belirsiz'
        countries=ids(matches[0],'P27')
        if not countries: return '', 'Vatandaşlık bilgisi yok'
        local={'Q43','Q12560'}
        if countries & local: return 'Yerli', 'Wikidata: doğrulanmış yazar vatandaşlığı'
        return 'Yabancı', 'Wikidata: doğrulanmış yazar vatandaşlığı'
    except (requests.RequestException,ValueError,KeyError,TypeError): return '', 'Yazar sorgusu başarısız'
