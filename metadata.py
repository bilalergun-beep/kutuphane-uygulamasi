"""Public catalog lookup; no login, bypass or personal data sent."""
import json, re, time, unicodedata
from urllib.parse import urljoin, urlparse, urlunparse
from urllib.robotparser import RobotFileParser
from functools import lru_cache
import requests
from bs4 import BeautifulSoup
AGENT='KutuphaneMetadata/1.0'
SITES=[('Kitapyurdu','https://www.kitapyurdu.com/index.php?route=product/search&filter_name=')]
def norm(s):
    return ''.join(c for c in unicodedata.normalize('NFKD',str(s).casefold().replace('ı','i')) if c.isalnum())
def isbn_norm(s): return re.sub('[^0-9X]','',str(s).upper())
class CatalogAccessError(ValueError):
    pass

_robots_blocked_until = {}

def robots(origin):
    if time.monotonic() < _robots_blocked_until.get(origin, 0):
        raise CatalogAccessError('Erişim kısıtlı (robots.txt); geçici olarak atlandı.')
    try:
        return _robots_rules(origin)
    except requests.HTTPError as exc:
        if exc.response is not None and exc.response.status_code in (401, 403, 429):
            _robots_blocked_until[origin] = time.monotonic() + 300
            raise CatalogAccessError(f'Erişim kısıtlı (robots.txt HTTP {exc.response.status_code}); 5 dakika sonra tekrar denenebilir.') from exc
        raise

@lru_cache(maxsize=16)
def _robots_rules(origin):
    r=requests.get(origin+'/robots.txt',headers={'User-Agent':AGENT},timeout=5)
    if r.status_code==404: return None
    r.raise_for_status(); p=RobotFileParser(); p.parse(r.text.splitlines()); return p

def page(url,host):
    for _ in range(4):
        p=urlparse(url)
        if p.scheme!='https' or p.hostname!=host: return None
        rules=robots('https://'+host)
        if rules and not rules.can_fetch(AGENT,url): raise CatalogAccessError("robots.txt erişime izin vermiyor")
        time.sleep(max(1, rules.crawl_delay(AGENT) or 0) if rules else 1)
        r=requests.get(url,headers={'User-Agent':AGENT},timeout=6,allow_redirects=False)
        if r.is_redirect: url=urljoin(url,r.headers['Location']); continue
        r.raise_for_status(); return BeautifulSoup(r.text,'html.parser')
    return None

def objects(v):
    if isinstance(v,dict):
        yield v
        for x in v.values(): yield from objects(x)
    elif isinstance(v,list):
        for x in v: yield from objects(x)

def classify_origin(original_language='', nationality='', translated=False):
    # Edition language is deliberately not used.
    lang=norm(original_language)
    nation=norm(nationality)
    if nation in ('turkish','turk','turkiye','turkey'): return 'Yerli'
    if nation in ('american','british','malawian','french','german','russian','amerikan','ingiliz','fransiz','alman','rus'): return 'Yabancı'
    if lang in ('en','eng','english','ingilizce','fr','fre','fra','french','fransizca','de','ger','deu','german','almanca','ru','rus','russian','rusca','es','spa','spanish','ispanyolca','it','ita','italian','italyanca','ja','jpn','japanese','japonca','ar','ara','arabic','arapca'): return 'Yabancı'
    if translated and lang not in ('tr','tur','turkish','turkce'): return 'Yabancı'
    return ''

def clean_category(value):
    value=re.sub(r'^\s*Kitap(?:\s*/\s*|\s+)', '', str(value), flags=re.I)
    value=re.sub(r'^Edebiyat\s+(?=[^/])', 'Edebiyat / ', value, flags=re.I) if '/' not in value else value
    return value.strip(' /')[:250]

