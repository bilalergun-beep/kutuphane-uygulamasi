import re, unicodedata

def key(s):
    return ''.join(c for c in unicodedata.normalize('NFKD',str(s or '').casefold().replace('ı','i')) if c.isalnum())
ALIASES={key(x):'Ahmet Mithat Efendi' for x in ['Ahmed Midhat Efendi','Ahmed Midhat (Ahmet Mithat) Efendi','Ahmet Mithat Efendi','Ahmet Midhat Efendi']}
ALIASES.update({key(x):"Sabahattin Ali" for x in ["Sabahaddin Ali","Səbəhəddin Əli","Sabahattin Ali"]})
TITLE_ALIASES={key(x):y for x,y in [('Üss-i İnkılap','Üss-i İnkılap'),('Ussi Inklap','Üss-i İnkılap'),('Felatun Bey ile Rakım Efendi','Felatun Bey ile Rakım Efendi'),('Savas ve Baris','Savaş ve Barış'),('Suc ve Ceza','Suç ve Ceza')]}
PUBLISHER_ALIASES={key('Dergah Yayinlari'):'Dergâh Yayınları',key('Can Yayinlari'):'Can Yayınları',key('Yapi Kredi Yayinlari'):'Yapı Kredi Yayınları'}
TITLE_ALIASES[key("Hendeklerdeki Ihanet")]= "Hendeklerdeki İhanet"
TR_WORDS={key(w):w for w in ("İhanet","İstanbul","İnsan","İnkılap","İnanç","İlim","İletişim","İktisat","İstiklal","İstihbarat","Yayınları","Türkiye","Türkçe","Öğretim","Çocuk","Şehir","Günlük","Kültür")}
TR_WORDS.update({key(w):w for w in ("Alışkanlıklar","Küçük","Değişiklikler","Sonuçlar","Çıkartmalı","Parıltılı","Kızı")})
TITLE_ALIASES[key("Atomik Aliskanliklar - Kücük Degis iklikler Büyük Sonuclar") ]="Atomik Alışkanlıklar - Küçük Değişiklikler Büyük Sonuçlar"
TITLE_ALIASES[key("Atomik Aliskanliklar - Kücük Degisiklikler Büyük Sonuclar") ]="Atomik Alışkanlıklar - Küçük Değişiklikler Büyük Sonuçlar"
TITLE_ALIASES[key("Atomik Aliskanliklar - Kücük Degis ikler Büyük Sonuclar") ]="Atomik Alışkanlıklar - Küçük Değişiklikler Büyük Sonuçlar"
ALIASES[key("Collective")]="Kolektif"
CONNECT={'ve','ile','veya','yahut','ya','da','de','ki','ama','fakat','ancak'}
def casing(s):
    def word(m):
        w=m.group(); low=w.translate(str.maketrans('Iİ','ıi')).lower()
        if m.start()>0 and (low in CONNECT or (m.string[m.start()-1] in "-’'" and low in {"i","ı","u","ü","in","ın","un","ün"})):return low
        if w.isupper() and w in {'ISBN','TDK','TBMM','NATO','ABD','TÜBİTAK','II','III','IV','VI','VII','VIII','IX','XI','XII'}:return w
        return low[:1].translate(str.maketrans('iı','İI')).upper()+low[1:]
    return re.sub(r'[^\W\d_]+',word,' '.join(str(s or '').split()))
def clean(field,value):
    s=' '.join(str(value or '').split())
    if field=='title':
        s=re.sub(r'\s*;\s*Roman\s*\[Yazan\].*$', '', s, flags=re.I)
        s=re.sub(r'\s+[-–|]\s+(?:Türk Edebiyatı|Dünya Edebiyatı|Kitap Satın Al)$','',s,flags=re.I)
    if field=='title' and key(s) in TITLE_ALIASES:return TITLE_ALIASES[key(s)]
    if field=='publisher' and key(s) in PUBLISHER_ALIASES:return PUBLISHER_ALIASES[key(s)]
    if field=='author' and key(s) in ALIASES:return ALIASES[key(s)]
    if field in ('title','author','publisher') and any(c in s for c in 'Əə'):return s
    if field=='isbn':return re.sub(r'[\s-]+','',s).upper()
    if field=='shelf':return s.upper()
    if field=='genre':
        import metadata
        return metadata.category(s) or casing(s)
    if field in ("title","publisher") and (any(c in s for c in "çğıöşüÇĞİÖŞÜ") or field=="title"):
        s=re.sub(r"[^\W\d_]+",lambda m: TR_WORDS.get(key(m.group()),m.group()),s)
    return casing(s) if field in ('title','author','publisher') else s
FIELDS=('title','author','publisher','genre','isbn','shelf')
def changes(book):
    return {k:clean(k,getattr(book,k)) for k in FIELDS if clean(k,getattr(book,k))!=str(getattr(book,k) or '')}
