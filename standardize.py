import re, unicodedata

def key(s):
    return ''.join(c for c in unicodedata.normalize('NFKD',str(s or '').casefold().replace('ı','i')) if c.isalnum())
ALIASES={key(x):'Ahmet Mithat Efendi' for x in ['Ahmed Midhat Efendi','Ahmed Midhat (Ahmet Mithat) Efendi','Ahmet Mithat Efendi','Ahmet Midhat Efendi']}
CONNECT={'ve','ile','veya','yahut','ya','da','de','ki','ama','fakat','ancak'}
def casing(s):
    def word(m):
        w=m.group(); low=w.translate(str.maketrans('Iİ','ıi')).lower()
        if low in CONNECT and m.start()>0:return low
        if w.isupper() and w in {'ISBN','TDK','TBMM','NATO','ABD','TÜBİTAK','II','III','IV','VI','VII','VIII','IX','XI','XII'}:return w
        return low[:1].translate(str.maketrans('iı','İI')).upper()+low[1:]
    return re.sub(r'[^\W\d_]+',word,' '.join(str(s or '').split()))
def clean(field,value):
    s=' '.join(str(value or '').split())
    if field=='title':
        s=re.sub(r'\s+[-–|]\s+(?:Türk Edebiyatı|Dünya Edebiyatı|Kitap Satın Al)$','',s,flags=re.I)
    if field=='author' and key(s) in ALIASES:return ALIASES[key(s)]
    if field=='isbn':return re.sub(r'[\s-]+','',s).upper()
    if field=='shelf':return s.upper()
    if field=='genre':
        import metadata
        return metadata.category(s) or casing(s)
    return casing(s) if field in ('title','author','publisher') else s
FIELDS=('title','author','publisher','genre','isbn','shelf')
def changes(book):
    return {k:clean(k,getattr(book,k)) for k in FIELDS if clean(k,getattr(book,k))!=str(getattr(book,k) or '')}