def origin_fields(soup):
    # Retailers often use div/span pairs rather than tables.
    for node in soup.find_all(string=re.compile(r'^\s*(?:Çevirmen|Çeviren|Tercüman|Orijinal Dil(?:i)?|Özgün Dil(?:i)?)\s*[:：]?\s*$',re.I)):
        label=node.strip(); el=node.parent
        for candidate in (el.find_next_sibling(), el.parent.find_next_sibling() if el.parent else None):
            if not candidate: continue
            value=candidate.get_text(' ',strip=True)
            if not value or len(value)>100: continue
            if re.search(r'Dil',label,re.I):
                origin=classify_origin(original_language=value)
                if origin:return {'origin':origin}
            elif norm(value) not in ('yok','belirtilmemis','none') and re.fullmatch(r"[\w .’'-]{3,100}",value) and len(value.split())>=2:
                return {'origin':'Yabancı'}
    for el in soup.select('[itemprop="translator"]'):
        if el.get('content') or el.get_text(strip=True): return {'origin':'Yabancı'}
    for el in soup.select('tr, li, dt, .pr_producers > div'):
        t=el.get_text(' ',strip=True)
        if el.name=='dt' and el.find_next_sibling('dd'): t+=' '+el.find_next_sibling('dd').get_text(' ',strip=True)
        m=re.fullmatch(r'(?:Orijinal Dil(?:i)?|Özgün Dil(?:i)?|Çeviri Dili)\s*[:：]?\s*([^:]{2,40})',t,re.I)
        if m:
            value=classify_origin(original_language=m.group(1))
            if value:return {'origin':value}
        m=re.fullmatch(r'(?:Çevirmen|Çeviren|Tercüman)\s*[:：]?\s*(.{3,100})',t,re.I)
        if m and norm(m.group(1)) not in ('yok','belirtilmemis','none'): return {'origin':'Yabancı'}
    return {}

def html_fields(soup):
    out=origin_fields(soup)
    selectors={'notes':'#product_description, #product-description, .product-description, .pr_description, #description, [itemprop="description"]','genre':'.product-category a, .product-categories a, #product-category a, [itemprop="genre"]','title':'h1, [itemprop="name"]','author':'.pr_producers a, [itemprop="author"]','publisher':'.pr_producers__publisher a, [itemprop="publisher"]'}
    for key,sel in selectors.items():
        nodes=soup.select(sel)
        if nodes: out[key]=(' / '.join(dict.fromkeys(n.get_text(' ',strip=True) for n in nodes)) if key=='genre' else nodes[0].get_text(' ',strip=True))
    for row in soup.select('tr'):
        t=row.get_text(' ',strip=True)
        for key,pattern in [('page_count',r'Sayfa Sayısı\s*:?\s*(\d+)'),('publication_year',r'Yayın Tarihi\s*:?\s*[^\n]*?((?:19|20)\d{2})')]:
            m=re.search(pattern,t,re.I)
            if m:out[key]=m.group(1)
    for node in soup.find_all(string=re.compile(r'İlgili Kategoriler',re.I)):
        box=node.parent
        for _ in range(4):
            if not box or box.name in ('body','html'): break
            links=[a.get_text(' ',strip=True) for a in box.select('a[href]') if 'path=' in a['href'] or '/kategori/' in a['href']]
            links=[x for x in links if x and norm(x)!='kitap']
            if links:
                out['genre']=' / '.join(dict.fromkeys(links))[:250]; break
            box=box.parent
        if links: break
    img=soup.select_one('meta[property="og:image"]')
    if img and img.get('content','').startswith('https://'):out['cover_url']=img['content']
    return out

def verified_isbn(soup,isbn):
    if not isbn: return False
    for el in soup.select('[itemprop="isbn"], [itemprop="gtin13"], [itemprop="gtin"], meta[property="product:retailer_item_id"]'):
        if isbn_norm(el.get('content') or el.get('value') or el.get_text()) == isbn: return True
    for el in soup.select('tr, .pr_producers, .pr_details, li, dt'):
        t=el.get_text(' ',strip=True)
        if el.name=='dt' and el.find_next_sibling('dd'): t+=' '+el.find_next_sibling('dd').get_text(' ',strip=True)
        if re.search(r'ISBN|Barkod',t,re.I) and re.search(r'(?<!\d)'+r'[\s\-–]*'.join(map(re.escape,isbn))+r'(?!\d)',t,re.I): return True
    for el in soup.select('meta, input, [data-isbn], [data-barcode], [data-gtin], [data-sku]'):
        label=' '.join(str(el.get(k,'')) for k in ('name','property','id','itemprop'))
        vals=[el.get(k,'') for k in ('data-isbn','data-barcode','data-gtin','data-sku')]
        if re.search(r'isbn|barcode|barkod|gtin|sku',label,re.I): vals.extend([el.get('content',''),el.get('value','')])
        if any(isbn_norm(v)==isbn for v in vals): return True
    return bool(re.search(r'(?:ISBN(?:\s*[-–]?\s*1[03])?|Barkod(?:\s*(?:No|Numarası|Kodu))?|Stok Kodu|Ürün Kodu)\s*[:：]?\s*'+r'[\s\-–]*'.join(map(re.escape,isbn))+r'(?!\d)',soup.get_text(' ',strip=True),re.I))

def parse(soup,isbn,title='',author=''):
    if not soup:return {}
    visible=soup.get_text(" ",strip=True)
    verified=verified_isbn(soup,isbn)
    fallback=html_fields(soup)
    matched=bool(title and author and norm(fallback.get("title",""))==norm(title) and norm(fallback.get("author",""))==norm(author))
    if not (verified or (not isbn and matched)): fallback={}
    for script in soup.select('script[type="application/ld+json"]'):
        try: items=list(objects(json.loads(script.string or script.get_text())))
        except (ValueError,TypeError): continue
        for v in items:
            typ=v.get('@type',[]); typ=[typ] if isinstance(typ,str) else typ
            if not any(t in ('Book','Product') for t in typ):continue
            name=v.get('name',''); a=v.get('author',[]); a=a if isinstance(a,list) else [a]; a=', '.join(str(x.get('name','') if isinstance(x,dict) else x) for x in a)
            ids=[isbn_norm(v.get(k,'')) for k in ('isbn','gtin13','gtin','gtin14','gtin12','sku','mpn','productID','barcode')]
            if isbn:
                if isbn not in ids and (not verified or any(len(x) in (10,13,14) for x in ids)):continue
            elif not(title and author and norm(name)==norm(title) and norm(a)==norm(author)):continue
            img=v.get('image',''); img=img[0] if isinstance(img,list) and img else img; img=img.get('url','') if isinstance(img,dict) else img
            genre=v.get('genre') or v.get('category') or ''
            if isinstance(genre,list):genre=', '.join(str(x) for x in genre)
            if not genre:
                crumbs=[x.get('name','') for x in items if x.get('@type')=='ListItem' and x.get('name')]; genre=' / '.join(str(x) for x in crumbs[1:-1])
            desc=BeautifulSoup(str(v.get('description') or ''),'html.parser').get_text(' ',strip=True)
            if not desc:
                el=soup.select_one('#product_description, .product-description, [itemprop="description"]'); desc=el.get_text(' ',strip=True) if el else ''
            pub=v.get('publisher',''); pub=pub.get('name','') if isinstance(pub,dict) else pub
            result={'title':str(name),'author':a,'publisher':str(pub),'notes':desc[:20000],'genre':str(genre)[:250],'cover_url':img if isinstance(img,str) and img.startswith('https://') else ''}
            origin=classify_origin(v.get('originalLanguage',''), translated=bool(v.get('translator')))
            if origin: result['origin']=origin
            for key,value in fallback.items():
                if value and (key=="genre" or not result.get(key)):result[key]=value
            return result
    return fallback

def retail(site,isbn,title='',author='',report=None,search_text="",direct_url=""):
    from urllib.parse import quote
    name,base=site; host=urlparse(base).hostname
    try:
        if direct_url:
            u=urlparse(direct_url)
            if u.scheme!='https' or u.hostname!=host or not u.path.startswith('/kitap/'): raise ValueError('Geçerli Kitapyurdu kitap bağlantısı gerekli')
            result=parse(page(direct_url,host),isbn,title,author)
            if report is not None: report[name]='Bağlantı doğrulandı' if result else 'Bağlantıda kitap kimliği doğrulanamadı'
            return result
        terms=[search_text or isbn or title+' '+author]
        attempted=set(); errors=[]; counts=0
        for term in terms:
            try: soup=page(base+quote(term),host)
            except CatalogAccessError:
                raise
            except (requests.RequestException,ValueError) as exc:
                errors.append(str(exc)); continue
            if not soup: continue
            links=[]
            for a in soup.select('a[href]'):
                u=urljoin(base,a['href']); p=urlparse(u)
                if p.hostname==host and (re.search(r'/kitap/|/urun/|/product/',p.path,re.I) or re.search(r'product_id=',p.query)) and u not in links and u not in attempted: links.append(u)
            for u in links[:8]:
                attempted.add(u); counts+=1
                try: detail=page(u,host)
                except CatalogAccessError:
                    raise
                except (requests.RequestException,ValueError) as exc:
                    errors.append(str(exc)); continue
                result=parse(detail,isbn,title,author)
                if result:
                    if report is not None: report[name]="Bulundu: "+", ".join(k for k,v in result.items() if v)
                    return result
        if report is not None: report[name]=(f"ISBN doğrulanamadı ({counts} detay sayfası)" if counts else "Ürün bağlantısı bulunamadı") + ("; erişim hatası: "+"; ".join(dict.fromkeys(errors))[:350] if errors else "")

    except (requests.RequestException,ValueError,TypeError,KeyError) as exc:
        if report is not None: report[name]=str(exc)[:250]
    return {}

CATEGORIES=['Edebiyat','Tarih','Askerî','Araştırma – İnceleme','Bilim – Teknoloji','Psikoloji','Kişisel Gelişim','Çocuk – Gençlik','Biyografi – Anı','Felsefe','Din','Diğer']
def category(value):
    if not value: return ''
    if value in CATEGORIES: return value
    if norm(value) in ('roman','novel','novels'): return 'Roman'
    if norm(value) in ('fiction','generalfiction'): return 'Kurgu'
    if norm(value) in ('kurgu','foreignlanguage','foreignlanguagestudy','yabancidil'): return 'Kurgu' if norm(value)=='kurgu' else 'Yabancı Dil'
    if norm(value) in ('literarycriticism','literarycollections'): return 'Edebiyat'
    if norm(value) in ('business economics','businesseconomics','economics'): return 'Ekonomi'
    if norm(value) in ('education',): return 'Eğitim'
    if norm(value) in ('healthfitness',): return 'Sağlık'
    if norm(value) in ('comicsgraphicnovels',): return 'Çizgi Roman'
    v=norm(value)
    for label,words in [('Askerî',['asker','military','savunma']),('Çocuk – Gençlik',['cocuk','juvenile','children','youngadult']),('Biyografi – Anı',['biyografi','biography','memoir','hatirat']),('Tarih',['tarih','history']),('Psikoloji',['psikoloji','psychology']),('Kişisel Gelişim',['kisiselgelisim','selfhelp']),('Felsefe',['felsefe','philosophy']),('Din',['religion','ilahiyat','islam']),('Bilim – Teknoloji',['bilim','science','technology','teknoloji']),('Araştırma – İnceleme',['arastirma','inceleme','research']),('Edebiyat',['edebiyat','roman','fiction','literature','poetry','siir','hikaye'])]:
        if any(norm(w) in v for w in words): return label
    return ''


def title_retail(title,author,report):
    # Public catalog, same robots and host restrictions as ISBN lookup.
    from urllib.parse import quote
    name,base=SITES[0]; host=urlparse(base).hostname
    try:
        soup=page(base+quote(title+' '+author),host)
        links=[]
        for a in soup.select('a[href]') if soup else []:
            u=urljoin(base,a['href']); p=urlparse(u)
            if p.hostname==host and p.path.startswith('/kitap/') and u not in links: links.append(u)
        for u in links[:4]:
            detail=page(u,host); fields=html_fields(detail) if detail else {}
            if norm(title) in norm(fields.get('title','')) and fields.get('author') and (not author or norm(author) in norm(fields['author'])):
                d=parse(detail,'',fields['title'],fields['author'])
                if d: report[name]='Bulundu'; return d
        report[name]='Sonuç yok'
    except (requests.RequestException,ValueError,TypeError,KeyError) as exc: report[name]='erişim hatası: '+str(exc)[:150]
    return {}


def title_retail_candidates(title,author,report):
    # Test117: catalog cards first; optional supported search API for discovery.
    import os
    from urllib.parse import quote
    name,base=SITES[0]; host=urlparse(base).hostname; rows=[]; links=[]; errors=[]
    def product_url(raw):
        u=urljoin(base,raw); p=urlparse(u)
        return u if p.scheme=='https' and p.hostname==host and p.path.startswith('/kitap/') else ''
    try:
        soup=page(base+quote(title),host)
        for a in soup.select('a[href]') if soup else []:
            u=product_url(a['href']); img=a.find('img'); label=a.get_text(' ',strip=True) or a.get('title','') or (img.get('alt','') if img else '')
            if not u or u in links or not label or norm(title) not in norm(label): continue
            links.append(u)
            card=a.find_parent(class_='product-cr') or a.find_parent(class_='product-list-item') or a.find_parent(class_='product')
            if not card: continue
            writer=card.select_one('.author,.authors,.pr_producers__author,[itemprop=author],a[href*="author_id="],a[href*="/yazar/"]')
            pub=card.select_one('.publisher,.pr_producers__publisher,[itemprop=publisher],a[href*="publisher_id="],a[href*="/yayinevi/"]')
            if not writer: continue
            img=img or card.select_one('img'); cover=urljoin(u,img.get('data-src') or img.get('src','')) if img else ''
            rows.append(dict(title=label,author=writer.get_text(' ',strip=True),publisher=pub.get_text(' ',strip=True) if pub else '',cover_url=cover if cover.startswith('https://') else '',product_url=u))
    except Exception as e: errors.append(type(e).__name__+': '+str(e)[:120])
    if not rows and os.getenv('SERPER_API_KEY'):
        try:
            r=requests.post('https://google.serper.dev/search',headers={'X-API-KEY':os.environ['SERPER_API_KEY']},json={'q':'site:kitapyurdu.com/kitap/ '+title+' '+author,'gl':'tr','hl':'tr'},timeout=6);r.raise_for_status()
            links.extend(u for x in r.json().get('organic',[]) if (u:=product_url(x.get('link',''))))
        except Exception as e: errors.append('Serper: '+type(e).__name__)
    if not rows:
        for u in list(dict.fromkeys(links))[:3]:
            try:
                soup=page(u,host); d=html_fields(soup) if soup else {}
                if d.get('title') and d.get('author') and norm(title) in norm(d['title']): rows.append(dict(d,product_url=u))
            except Exception as e: errors.append(type(e).__name__+': '+str(e)[:120]);break
    report[name]=str(len(rows))+' sonuç'+('; erişim hatası: '+errors[-1] if errors else '')
    return rows[:30]


def serper_isbn(isbn,report):
    import os
    try:
        r=requests.post('https://google.serper.dev/search',headers={'X-API-KEY':os.environ['SERPER_API_KEY']},json={'q':'site:kitapyurdu.com/kitap/ '+isbn,'gl':'tr','hl':'tr'},timeout=6)
        r.raise_for_status()
        for item in r.json().get('organic',[])[:3]:
            url=item.get('link',''); u=urlparse(url)
            if u.scheme!='https' or u.hostname!=urlparse(SITES[0][1]).hostname or not u.path.startswith('/kitap/'): continue
            d=retail(SITES[0],isbn,report=report,direct_url=url)
            if d: return d
    except Exception as e: report['Serper ISBN']=str(e)[:120]
    return {}
