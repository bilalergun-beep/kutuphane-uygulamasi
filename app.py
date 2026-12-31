import os, io, json, unicodedata, uuid, base64, secrets, hashlib, hmac
from sqlalchemy.exc import IntegrityError
import re, html
from urllib.parse import urlparse
from datetime import date, datetime, timedelta
from flask import Flask, render_template, request, redirect, url_for, flash, send_file, jsonify, session, abort, has_request_context
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import or_, event, text, inspect, UniqueConstraint
from sqlalchemy.orm import with_loader_criteria, Session as SASession
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash
from openpyxl import Workbook, load_workbook
import requests
import metadata
import standardize
import time
from sqlalchemy.orm import selectinload, joinedload, defer
from functools import lru_cache

app = Flask(__name__)
secret_key = os.environ.get("SECRET_KEY")
if not secret_key:
    if os.environ.get("RENDER") or os.environ.get("FLASK_ENV") == "production":
        raise RuntimeError("SECRET_KEY ortam değişkeni tanımlanmalıdır.")
    secret_key = "local-development-only-change-before-deployment"
app.secret_key = secret_key
app.config["SQLALCHEMY_DATABASE_URI"] = os.environ.get("DATABASE_URL", "sqlite:///kutupphanem.db")
if app.config["SQLALCHEMY_DATABASE_URI"].startswith("postgres://"):
    app.config["SQLALCHEMY_DATABASE_URI"] = app.config["SQLALCHEMY_DATABASE_URI"].replace("postgres://", "postgresql://", 1)
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
if not app.config["SQLALCHEMY_DATABASE_URI"].startswith("sqlite"):
    app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {"pool_pre_ping": True, "pool_recycle": 300}
db = SQLAlchemy(app)

STANDARD_SHELVES = [f"{letter}{n}" for letter in "ABC" for n in range(1,6)]

def return_to_previous(default_endpoint="index", **values):
    """İşlemden sonra aynı yerel sayfaya dön; dış URL yönlendirmesine izin verme."""
    candidate = request.form.get("next") or request.args.get("next") or request.referrer
    if candidate:
        parsed = urlparse(candidate)
        if not parsed.netloc or parsed.netloc == request.host:
            return redirect(candidate)
    return redirect(url_for(default_endpoint, **values))


class Book(db.Model):
    id = db.Column(db.Integer, primary_key=True)  # envanter numarası
    library_id = db.Column(db.Integer, db.ForeignKey("library.id"), nullable=True, index=True)
    inventory_no = db.Column(db.Integer, nullable=True)
    title = db.Column(db.String(300), nullable=False)
    author = db.Column(db.String(250), default="")
    isbn = db.Column(db.String(30), index=True, default="")
    publisher = db.Column(db.String(200), default="")
    publication_year = db.Column(db.String(20), default="")
    edition = db.Column(db.String(50), default="")
    language = db.Column(db.String(80), default="")
    page_count = db.Column(db.String(20), default="")
    origin = db.Column(db.String(20), default="Belirtilmemiş")
    shelf = db.Column(db.String(40), default="A1", index=True)
    added_at = db.Column(db.Date, default=date.today, nullable=False)
    genre = db.Column(db.String(250), default="")
    acquisition = db.Column(db.String(30), default="Belirtilmemiş")
    cover_url = db.Column(db.String(1000), default="")
    cover_image = db.Column(db.Text, default="")

    @property
    def display_cover(self):
        return self.cover_image or self.cover_url
    donor = db.Column(db.String(250), default="")
    notes = db.Column(db.Text, default="")
    loans = db.relationship("Loan", backref="book", lazy=True, order_by="Loan.loan_date.desc()")
    __table_args__ = (UniqueConstraint("library_id", "inventory_no", name="uq_book_library_inventory"),)

    @property
    def active_loan(self):
        return next((x for x in self.loans if x.return_date is None), None)

@event.listens_for(Book, "before_insert")
@event.listens_for(Book, "before_update")
def normalize_book(mapper, connection, book):
    for k,v in standardize.changes(book).items():
        setattr(book,k,v)

class Loan(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    library_id = db.Column(db.Integer, db.ForeignKey("library.id"), nullable=True, index=True)
    book_id = db.Column(db.Integer, db.ForeignKey("book.id"), nullable=False, index=True)
    pbik = db.Column(db.String(80), nullable=True, index=True, default="")
    rank = db.Column(db.String(100), nullable=False)
    full_name = db.Column(db.String(200), nullable=False, index=True)
    loan_date = db.Column(db.Date, nullable=False, default=date.today)
    due_date = db.Column(db.Date, nullable=True)
    return_date = db.Column(db.Date, nullable=True)
    note = db.Column(db.Text, default="")
    duty = db.Column(db.String(200), default="")

class Library(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), unique=True, nullable=False)
    books = db.relationship("Book", backref="library", lazy=True)

class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="manager")
    active = db.Column(db.Boolean, nullable=False, default=True)
    email=db.Column(db.String(254),default="")
    verified=db.Column(db.Boolean,default=False)

class Patron(db.Model):
    pbik=db.Column(db.String(80),primary_key=True)
    password_hash=db.Column(db.String(255),nullable=False)
    full_name=db.Column(db.String(200),default="")
    rank=db.Column(db.String(100),default="")
    duty=db.Column(db.String(200),default="")
    email=db.Column(db.String(254),default="")
    verified=db.Column(db.Boolean,default=False)

class Reservation(db.Model):
    id=db.Column(db.Integer,primary_key=True)
    book_id=db.Column(db.Integer,index=True,nullable=False)
    library_id=db.Column(db.Integer,index=True,nullable=False)
    pbik=db.Column(db.String(80),index=True,nullable=False)
    title=db.Column(db.String(300),default="")
    created=db.Column(db.DateTime,default=datetime.utcnow)
    expires=db.Column(db.DateTime,nullable=False)
    state=db.Column(db.String(20),default="active")

class MailToken(db.Model):
    digest=db.Column(db.String(64),primary_key=True)
    kind=db.Column(db.String(20),nullable=False)
    account=db.Column(db.String(80),nullable=False)
    mode=db.Column(db.String(10),nullable=False)
    email=db.Column(db.String(254),nullable=False)
    expires=db.Column(db.DateTime,nullable=False)

class ImportBatch(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    token = db.Column(db.String(36), unique=True, nullable=False, index=True)
    library_id = db.Column(db.Integer, nullable=False, index=True)
    payload = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

class UserLibrary(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="CASCADE"), nullable=False)
    library_id = db.Column(db.Integer, db.ForeignKey("library.id", ondelete="CASCADE"), nullable=False)
    __table_args__ = (db.UniqueConstraint("user_id", "library_id"),)

LIBRARY_NAMES = [
    "Öğretim Başkanlığı Kütüphanesi",
    "1'nci J.Komd.Eğt.Tb.K.lığı Kütüphanesi",
    "2'nci J.Komd.Eğt.Tb.K.lığı Kütüphanesi",
    "Sosyal Tesis Müdürlüğü Kütüphanesi"
]
OLD_LIBRARY_NAMES = [
    "Safranbolu Jandarma Komando Eğitim Merkez Komutanlığı Öğretim Başkanlığı Kütüphanesi",
    "Birinci Tabur Kütüphanesi", "İkinci Tabur Kütüphanesi", "Sosyal Tesis Kütüphanesi"
]

def normalize_search(value):
    """Türkçe/İngilizce karakter farklarını kaldırarak arama metnini normalize eder."""
    value = str(value or "").casefold().translate(str.maketrans({"ı": "i", "İ": "i", "ş": "s", "ğ": "g", "ü": "u", "ö": "o", "ç": "c"}))
    value = unicodedata.normalize("NFKD", value)
    return "".join(ch for ch in value if not unicodedata.combining(ch))

def matches_search(query, *values):
    needle = normalize_search(query)
    return not needle or any(needle in normalize_search(value) for value in values if value is not None)

def current_role(): return session.get("role")
def current_library_id(): return session.get("library_id")
def next_inventory_no(library_id):
    """Seçili kütüphanedeki kullanılmayan en küçük pozitif envanter numarası."""
    used = {n for (n,) in db.session.query(Book.inventory_no).filter_by(library_id=library_id).all() if n is not None}
    used.update(x.inventory_no for x in db.session.new if isinstance(x, Book) and x.library_id == library_id and x.inventory_no is not None)
    candidate = 1
    while candidate in used: candidate += 1
    return candidate

def manual_shelf_for_current_library():
    first = Library.query.filter_by(name=LIBRARY_NAMES[0]).first()
    return bool(first and current_library_id() != first.id)
def require_admin(fn):
    @wraps(fn)
    def wrapped(*a, **kw):
        if current_role() not in ("main_admin", "manager"): abort(403)
        if current_role() == "manager" and current_library_id() not in session.get("library_ids", []): abort(403)
        return fn(*a, **kw)
    return wrapped

def require_main(fn):
    @wraps(fn)
    def wrapped(*a, **kw):
        if current_role() != "main_admin": abort(403)
        return fn(*a, **kw)
    return wrapped

@event.listens_for(SASession, "do_orm_execute")
def _scope_library(execute_state):
    # Uygulama ilk açılırken request/session bağlamı bulunmaz; kapsam filtresi
    # yalnızca gerçek HTTP isteklerinde uygulanmalıdır.
    if not has_request_context(): return
    if not execute_state.is_select or session.get("role") == "viewer" or execute_state.execution_options.get("all_libraries"): return
    lid = session.get("library_id")
    if not lid: return
    execute_state.statement = execute_state.statement.options(
        with_loader_criteria(Book, lambda cls: cls.library_id == lid, include_aliases=True),
        with_loader_criteria(Loan, lambda cls: cls.library_id == lid, include_aliases=True))

@app.before_request
def start_timer():
    from flask import g
    g.started_at=time.perf_counter()

@app.after_request
def response_timer(response):
    from flask import g
    if hasattr(g,"started_at"):
        elapsed=(time.perf_counter()-g.started_at)*1000
        response.headers["Server-Timing"]=f"app;dur={elapsed:.1f}"
        if request.endpoint != "static": app.logger.warning("Test79 timing %s %.1f ms",request.endpoint,elapsed)
    if request.endpoint == "static" and request.args.get("v") == "57" and request.view_args.get("filename") in ("style.css","app.js") and response.status_code in (200,304):
        response.headers["Cache-Control"]="public, max-age=31536000, immutable"
    return response

@app.before_request
def access_control():
    endpoint=request.endpoint or ""
    if endpoint == "static": return
    open_endpoints={"login", "static", "forgot", "mail_token", "change_password"}
    if request.method == "POST" and endpoint in {"login","forgot","mail_token","profile","change_password","reserve","cancel_reservation","request_action","delete_request_history","new_loan","patrons56","patron_reset56"}:
        token=session.get("csrf")
        if not token or not hmac.compare_digest(token,request.form.get("csrf", "") or request.headers.get("X-CSRF-Token", "")): abort(400)
    if session.get("role")=="viewer" and not db.session.get(Patron,session.get("pbik","")):
        session.clear()
    if session.get("user_id"):
        user=db.session.get(User,session["user_id"])
        if not user or not user.active:
            session.clear(); return redirect(url_for("login"))
        session["role"]=user.role
        from flask import g
        g.menu_libraries = Library.query.order_by(Library.id).all() if user.role=="main_admin" else Library.query.join(UserLibrary, UserLibrary.library_id==Library.id).filter(UserLibrary.user_id==user.id).order_by(Library.id).all()
        ids=[x.id for x in g.menu_libraries]
        session["library_ids"]=ids
        if session.get("library_id") not in ids: session["library_id"]=ids[0] if ids else None
    if endpoint in open_endpoints or endpoint.startswith("static"): return
    if not session.get("user_id") and session.get("role") != "viewer": return redirect(url_for("login"))
    if session.get("role") == "viewer" and endpoint not in {"viewer_catalog", "book_detail", "book_cover", "logout", "profile", "my_books", "reserve", "cancel_reservation", "change_password"}: return redirect(url_for("viewer_catalog"))

@app.context_processor
def inject_globals():
    from flask import g
    menu = getattr(g,"menu_libraries",[])
    return {"csrf": session.setdefault("csrf",secrets.token_hex(24)), "standard_shelves": STANDARD_SHELVES, "today": date.today().isoformat(),
            "role": session.get("role"), "is_viewer": session.get("role")=="viewer",
            "is_main_admin": session.get("role")=="main_admin",
            "current_library": next((lib for lib in menu if lib.id==session.get("library_id")),None), "libraries_for_menu": menu, "viewer_libraries60": Library.query.order_by(Library.id).all() if session.get("role")=="viewer" else []}

@app.route("/")
@require_admin
def index():
    total=Book.query.count()
    # Group lightweight rows first, without loading cover blobs for the entire catalog.
    rows=db.session.query(Book.id,Book.isbn,Book.title,Book.author,Book.publisher,Book.edition).order_by(Book.added_at.desc(),Book.id.desc()).all()
    groups={}
    for r in rows:
        isbn=metadata.isbn_norm(r.isbn or "")
        if len(isbn)==10 and isbn[:9].isdigit() and sum((10-i)*(10 if c=="X" else int(c)) for i,c in enumerate(isbn))%11==0:
            stem="978"+isbn[:9]; isbn=stem+str((-sum(int(c)*(1 if i%2==0 else 3) for i,c in enumerate(stem)))%10)
        key=("isbn",isbn) if len(isbn) in (10,13) else ("work",standardize.key(standardize.clean("title",r.title)),standardize.key(standardize.clean("author",r.author)),standardize.key(r.publisher),standardize.key(r.edition)) if r.title and r.author else ("id",r.id)
        if key not in groups: groups[key]=[r.id,0]
        groups[key][1]+=1
    chosen=list(groups.values())[:5]
    recent_counts=dict(chosen)
    books_by_id={b.id:b for b in Book.query.filter(Book.id.in_(recent_counts)).all()}
    recent=[books_by_id[i] for i in recent_counts if i in books_by_id]
    active=Loan.query.options(joinedload(Loan.book).defer(Book.cover_image)).filter(Loan.return_date.is_(None)).order_by(Loan.loan_date.desc(),Loan.id.desc()).all()
    overdue=[l for l in active if l.due_date and l.due_date < date.today()]
    people={}
    for loan in active:
        people[loan.rank+"|"+loan.full_name]={"rank":loan.rank,"name":loan.full_name,"count":people.get(loan.rank+"|"+loan.full_name,{}).get("count",0)+1}
    return render_template("dashboard.html",total=total,loaned=len(active),on_shelf=total-len(active),people_count=len(people),recent=recent,recent_counts=recent_counts,active=active[:10],overdue=len(overdue))

ACQUISITIONS = ("Bağış", "Satın alma", "Devir", "Diğer", "Belirtilmemiş")
def standard_shelves_for(library_id):
    library = db.session.get(Library, library_id) if library_id else None
    return STANDARD_SHELVES if library and library.name in (LIBRARY_NAMES[0], OLD_LIBRARY_NAMES[0]) else []

def filter_options(rows, library_id=None):
    shelves = {value.casefold(): value for value in standard_shelves_for(library_id)}
    genres = {}
    for b in rows:
        for value, target in ((b.shelf, shelves), (b.genre, genres)):
            value = (value or "").strip()
            if value: target.setdefault(value.casefold(), value)
    return sorted(shelves.values(), key=str.casefold), sorted(genres.values(), key=str.casefold)

def catalog_filters(rows, library_id=None):
    shelf = request.args.get("shelf", "")
    genre = request.args.get("genre", "")
    shelves, genres = filter_options(rows, library_id)
    def match(value, selected):
        value = (value or "").strip()
        return not selected or (not value if selected == "__blank__" else value.casefold() == selected.casefold())
    return [b for b in rows if match(b.shelf, shelf) and match(b.genre, genre)], dict(shelf=shelf, genre=genre, shelves=shelves, genres=genres)

def save_metadata(b):
    cover = request.form.get("cover_url", "").strip()[:1000]
    b.cover_url = cover if cover.startswith("https://") else ""
    image = request.form.get("cover_image", "")
    if image == "__remove__": b.cover_image = ""
    elif image.startswith("data:image/jpeg;base64,") and len(image) < 800000:
        try:
            raw=base64.b64decode(image.split(",",1)[1],validate=True)
            if raw.startswith(b"\xff\xd8") and raw.endswith(b"\xff\xd9"): b.cover_image=image
        except ValueError: pass
    b.genre = request.form.get("genre", "").strip()[:250]
    b.acquisition = request.form.get("acquisition", "Belirtilmemiş")
    if b.acquisition not in ACQUISITIONS: b.acquisition = "Belirtilmemiş"
    b.donor = request.form.get("donor", "").strip()[:250] if b.acquisition == "Bağış" else ""

SHARED_FIELDS = ("title","author","publisher","publication_year","edition","language","page_count","origin","genre","notes","cover_url","cover_image")
def isbn_peers(book):
    isbn=metadata.isbn_norm(book.isbn or "")
    if len(isbn) not in (10,13): return []
    with db.session.no_autoflush:
        rows=Book.query.filter_by(library_id=book.library_id).filter(Book.isbn.isnot(None),Book.isbn!="").all()
    return [x for x in rows if x is not book and isbn_equivalent(x.isbn,isbn)]

def share_fields(book, fields):
    peers=isbn_peers(book)
    for x in peers:
        for k in fields: setattr(x,k,getattr(book,k))
    return len(peers)

def share_cover(book, explicit=False):
    if explicit: return share_fields(book,("cover_image","cover_url"))
    if not book.display_cover:
        existing=next((x for x in isbn_peers(book) if x.display_cover),None)
        if existing: book.cover_image=existing.cover_image or ""; book.cover_url=existing.cover_url or ""

def manual_cover_changed():
    return request.form.get("cover_dirty")=="1"

@app.route("/metadata/standardize", methods=["GET","POST"])
@require_admin
def standardize_books():
    rows=Book.query.filter_by(library_id=current_library_id()).order_by(Book.inventory_no).all()
    changes=[(b,standardize.changes(b)) for b in rows]
    changes=[(b,c) for b,c in changes if c]
    if request.method=="POST":
        if request.form.get("token") != session.pop("standardize_token",None): abort(400)
        for b,c in changes:
            if str(b.id) in request.form.getlist("ids"):
                for k,v in c.items(): setattr(b,k,v)
                share_fields(b,[k for k in c if k in SHARED_FIELDS])
        db.session.commit(); flash("Seçilen kitap bilgileri standartlaştırıldı.","success")
        return redirect(url_for("books"))
    token=uuid.uuid4().hex; session["standardize_token"]=token
    return render_template("standardize.html",changes=changes,token=token)

@app.route("/book/<int:book_id>/cover")
def book_cover(book_id):
    if current_role() not in ("viewer","manager","main_admin"): abort(403)
    b=Book.query.get_or_404(book_id)
    if not b.cover_image: abort(404)
    try: raw=base64.b64decode(b.cover_image.split(",",1)[1],validate=True)
    except (ValueError,IndexError): abort(404)
    import hashlib
    response=send_file(io.BytesIO(raw),mimetype="image/jpeg",etag=hashlib.sha256(raw).hexdigest(),max_age=300)
    response.cache_control.public=False
    response.cache_control.private=True
    return response

@app.route("/book/<int:book_id>/detail")
def book_detail(book_id):
    if current_role() not in ("viewer", "manager", "main_admin"): abort(403)
    if current_role() != "viewer" and current_library_id() not in session.get("library_ids", []): abort(403)
    b = Book.query.get_or_404(book_id)
    return render_template("book_detail.html", b=b, reservation=active_reservations().filter_by(book_id=b.id).first())

app.jinja_env.filters["bookclean"] = lambda value, field: standardize.clean(field,value)

@app.route("/books")
@require_admin
def books():
    q=request.args.get("q","").strip(); shelf=request.args.get("shelf",""); origin=request.args.get("origin",""); status=request.args.get("status","")
    lid=current_library_id()
    active=Book.loans.any(Loan.return_date.is_(None))
    base=Book.query.filter(Book.library_id==lid)
    rows=base.with_entities(Book.id,Book.inventory_no,Book.title,Book.author,Book.isbn,Book.page_count,Book.shelf,Book.genre,Book.origin,active.label('loaned')).all()
    total=len(rows); loaned=sum(bool(b.loaned) for b in rows)
    result,filters=catalog_filters(rows,lid)
    if origin: result=[b for b in result if b.origin==origin]
    if q: result=[b for b in result if matches_search(q,b.title,b.author,b.isbn,b.inventory_no)]
    reserved_ids={r.book_id for r in active_reservations().filter_by(library_id=lid).all()}
    if status=='loaned': result=[b for b in result if b.loaned]
    elif status=='shelf': result=[b for b in result if not b.loaned and b.id not in reserved_ids]
    elif status=='reserved': result=[b for b in result if b.id in reserved_ids]
    sort=request.args.get('sort','no'); direction=request.args.get('dir','asc')
    fields={'no':'inventory_no','title':'title','author':'author','isbn':'isbn','pages':'page_count','shelf':'shelf','status':'loaned'}
    if sort not in fields: sort='no'
    def key(b):
        v=getattr(b,fields[sort]); v=('Personelde' if v else 'Rafta') if sort=='status' else v
        if sort in ('no','pages'): return (int(v) if str(v).isdigit() else -1,b.id)
        return (tuple((0,int(x)) if x.isdigit() else (1,x) for x in re.split(r'(\d+)',normalize_search(v or ''))),b.id)
    result.sort(key=key,reverse=direction=='desc')
    count=len(result); pages=max(1,(count+19)//20); page=max(1,min(pages,request.args.get('page',1,type=int)))
    ids=[b.id for b in result[(page-1)*20:page*20]]
    found={b.id:b for b in base.options(selectinload(Book.loans)).filter(Book.id.in_(ids)).all()}
    return render_template('index.html',reserved_ids={r.book_id for r in active_reservations().filter_by(library_id=lid).all()},books=[found[i] for i in ids if i in found],total=total,loaned=loaned,q=q,origin=origin,status=status,next_url=request.full_path,page=page,pages=pages,count=count,sort=sort,direction=direction,**filters)

@app.route("/personnel")
@require_admin
def personnel():
    q=request.args.get("q","").strip()
    rows={}
    for loan in Loan.query.options(joinedload(Loan.book).defer(Book.cover_image)).order_by(Loan.loan_date.desc()).all():
        key=loan.pbik or loan.rank+"|"+loan.full_name
        if q and q.lower() not in (loan.rank+" "+loan.full_name+" "+(loan.pbik or "")+" "+(loan.duty or "")).lower(): continue
        if key not in rows: rows[key]={"rank":loan.rank,"name":loan.full_name,"active":[],"history":0,"last":loan.loan_date,"id":loan.id,"pbik":loan.pbik,"duty":loan.duty}
        rows[key]["history"]+=1
        if loan.return_date is None: rows[key]["active"].append(loan)
    if current_role()=="main_admin":
        for a in Patron.query.all():
            if not a.full_name: continue
            if q and normalize_search(q) not in normalize_search(" ".join([a.pbik,a.rank or "",a.full_name,a.duty or ""])): continue
            if a.pbik not in rows: rows[a.pbik]={"rank":a.rank or "","name":a.full_name,"active":[],"history":0,"last":None,"id":None,"pbik":a.pbik,"duty":a.duty or ""}
            else: rows[a.pbik].update(rank=a.rank or "",name=a.full_name,duty=a.duty or "")
    for r in active_reservations().filter_by(library_id=current_library_id()).all():
        a=db.session.get(Patron,r.pbik)
        if not a: continue
        if q and normalize_search(q) not in normalize_search(" ".join([a.pbik,a.rank or "",a.full_name or "",a.duty or ""])): continue
        if r.pbik not in rows: rows[r.pbik]={"rank":a.rank or "","name":a.full_name or a.pbik,"active":[],"history":0,"last":None,"id":None,"pbik":a.pbik,"duty":a.duty or ""}
        rows[r.pbik]["requests60"]=rows[r.pbik].get("requests60",0)+1
    people=sorted(rows.values(),key=lambda x:normalize_search(x["name"]))
    count=len(people); pages=max(1,(count+19)//20); page=max(1,min(pages,request.args.get('page',1,type=int)))
    return render_template("personnel.html",people=people,page_people=people[(page-1)*20:page*20],q=q,count=count,page=page,pages=pages)

@app.route("/reports")
@require_admin
def reports():
    all_books=db.session.query(Book.origin).all(); all_loans=Loan.query.all()
    active=[l for l in all_loans if l.return_date is None]
    overdue=[l for l in active if l.due_date and l.due_date < date.today()]
    return render_template("reports.html",total=len(all_books),active=len(active),returned=sum(1 for l in all_loans if l.return_date),overdue=len(overdue),local=sum(1 for b in all_books if b.origin=="Yerli"),foreign=sum(1 for b in all_books if b.origin=="Yabancı"))

@app.route("/settings")
@require_admin
def settings():
    return render_template("settings.html")

@app.route("/book/new",methods=["GET","POST"])
@require_admin
def new_book():
    if request.method=="POST":
        title=request.form.get("title","").strip()
        if not title:
            flash("Kitap adı zorunludur.","error"); return redirect(url_for("new_book", next=request.form.get("next", url_for("books"))))
        try:
            nums=request.form.getlist("copy_no") or [request.form.get("inventory_no") or next_inventory_no(current_library_id())]
            shelves=request.form.getlist("copy_shelf") or [request.form.get("shelf", "")]
            nums=[int(x) for x in nums]
            if not 1<=len(nums)<=200 or len(nums)!=len(shelves) or min(nums)<1 or max(nums)>2147483647 or len(set(nums))!=len(nums): raise ValueError()
            if Book.query.filter(Book.library_id==current_library_id(),Book.inventory_no.in_(nums)).first(): raise ValueError()
        except (ValueError,TypeError):
            flash("Envanter numaraları geçersiz, tekrar ediyor veya kullanımda. Hiçbir nüsha kaydedilmedi.","error")
            return render_template("book_form.html",book=None, draft=request.form, copy_rows=list(zip(request.form.getlist("copy_no"),request.form.getlist("copy_shelf"))), shelves=standard_shelves_for(current_library_id()),acquisitions=ACQUISITIONS,suggested_inventory_no=next_inventory_no(current_library_id()),next_url=request.form.get("next",url_for("books"))),400
        for number,shelf in zip(nums,shelves):
            b=Book(library_id=current_library_id(),inventory_no=number,title=title,shelf=shelf.strip()[:40])
            for field in ("author","isbn","publisher","publication_year","page_count","origin","notes"):
                setattr(b,field,request.form.get(field,"").strip())
            save_metadata(b); share_cover(b,manual_cover_changed()); db.session.add(b)
        try: db.session.commit()
        except IntegrityError:
            db.session.rollback(); flash("Envanter numarası çakıştı; hiçbir nüsha kaydedilmedi.","error"); return redirect(url_for("new_book"))
        flash(f"{len(nums)} nüsha kaydedildi.","success")
        return return_to_previous("books")
    source_book=Book.query.filter_by(id=request.args.get("copy",type=int),library_id=current_library_id()).first() if request.args.get("copy") else None
    return render_template("book_form.html",book=None,source_book=source_book,shelves=standard_shelves_for(current_library_id()), acquisitions=ACQUISITIONS,suggested_inventory_no=next_inventory_no(current_library_id()),next_url=request.args.get("next", url_for("books")))

@app.route("/book/<int:book_id>/edit",methods=["GET","POST"])
@require_admin
def edit_book(book_id):
    b=Book.query.get_or_404(book_id)
    if request.method=="POST":
        inventory_raw=request.form.get("inventory_no","").strip()
        try: new_inventory=int(inventory_raw)
        except ValueError:
            flash("Envanter numarası pozitif bir tam sayı olmalıdır.","error"); return redirect(url_for("edit_book",book_id=b.id, next=request.form.get("next", url_for("books"))))
        conflict=Book.query.filter(Book.library_id==b.library_id,Book.inventory_no==new_inventory,Book.id!=b.id).first()
        if new_inventory < 1 or conflict:
            flash("Bu envanter numarası bu kütüphanede zaten kullanılıyor veya geçersiz.","error"); return redirect(url_for("edit_book",book_id=b.id, next=request.form.get("next", url_for("books"))))
        before={k:getattr(b,k) for k in SHARED_FIELDS}
        b.inventory_no=new_inventory
        for field in ["title","author","isbn","publisher","publication_year","page_count","origin","notes"]:
            setattr(b,field,request.form.get(field,"").strip())
        b.shelf=request.form.get("shelf", "").strip()
        save_metadata(b)
        changed=[k for k in SHARED_FIELDS if getattr(b,k)!=before[k]]
        if manual_cover_changed(): changed=list(set(changed)|{"cover_url","cover_image"})
        share_fields(b, changed)
        db.session.commit(); flash("Kitap güncellendi.","success"); return return_to_previous("books")
    return render_template("book_form.html",book=b,shelves=standard_shelves_for(b.library_id), acquisitions=ACQUISITIONS,next_url=request.args.get("next", url_for("books")))

@app.route("/book/<int:book_id>/delete",methods=["POST"])
@require_admin
def delete_book(book_id):
    b=Book.query.get_or_404(book_id)
    if b.active_loan or active_reservations().filter_by(book_id=b.id).first():
        flash("Ödünçteki veya rezerve kitap silinemez. Önce iade alın.","error")
    else:
        for loan in b.loans: db.session.delete(loan)
        db.session.delete(b); db.session.commit(); flash("Kitap silindi.","success")
    return return_to_previous("books")

@app.get('/loan/person-search')
@require_admin
def loan_person_search():
    q=request.args.get('q','').strip()[:200]
    if len(q)<2: return jsonify([])
    rows=[dict(pbik=p.pbik,full_name=p.full_name,rank=p.rank or '',duty=p.duty or '') for p in Patron.query.all() if p.full_name and matches_search(q,p.full_name,p.pbik)]
    seen={(r['pbik'],normalize_search(r['full_name'])) for r in rows}
    for l in Loan.query.order_by(Loan.id.desc()).all():
        key=(l.pbik or '',normalize_search(l.full_name))
        if key not in seen and matches_search(q,l.full_name,l.pbik):
            rows.append(dict(pbik=l.pbik or '',full_name=l.full_name,rank=l.rank or '',duty=l.duty or '')); seen.add(key)
    response=jsonify(rows[:20]); response.headers['Cache-Control']='no-store'; return response

@app.route("/loan/new/<int:book_id>",methods=["GET","POST"])
@require_admin
def new_loan(book_id):
    b=Book.query.get_or_404(book_id)
    if b.active_loan:
        flash("Bu Kitap Ödünçte.","error"); return redirect(url_for('books'))
    reservation=active_reservations().filter_by(book_id=b.id,library_id=b.library_id).first()
    if reservation:
        if request.method=='GET':
            return render_template('loan_reserved65.html',book=b,patron=db.session.get(Patron,reservation.pbik))
        lock_operations()
        reservation=active_reservations().filter_by(book_id=b.id,library_id=b.library_id).first()
        patron=db.session.get(Patron,reservation.pbik) if reservation else None
        if not patron or Loan.query.filter_by(book_id=b.id,return_date=None).first() or loan_count(patron.pbik)>=3:
            db.session.rollback(); flash('Kitap Uygun Değil veya Ödünç Hakkı Dolu.','error'); return redirect(url_for('books'))
        db.session.add(Loan(book_id=b.id,library_id=b.library_id,pbik=patron.pbik,rank=patron.rank or '',full_name=patron.full_name,duty=patron.duty or '',loan_date=date.today(),due_date=date.today()+timedelta(days=15)))
        reservation.state='fulfilled'; db.session.commit(); flash('Ödünç Verme Kaydedildi.','success'); return redirect(url_for('loans'))
    if request.method=='POST':
        name=request.form.get('full_name','').strip()[:200]; pbik=request.form.get('pbik','').strip()[:80]; rank=request.form.get('rank','').strip()[:100]; duty=request.form.get('duty','').strip()[:200]
        patron=db.session.get(Patron,pbik) if pbik else None
        try:
            start=date.fromisoformat(request.form.get('loan_date','')); due=date.fromisoformat(request.form['due_date']) if request.form.get('due_date') else None
            if due and due<start: raise ValueError()
        except ValueError:
            start=None
        if not name or not start or (patron and patron.full_name and normalize_search(patron.full_name)!=normalize_search(name)):
            flash('Ad Soyad ve Tarih Bilgilerini Kontrol Ediniz.','error')
        else:
            lock_operations()
            active=Loan.query.execution_options(all_libraries=True).filter_by(return_date=None)
            count=loan_count(pbik) if pbik else sum(normalize_search(x.full_name)==normalize_search(name) for x in active.all())
            if active_reservations().filter_by(book_id=b.id).first() or Loan.query.filter_by(book_id=b.id,return_date=None).first() or count>=3:
                db.session.rollback(); flash('Kitap Uygun Değil veya Ödünç Hakkı Dolu.','error')
            else:
                db.session.add(Loan(book_id=b.id,library_id=b.library_id,pbik=pbik,rank=rank,full_name=name,duty=duty,loan_date=start,due_date=due,note=request.form.get('note','')))
                db.session.commit(); flash('Ödünç Verme Kaydedildi.','success'); return return_to_previous('books')
    return render_template('loan_form.html',book=b,next_url=request.values.get('next',url_for('books')),today=date.today().isoformat(),due_date_value=(date.today()+timedelta(days=15)).isoformat())

@app.route("/loan/<int:loan_id>/return",methods=["POST"])
@require_admin
def return_loan(loan_id):
    loan=Loan.query.get_or_404(loan_id)
    if loan.return_date is None:
        loan.return_date=date.today(); db.session.commit()
        flash("Kitap iade alındı.","success")
    return return_to_previous("books")

@app.route("/loans")
@require_admin
def loans():
    q=request.args.get("q","").strip()
    status=request.args.get("status","active")
    if status not in ("all", "active", "overdue", "returned"): status="active"
    query=Loan.query.join(Book).options(joinedload(Loan.book).defer(Book.cover_image))
    if status=="active": query=query.filter(Loan.return_date.is_(None))
    elif status=="returned": query=query.filter(Loan.return_date.isnot(None))
    elif status=="overdue": query=query.filter(Loan.return_date.is_(None), Loan.due_date < date.today())
    today=date.today()
    base=Loan.query
    from sqlalchemy import func, case
    active_count,overdue_count,returned_count = base.with_entities(func.count(case((Loan.return_date.is_(None),1))),func.count(case(((Loan.return_date.is_(None)) & (Loan.due_date<today),1))),func.count(case((Loan.return_date.isnot(None),1)))).one()
    if q:
        # Turkish-normalized matching across all pages; only load full rows for selected page.
        matches=[r.id for r in query.enable_eagerloads(False).with_entities(Loan.id,Loan.full_name,Loan.rank,Loan.pbik,Loan.duty,Book.title,Book.author,Book.isbn,Book.inventory_no).all() if matches_search(q,*r[1:])]
        query=query.filter(Loan.id.in_(matches))
    count=({"active":active_count,"overdue":overdue_count,"returned":returned_count,"all":active_count+returned_count}[status] if not q else query.count()); pages=max(1,(count+19)//20)
    page=max(1,min(pages,request.args.get('page',1,type=int)))
    results=query.order_by(Loan.loan_date.desc(),Loan.id.desc()).offset((page-1)*20).limit(20).all()
    return render_template('loans.html',loans=results,q=q,status=status,next_url=request.full_path,today=today,active_count=active_count,overdue_count=overdue_count,returned_count=returned_count,page=page,pages=pages,count=count)

@app.route('/loan/select')
@require_admin
def select_loan():
    return redirect(url_for('books'))


def clean_book_description(value):
    if isinstance(value, dict):
        value = value.get("value", "")
    if not isinstance(value, str):
        return ""
    value = re.sub(r"(?i)<(?:br\s*/?|/p|/div)\s*>", "\n", value)
    value = html.unescape(re.sub(r"<[^>]+>", "", value)).strip()
    return value[:20000]

google_retry_after = 0

def google_books_params(isbn):
    params = {"q": "isbn:" + isbn, "maxResults": 5}
    key = os.environ.get("GOOGLE_BOOKS_API_KEY", "").strip()
    if key:
        params["key"] = key
    return params


def isbn_key(v):
    v=metadata.isbn_norm(v or "")
    if len(v)==10 and v[:9].isdigit() and (v[-1].isdigit() or v[-1]=="X"):
        if sum((10-i)*(10 if c=="X" else int(c)) for i,c in enumerate(v))%11: return v
        stem="978"+v[:9]; return stem+str((-sum(int(c)*(1 if i%2==0 else 3) for i,c in enumerate(stem)))%10)
    return v if len(v) in (10,13) else ""

def isbn_equivalent(a,b):
    return bool(isbn_key(a) and isbn_key(a)==isbn_key(b))

def archive_counts(library_id):
    from collections import Counter
    return Counter(k for (isbn,) in Book.query.with_entities(Book.isbn).filter_by(library_id=library_id).all() if (k:=isbn_key(isbn)))

def archive_candidate(isbn):
    key=isbn_key(isbn)
    if not key: return None
    ids=[r.id for r in Book.query.with_entities(Book.id,Book.isbn).execution_options(all_libraries=True).all() if isbn_key(r.isbn)==key]
    if not ids: return None
    rows=Book.query.execution_options(all_libraries=True).filter(Book.id.in_(ids)).order_by(Book.id).all()
    rows.sort(key=lambda b:b.library_id!=current_library_id())
    d=local_candidate(rows[0])
    for row in rows[1:]:
        for k,v in local_candidate(row).items():
            if k in SHARED_FIELDS and v and (not d.get(k) or (k=="origin" and d[k]=="Belirtilmemiş")): d[k]=v
    d.update(local=True,copy_count=sum(b.library_id==current_library_id() for b in rows))
    return d

@lru_cache(maxsize=256)
def cached_lookup(isbn,title,author,source,bucket):
    return lookup_metadata(isbn,title,author,source=source)

def complete_candidate(d):
    if d.get("isbn") and missing_fields(d):
        remote=cached_lookup(d["isbn"],"","","all",int(time.time()//120))
        for k,v in remote.items():
            if k in SHARED_FIELDS and v and (not d.get(k) or (k=="origin" and d[k]=="Belirtilmemiş")): d[k]=v
        d["sources"]=list(dict.fromkeys(d.get("sources",[])+remote.get("sources",[])))
    for k in ("title","author","publisher","genre"):
        if d.get(k): d[k]=standardize.clean(k,d[k])
    d["missing"]=missing_fields(d)
    return d

def missing_fields(d):
    return [k for k in ("title","author","publisher","page_count","publication_year","genre","origin","cover_url") if (not d.get(k) or (k=="origin" and d[k]=="Belirtilmemiş")) and not (k=="cover_url" and d.get("cover_image"))]

def lookup_metadata(isbn, title="", author="", direct_url="", source="fast"):
    from concurrent.futures import ThreadPoolExecutor
    isbn = metadata.isbn_norm(isbn)
    if len(isbn) not in (10,13): isbn = ""
    data={"isbn":isbn}; sources=[]; report={}
    def merge(candidate, name):
        candidate=dict(candidate)
        if candidate.get("genre"): candidate["genre"]=str(candidate["genre"]).strip()[:250]
        if name!="Wikidata": candidate.pop("origin",None)
        if name=="Kitapyurdu" and candidate.get("genre"):
            candidate["genre"]=metadata.clean_category(candidate["genre"]); data.pop("genre",None)
        added=False
        for k,v in candidate.items():
            if v and not data.get(k): data[k]=v; added=True
        if added: sources.append(name)
    if source in ("all","kitapyurdu") or direct_url:
        merge(metadata.retail(metadata.SITES[0],isbn,title,author,report,direct_url=direct_url),"Kitapyurdu")
    def google(search_title="", search_author="", fallback=False):
        global google_retry_after
        data={}; sources=[]; report={}; headers={"User-Agent":"KutuphaneMetadata/1.0"}
        # 1) Google Books: başlık, yazar, yayınevi, tarih, dil ve sayfa sayısı.
        try:
            import time
            if time.monotonic() < google_retry_after: raise ValueError("Geçici sorgu sınırı; daha sonra tekrar denenebilir.")
            r = requests.get(
                "https://www.googleapis.com/books/v1/volumes",
                params=({**google_books_params(isbn), "q": f'intitle:"{search_title}" inauthor:"{search_author}"'} if fallback else google_books_params(isbn)),
                headers=headers, timeout=(2,3)
            )
            if r.status_code == 429:
                google_retry_after = time.monotonic() + max(300, int(r.headers.get("Retry-After", "300")) if r.headers.get("Retry-After", "").isdigit() else 300)
                raise ValueError("Geçici sorgu sınırı (429); daha sonra tekrar denenebilir.")
            r.raise_for_status()
            items = r.json().get("items", [])
            for item in items:
                v = item.get("volumeInfo", {})
                identifiers = v.get("industryIdentifiers", [])
                ids = {x.get("identifier", "") for x in identifiers}
                if fallback:
                    if standardize.key(standardize.clean("title",v.get("title", ""))) != standardize.key(standardize.clean("title",search_title)) or standardize.key(standardize.clean("author",", ".join(v.get("authors", [])))) != standardize.key(standardize.clean("author",search_author)):
                        continue
                elif not any(isbn_equivalent(isbn,x) for x in ids):
                    continue
                candidate = {
                    "notes": clean_book_description(v.get("description")),
                    "title": v.get("title", ""),
                    "author": ", ".join(v.get("authors", [])),
                    "publisher": v.get("publisher", ""),
                    "publication_year": str(v.get("publishedDate", ""))[:4],
                    "language": v.get("language", ""),
                    "page_count": str(v.get("pageCount", "") or ""),
                    "genre": ", ".join(v.get("categories", []) or [])[:250],
                    "cover_url": (v.get("imageLinks", {}).get("thumbnail") or v.get("imageLinks", {}).get("smallThumbnail") or "").replace("http://", "https://", 1),
                }
                if fallback and not any(isbn_equivalent(isbn,x) for x in ids):
                    candidate={k:v for k,v in candidate.items() if k in ("title","author","notes","genre")}
                for key, value in candidate.items():
                    if value and not data.get(key):
                        data[key] = value
                if any(candidate.values()):
                    sources.append("Google Books")
                    if all(data.get(k) for k in ("notes", "genre", "publisher", "page_count", "cover_url")): break
        except Exception as exc:
            if isinstance(exc, requests.HTTPError):
                status = exc.response.status_code if exc.response is not None else None
                report["Google Books"] = f"HTTP {status}: Google Books erişim hatası." if status else "Google Books erişim hatası."
            elif isinstance(exc, requests.RequestException):
                report["Google Books"] = "Google Books bağlantı hatası."
            elif isinstance(exc, ValueError) and str(exc).startswith("Geçici sorgu sınırı"):
                report["Google Books"] = str(exc)
            else:
                report["Google Books"] = "Google Books yanıtı işlenemedi."

        report.setdefault("Google Books", "Bulundu" if "Google Books" in sources else "Sonuç yok")
        return data, report
    def openlibrary():
        data={}; sources=[]; report={}; headers={"User-Agent":"KutuphaneMetadata/1.0"}
        # 2) Open Library Books API: edition seviyesindeki yayınevi ve sayfa bilgisi.
        try:
            r = requests.get(
                "https://openlibrary.org/api/books.json",
                params={"bibkeys": "ISBN:" + isbn, "jscmd": "data", "format": "json"},
                headers=headers, timeout=(2,3)
            )
            r.raise_for_status()
            record = r.json().get("ISBN:" + isbn, {})
            candidate = {
                "notes": clean_book_description(record.get("description")),
                "title": record.get("title", ""),
                "author": ", ".join(a.get("name", "") for a in record.get("authors", []) if a.get("name")),
                "publisher": ", ".join(p.get("name", "") for p in record.get("publishers", []) if p.get("name")),
                "publication_year": str(record.get("publish_date", ""))[-4:],
                "page_count": str(record.get("number_of_pages", "") or ""),
                "genre": ", ".join(x.get("name", "") for x in record.get("subjects", []) if x.get("name"))[:250],
                "cover_url": (record.get("cover", {}).get("large") or record.get("cover", {}).get("medium") or "").replace("http://", "https://", 1),
            }
            if record and not data.get("origin"):
                try:
                    edition=requests.get("https://openlibrary.org/isbn/"+isbn+".json",headers=headers,timeout=(2,3))
                    if edition.ok:
                        ed=edition.json()
                        translated=bool(ed.get("translated_from") or ed.get("translation_of") or re.search(r"\b(?:translated by|çeviren|çevirmen)\b",str(ed.get("by_statement","")),re.I))
                        candidate["origin"]=metadata.classify_origin(translated=translated)
                except (requests.RequestException,ValueError): pass
            found = False
            for key, value in candidate.items():
                if value and not data.get(key):
                    data[key] = value
                    found = True
            if found:
                sources.append("Open Library")
        except Exception as exc:
            report["Open Library"] = str(exc)[:250]

        report.setdefault("Open Library", "Bulundu" if "Open Library" in sources else "Sonuç yok")
        return data, report
    jobs=[]
    if isbn and source in ("fast","all","google"): jobs.append(("Google Books",google))
    if isbn and source in ("fast","all","openlibrary"): jobs.append(("Open Library",openlibrary))
    if jobs:
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures=[(name,pool.submit(fn)) for name,fn in jobs]
            for name,f in futures:
                candidate,diagnostic=f.result(); merge(candidate,name); report.update(diagnostic)
    t=data.get("title") or title; a=data.get("author") or author
    if source in ("fast","all","google") and t and a and not all(data.get(k) for k in ("notes","genre","publisher","page_count","cover_url")) and not report.get("Google Books", "").startswith("Geçici"):
        candidate, diagnostic=google(t,a,True)
        # Different editions: only work-level fields, never cover/pages/publisher.
        merge(candidate,"Google Books")
        report["Google Books (ad/yazar)"]=diagnostic.get("Google Books","Sonuç yok")
    if source in ("all","wikidata") and not data.get("origin") and t and a:
        import wikidata_source
        alternate_titles, title_status=wikidata_source.catalog_titles(isbn,a,t)
        origin, status=wikidata_source.lookup(t,a,isbn,alternate_titles)
        report["Wikidata (alternatif ad)"]=title_status
        if origin: merge({"origin":origin},"Wikidata")
        report["Wikidata"]=status
    if source in ("all","kitapyurdu") and not direct_url and not any(x in report.get("Kitapyurdu", "") for x in ("Erişim kısıtlı", "robots.txt erişime izin vermiyor")) and not all(data.get(k) for k in ("notes","genre","publisher","page_count","cover_url")):
        t=data.get("title") or title; a=data.get("author") or author
        if isbn and t and a:
            retry={}; merge(metadata.retail(metadata.SITES[0],isbn,t,a,retry,search_text=t+' '+a),"Kitapyurdu")
            report["Kitapyurdu (ad/yazar)"]=retry.get("Kitapyurdu", "Sonuç yok")
    if isbn and source in ("all","google") and not all(data.get(k) for k in ("publisher","page_count","notes","genre")):
        try:
            r=requests.get("https://www.googleapis.com/books/v1/volumes",params={**google_books_params(isbn),"maxResults":20},timeout=(2,4)); r.raise_for_status()
            for item in r.json().get("items",[]):
                v=item.get("volumeInfo",{})
                if not any(isbn_equivalent(isbn,x.get("identifier","")) for x in v.get("industryIdentifiers",[])): continue
                detail=requests.get("https://www.googleapis.com/books/v1/volumes/"+str(item["id"]),params={k:v for k,v in google_books_params(isbn).items() if k=="key"},timeout=(2,4)); detail.raise_for_status()
                v=detail.json().get("volumeInfo",{})
                if any(isbn_equivalent(isbn,x.get("identifier","")) for x in v.get("industryIdentifiers",[])):
                    merge({"publisher":v.get("publisher",""),"page_count":str(v.get("pageCount") or ""),"notes":clean_book_description(v.get("description")),"genre":", ".join(v.get("categories") or [])[:250],"cover_url":(v.get("imageLinks",{}).get("thumbnail") or v.get("imageLinks",{}).get("smallThumbnail") or "").replace("http://","https://",1)},"Google Books (baskı detayı)")
                if all(data.get(k) for k in ("publisher","page_count","notes","genre")): break
            report["Google Books (baskı detayı)"]="Yayınevi: "+str(data.get("publisher") or "yok")+"; Sayfa: "+str(data.get("page_count") or "yok")
        except (requests.RequestException,ValueError,KeyError) as exc: report["Google Books (baskı detayı)"]=str(exc)[:180]
    if isbn and source in ("all","openlibrary") and not data.get("cover_url"):
        try:
            url="https://covers.openlibrary.org/b/isbn/"+isbn+"-L.jpg?default=false"
            r=requests.get(url,timeout=(2,4),stream=True)
            with r:
                if r.ok and r.headers.get("Content-Type", "").startswith("image/"):
                    merge({"cover_url":url},"Open Library (ISBN kapak)")
        except requests.RequestException: pass
    if isbn and source in ("all","kitapyurdu") and os.getenv("SERPER_API_KEY") and (not data.get("cover_url") or not data.get("publisher")):
        merge(metadata.serper_isbn(isbn,report),"Kitapyurdu (Serper)")
    for k in ("title","author","publisher","genre"):
        if data.get(k): data[k]=standardize.clean(k,data[k])
    data.update(found=bool(data.get("title") or data.get("author") or data.get("notes") or data.get("origin") or data.get("genre")),sources=list(dict.fromkeys(sources)),diagnostics=report)
    return data

def local_candidate(b):
    d={k:getattr(b,k) for k in ("title","author","isbn","publisher","publication_year","page_count","origin","genre","cover_url","notes")}
    d.update(cover_image=b.cover_image or "",sources=["Kendi arşivimiz"],found=True,local=True)
    return d

@app.template_filter('turkish_upper')
def turkish_upper(value):
    return str(value).replace('i','İ').replace('ı','I').upper()

def title_candidates(title,author,diagnostics=None):
    from concurrent.futures import ThreadPoolExecutor
    diagnostics = diagnostics if diagnostics is not None else {}
    def norm(v): return re.sub(r"[^a-z0-9]+"," ",normalize_search(v)).strip()
    t=norm(title); a=norm(standardize.clean('author',author))
    def matches(d):
        return (' '+t+' ') in (' '+norm(d.get('title'))+' ') and (not a or set(a.split()).issubset(norm(standardize.clean('author',d.get('author'))).split()))
    local_ids=[r.id for r in Book.query.with_entities(Book.id,Book.title,Book.author).execution_options(all_libraries=True).all() if matches({"title":r.title,"author":r.author})]
    result=[local_candidate(b) for b in Book.query.execution_options(all_libraries=True).filter(Book.id.in_(local_ids)).all()] if local_ids else []
    def query(source):
        found=[]; errors=[]
        variants=list(dict.fromkeys([title,normalize_search(title)]))
        for term in variants:
            try:
                if source=='Google Books':
                    r=requests.get('https://www.googleapis.com/books/v1/volumes',params={'q':term+(' '+author if author else ''),'maxResults':30,**({'key':os.environ['GOOGLE_BOOKS_API_KEY']} if os.getenv('GOOGLE_BOOKS_API_KEY') else {})},timeout=(3,7)); r.raise_for_status()
                    for item in r.json().get('items',[]):
                        v=item.get('volumeInfo',{}); ids=v.get('industryIdentifiers',[])
                        found.append(dict(language=v.get('language',''),title=v.get('title',''),author=', '.join(v.get('authors',[])),isbn=next((x.get('identifier','') for x in ids if x.get('type')=='ISBN_13'),next((x.get('identifier','') for x in ids if x.get('type')=='ISBN_10'),'')),publisher=v.get('publisher',''),publication_year=str(v.get('publishedDate',''))[:4],page_count=str(v.get('pageCount') or ''),genre=', '.join(v.get('categories',[])),notes=clean_book_description(v.get('description')),cover_url=(v.get('imageLinks',{}).get('thumbnail') or v.get('imageLinks',{}).get('smallThumbnail') or '').replace('http://','https://',1),sources=[source],found=True))
                else:
                    r=requests.get('https://openlibrary.org/search.json',params={'title':term,'author':author,'limit':30,'fields':'title,author_name,cover_i,cover_edition_key,editions,editions.key,editions.title,editions.isbn,editions.publisher,editions.publish_date,editions.number_of_pages,editions.cover_i'},timeout=(3,7)); r.raise_for_status()
                    for v in r.json().get('docs',[]):
                        for ed in v.get('editions',{}).get('docs',[]) or [{}]:
                            cover=ed.get('cover_i') or (v.get('cover_i') if not ed or str(ed.get('key','')).split('/')[-1]==v.get('cover_edition_key') else None)
                            ids=ed.get('isbn') or []; pubs=ed.get('publisher') or []
                            year=re.search(r'\b[12]\d{3}\b',str(ed.get('publish_date','')))
                            found.append(dict(title=ed.get('title') or v.get('title',''),author=', '.join(v.get('author_name',[])),isbn=next((x for x in ids if len(metadata.isbn_norm(x))==13),'') or (ids[0] if ids else ''),publisher=pubs if isinstance(pubs,str) else ', '.join(pubs),publication_year=year.group() if year else '',page_count=ed.get('number_of_pages') or '',cover_url=f'https://covers.openlibrary.org/b/id/{cover}-M.jpg' if cover else '',sources=[source],found=True))
                if any(matches(d) for d in found): break
            except (requests.RequestException,ValueError) as exc: errors.append(str(exc)[:120])
        return [d for d in found if matches(d)], ('erişim hatası: '+errors[-1] if errors else 'Sorgulandı')
    with ThreadPoolExecutor(max_workers=3) as pool:
        retail_report={}
        retail_future=pool.submit(metadata.title_retail_candidates,title,author,retail_report)
        sources=['Google Books','Open Library (eser)']
        for source,(items,status) in zip(sources,pool.map(query,sources)):
            result.extend(items); diagnostics[source]=status
        retail_rows=retail_future.result()
        diagnostics.update(retail_report)
    for d in retail_rows:
        if matches(d): result.append(dict(d,sources=['Kitapyurdu'],found=True))
    for d in result:
        for k in ('title','author','publisher','genre'):
            if d.get(k): d[k]=standardize.clean(k,d[k])
        if d.get('author') and re.search(r'yay[ıi]nlar[ıi]|yay[ıi]nevi|publishing|publisher',norm(d['author'])):
            if not d.get('publisher'): d['publisher']=d['author']
            d['author']=''
    result.sort(key=lambda d:('Kendi arşivimiz' not in d['sources'],norm(d['title'])!=t, d.get('language','') not in ('tr','tur',''), bool(re.search(r'e[- ]?kitap|ebook',str(d.get('publisher','')),re.I)),-sum(bool(d.get(k)) for k in ('isbn','publisher','cover_url','page_count','publication_year')),norm(d['title'])))
    unique={}
    for d in result:
        key=next((k for k,v in unique.items() if isbn_equivalent(d.get('isbn'),v.get('isbn'))),None) if d.get('isbn') else None
        if key is None: key=(norm(d['title']),norm(d.get('author')),d.get('isbn') or '',d.get('publisher') or '',str(d.get('publication_year','')),str(d.get('page_count','')))
        if key not in unique: unique[key]=d
        elif d.get('isbn'):
            unique[key]['sources']=list(dict.fromkeys(unique[key]['sources']+d['sources']))
            for field in ('author','publisher','publication_year','page_count','cover_url','cover_image','notes','genre','origin'):
                if not unique[key].get(field) and d.get(field): unique[key][field]=d[field]
    # ISBN cover fallback is verified by the browser; never borrow a different edition's cover.
    counts=archive_counts(current_library_id())
    for d in unique.values():
        d['copy_count']=counts.get(isbn_key(d.get('isbn')),0)
        d['missing']=missing_fields(d)
        if d.get('isbn') and not d.get('cover_url'):
            d['cover_fallback']='https://covers.openlibrary.org/b/isbn/'+metadata.isbn_norm(d['isbn'])+'-M.jpg?default=false'
    return [{**d,**{k:standardize.clean(k,d[k]) for k in ('title','author','publisher','genre') if d.get(k)}} for d in list(unique.values())[:30]]

@app.route("/isbn/<isbn>")
@require_admin
def isbn_lookup(isbn):
    isbn=metadata.isbn_norm(isbn)
    d=archive_candidate(isbn)
    if d:
        return jsonify({**d,"missing":missing_fields(d)}) if request.args.get("local_only")=="1" else jsonify(complete_candidate(d))
    if request.args.get("local_only")=="1": return jsonify(found=False)
    d=cached_lookup(isbn,"","","all",int(time.time()//120))
    if d.get("title"): return jsonify({**d,"missing":missing_fields(d)})
    title=request.args.get("title", "").strip()[:300]; author=request.args.get("author", "").strip()[:250]
    return jsonify(found=False,candidates=[],fallback=True,diagnostics=d.get("diagnostics",{}))

@app.route("/metadata/search")
@require_admin
def metadata_search():
    title=request.args.get("title", "").strip()[:300]; author=request.args.get("author", "").strip()[:250]
    if not title: return jsonify(message="Kitap adı gerekli."),400
    diagnostics={}
    candidates=title_candidates(title,author,diagnostics)
    return jsonify(candidates=candidates,diagnostics=diagnostics)

@app.route("/metadata/complete")
@require_admin
def metadata_complete():
    isbn=metadata.isbn_norm(request.args.get("isbn", ""))
    if len(isbn) not in (10,13): return jsonify({})
    d=archive_candidate(isbn)
    return jsonify(complete_candidate(d) if d else cached_lookup(isbn,"","","all",int(time.time()//120)))

@app.route("/metadata/copy-count")
@require_admin
def metadata_copy_count():
    return jsonify(count=archive_counts(current_library_id()).get(isbn_key(request.args.get("isbn")),0))

@app.route("/metadata/origin")
@require_admin
def metadata_origin():
    import wikidata_source
    t=request.args.get("title","")[:300]; a=request.args.get("author","")[:250]
    if not t or not a: return jsonify(origin="")
    origin,status=wikidata_source.lookup(t,a,request.args.get("isbn","")[:30]); return jsonify(origin=origin,status=status)

@app.route("/metadata/bulk", methods=["POST"])
@require_admin
def metadata_bulk():
    lid=current_library_id()
    if not lid: abort(403)
    payload=request.get_json() or {}
    if payload.get("library_id") != lid: abort(409)
    mode=payload.get("mode","missing"); source=payload.get("source","all")
    if mode not in ("missing","selected","all") or source not in ("all","kitapyurdu","google","openlibrary","wikidata"): abort(400)
    keys=("notes","genre","cover_url","publisher","publication_year","page_count","origin")
    def empty(b,k): return (not str(getattr(b,k) or "").strip() or (k=="origin" and b.origin=="Belirtilmemiş")) and not (k=="cover_url" and b.cover_image)
    if payload.get("list"):
        rows=Book.query.filter_by(library_id=lid).all()
        selected=set(str(x) for x in payload.get("selected",[]))
        return jsonify(ids=[b.id for b in rows if (b.isbn or (b.title and b.author)) and (mode!="selected" or str(b.id) in selected) and (mode!="missing" or any(empty(b,k) for k in keys))])
    b=Book.query.filter_by(id=payload.get("id"),library_id=lid).first_or_404()
    data=cached_lookup(b.isbn or "", standardize.clean("title",b.title), standardize.clean("author",b.author), source,int(time.time()//120))
    fields=[]
    for peer in isbn_peers(b):
        for k in keys:
            if empty(b,k) and not empty(peer,k) and getattr(peer,k):
                setattr(b,k,getattr(peer,k)); fields.append(k)
        if not b.display_cover and peer.display_cover:
            b.cover_image=peer.cover_image or ""; b.cover_url=peer.cover_url or ""; fields.extend(["cover_image","cover_url"])
    for k in keys:
        if (empty(b,k) or payload.get("overwrite") is True or k=="origin" or (k=="genre" and metadata.clean_category(b.genre or "")==data.get(k))) and data.get(k):
            value=standardize.clean(k,data[k]) if k=="genre" else data[k]
            if k=="origin" and value not in ("Yerli","Yabancı"): continue
            if k=="origin" and "Wikidata" in data.get("sources",[]) and not empty(b,k) and payload.get("overwrite") is not True: continue
            if k=="page_count":
                try: value=int(value)
                except (ValueError,TypeError): continue
                if value<=0: continue
            if str(getattr(b,k) or "")!=str(value): setattr(b,k,str(value)); fields.append(k)
    if fields: share_fields(b, tuple(set(fields)))
    db.session.commit()
    return jsonify(fields=fields,sources=data.get("sources",[]),title=b.title,missing=[k for k in keys if empty(b,k)],diagnostics=data.get("diagnostics",{}))

@app.route("/export")
@require_admin
def export_excel():
    wb=Workbook(); ws=wb.active; ws.title="Kitaplar"
    ws.append(["Envanter No","Kitap Adı","Yazar","ISBN","Yayınevi","Basım Yılı","Yerli/Yabancı","Raf","Kayıt Tarihi","Durum","Üzerindeki Personel","Kategori","Temin Şekli","Bağışlayan"])
    for b in Book.query.order_by(Book.id).all():
        l=b.active_loan
        ws.append([b.inventory_no,b.title,b.author,b.isbn,b.publisher,b.publication_year,b.origin,b.shelf,
          b.added_at.isoformat(), "Ödünçte" if l else "Rafta", f"{l.rank} {l.full_name}" if l else "",b.genre,b.acquisition,b.donor])
    out=io.BytesIO(); wb.save(out); out.seek(0)
    return send_file(out,as_attachment=True,download_name="kutuphane_kitap_listesi.xlsx",mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

# Eski şablon bağlantılarıyla uyumluluk: url_for('export') da çalışır.
app.add_url_rule("/export", endpoint="export", view_func=export_excel)

@app.route("/export/loans")
@require_admin
def export_loans():
    wb=Workbook(); ws=wb.active; ws.title="Odunc-Iade"
    ws.append(["İşlem No","Envanter No","Kitap Adı","PİBİK","Rütbe","Ad Soyad","Görev yeri","Veriliş Tarihi","Planlanan İade","Gerçek İade","Durum"])
    for l in Loan.query.join(Book).order_by(Loan.loan_date.desc()).all():
        ws.append([l.id,l.book.inventory_no,l.book.title,l.pbik,l.rank,l.full_name,l.duty,l.loan_date.isoformat(),
          l.due_date.isoformat() if l.due_date else "",l.return_date.isoformat() if l.return_date else "",
          "Ödünçte" if not l.return_date else "İade edildi"])
    out=io.BytesIO(); wb.save(out); out.seek(0)
    return send_file(out,as_attachment=True,download_name="odunc_iade_gecmisi.xlsx",mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

@app.route("/export/personnel")
@require_admin
def export_personnel():
    rows={}
    for l in Loan.query.filter_by(library_id=current_library_id()).order_by(Loan.loan_date.desc()).all():
        key=(l.rank or "",l.full_name)
        row=rows.setdefault(key,[key[0],key[1],0,0,l.loan_date.isoformat()])
        row[2]+=int(l.return_date is None); row[3]+=1
    wb=Workbook(); ws=wb.active; ws.title="Personel"
    ws.append(["Rütbe","Ad Soyad","Üzerindeki Kitap","Toplam İşlem","Son İşlem"])
    for row in sorted(rows.values(),key=lambda x:normalize_search(x[1])): ws.append(row)
    out=io.BytesIO(); wb.save(out); out.seek(0)
    return send_file(out,as_attachment=True,download_name="personel_durumu.xlsx",mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

@app.route("/import",methods=["GET","POST"])
@require_admin
def import_excel():
    if request.method == "POST" and request.form.get("action") == "confirm":
        token = request.form.get("token", "")
        batch = ImportBatch.query.filter_by(token=token, library_id=current_library_id()).first()
        if not batch:
            flash("Aktarım önizlemesi bulunamadı veya süresi doldu. Excel dosyasını yeniden yükleyin.", "error")
            return redirect(url_for("import_excel"))
        rows = json.loads(batch.payload)
        added = skipped = 0
        for i, row in enumerate(rows):
            if not request.form.get(f"include_{i}"):
                skipped += 1
                continue
            requested_no=row.get("inventory_no")
            inventory_no=int(requested_no) if requested_no not in (None, "") else next_inventory_no(batch.library_id)
            conflict=Book.query.filter_by(library_id=batch.library_id, inventory_no=inventory_no).first()
            pending={x.inventory_no for x in db.session.new if isinstance(x, Book)}
            if inventory_no < 1 or conflict or inventory_no in pending:
                db.session.rollback(); flash(f"Excel satırı {row.get('row_num', i+2)} için envanter numarası bu kütüphanede zaten kullanılıyor. Dosyayı düzeltip yeniden yükleyin.", "error"); return redirect(url_for("import_excel"))
            b = Book(library_id=batch.library_id, inventory_no=inventory_no, title=row["title"], author=row["author"], isbn=row["isbn"],
                     publisher=row.get("publisher", ""), publication_year=row.get("publication_year", ""),
                     edition="", language=row.get("language", ""), page_count=row.get("page_count", ""),
                     origin=row.get("origin", "Belirtilmemiş"), shelf=row.get("shelf", ""), genre=row.get("genre", ""), acquisition=row.get("acquisition", "Belirtilmemiş"), donor=row.get("donor", ""))
            db.session.add(b); added += 1
        db.session.delete(batch); db.session.commit()
        flash(f"{added} kitap eklendi. {skipped} satır atlandı.", "success")
        return return_to_previous("import_excel")

    if request.method == "POST":
        f = request.files.get("file")
        if not f or not f.filename.lower().endswith(".xlsx"):
            flash("Lütfen .xlsx uzantılı Excel dosyası seçin.", "error"); return redirect(url_for("import_excel"))
        try:
            ws = load_workbook(f, data_only=True).active
            headers = [str(c or "").strip().casefold() for c in next(ws.iter_rows(min_row=1,max_row=1,values_only=True))]
            required = {"isbn", "kitap adı", "yazar"}
            if not required.issubset(set(headers)):
                flash("Excel başlıkları ISBN, Kitap Adı ve Yazar olmalıdır. Güncel şablonu indirin.", "error")
                return redirect(url_for("import_excel"))
            positions = {name: headers.index(name) for name in required}
            shelf_pos = headers.index("raf") if "raf" in headers else None
            inv_pos = headers.index("envanter no") if "envanter no" in headers else (headers.index("envanter numarası") if "envanter numarası" in headers else None)
            review = []
            seen_inventory = set()
            for row_num, row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
                vals = list(row)
                def cell(key):
                    i = positions[key]
                    return str(vals[i] or "").strip() if i < len(vals) else ""
                isbn, title, author = cell("isbn"), cell("kitap adı"), cell("yazar")
                shelf = str(vals[shelf_pos] or "").strip() if shelf_pos is not None and shelf_pos < len(vals) else ""
                inv_raw = str(vals[inv_pos] or "").strip() if inv_pos is not None and inv_pos < len(vals) else ""
                try: inventory_no = int(float(inv_raw)) if inv_raw else None
                except ValueError: inventory_no = -1
                if not any((isbn, title, author, inv_raw)): continue
                def optional_cell(name):
                    i = headers.index(name) if name in headers else len(vals)
                    return str(vals[i] or "").strip() if i < len(vals) else ""
                acquisition = optional_cell("temin şekli")
                if acquisition not in ACQUISITIONS: acquisition = "Belirtilmemiş"
                meta = {}
                if isbn:
                    try:
                        r = requests.get("https://www.googleapis.com/books/v1/volumes", params=google_books_params(isbn), timeout=6)
                        if r.ok:
                            for item in r.json().get("items", []):
                                v = item.get("volumeInfo", {})
                                ids = {x.get("identifier", "") for x in v.get("industryIdentifiers", [])}
                                if ids and isbn not in ids: continue
                                meta = {"title":v.get("title", ""), "author":", ".join(v.get("authors", [])),
                                        "publisher":v.get("publisher", ""), "publication_year":str(v.get("publishedDate", ""))[:4],
                                        "language":v.get("language", ""), "page_count":str(v.get("pageCount", "") or ""), "genre":", ".join(v.get("categories", []) or [])[:250]}
                                break
                    except Exception: pass
                    if not meta.get("title") or not meta.get("author"):
                        try:
                            r = requests.get("https://openlibrary.org/api/books.json", params={"bibkeys":"ISBN:"+isbn,"jscmd":"data","format":"json"}, timeout=6)
                            if r.ok:
                                v = r.json().get("ISBN:"+isbn, {})
                                fallback = {"title":v.get("title", ""), "author":", ".join(a.get("name","") for a in v.get("authors",[]) if a.get("name")),
                                            "publisher":", ".join(a.get("name","") for a in v.get("publishers",[]) if a.get("name")),
                                            "publication_year":str(v.get("publish_date", ""))[-4:], "page_count":str(v.get("number_of_pages","") or "")}
                                for k, value in fallback.items():
                                    if value and not meta.get(k): meta[k] = value
                        except Exception: pass
                final_title = title or meta.get("title", "")
                final_author = author or meta.get("author", "")
                if not final_title: continue
                def norm(v): return normalize_search(v).strip()
                mismatch = []
                if isbn and meta.get("title") and title and norm(title) != norm(meta["title"]): mismatch.append("Kitap adı ISBN kataloğuyla uyuşmuyor")
                if isbn and meta.get("author") and author and norm(author) not in norm(meta["author"]) and norm(meta["author"]) not in norm(author): mismatch.append("Yazar ISBN kataloğuyla uyuşmuyor")
                duplicate = bool(isbn and Book.query.filter_by(library_id=current_library_id(), isbn=isbn).first())
                inventory_conflict = bool(inventory_no is not None and (inventory_no < 1 or inventory_no in seen_inventory or Book.query.filter_by(library_id=current_library_id(), inventory_no=inventory_no).first()))
                if inventory_no is not None and inventory_no > 0: seen_inventory.add(inventory_no)
                review.append({"row_num":row_num,"isbn":isbn,"title":final_title,"author":final_author,"shelf":shelf,"inventory_no":inventory_no,"inventory_conflict":inventory_conflict,
                               "publisher":meta.get("publisher",""),"publication_year":meta.get("publication_year",""),
                               "language":meta.get("language",""),"page_count":meta.get("page_count",""),
                               "origin":optional_cell("yerli/yabancı") if optional_cell("yerli/yabancı") in ("Yerli","Yabancı","Belirtilmemiş") else (meta.get("origin") or "Belirtilmemiş"),
                               "genre":(optional_cell("kategori") or optional_cell("tür") or metadata.category(meta.get("genre", "")))[:250], "acquisition":acquisition, "donor":optional_cell("bağışlayan")[:250] if acquisition=="Bağış" else "", "mismatch":mismatch,"duplicate":duplicate,"meta_title":meta.get("title",""),"meta_author":meta.get("author","")})
            token = str(uuid.uuid4())
            batch = ImportBatch(token=token, library_id=current_library_id(), payload=json.dumps(review, ensure_ascii=False))
            db.session.add(batch); db.session.commit()
            return render_template("import_review.html", rows=review, token=token)
        except Exception:
            db.session.rollback(); flash("Dosya okunamadı. ISBN, Kitap Adı ve Yazar sütunlarını kontrol edin.", "error")
            return redirect(url_for("import_excel"))
    return render_template("import.html")

@app.route("/template")
def template_excel():
    wb=Workbook(); ws=wb.active; ws.title="Kitaplar"
    ws.append(["Envanter No","ISBN","Kitap Adı","Yazar","Raf","Kategori","Temin Şekli","Bağışlayan"])
    ws.append(["","9789751705274","Nutuk","Mustafa Kemal Atatürk",""])
    ws.column_dimensions["A"].width=16; ws.column_dimensions["B"].width=20; ws.column_dimensions["C"].width=38; ws.column_dimensions["D"].width=30; ws.column_dimensions["E"].width=18
    out=io.BytesIO(); wb.save(out); out.seek(0)
    return send_file(out,as_attachment=True,download_name="kitap_ekleme_sablonu.xlsx",mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        mode=request.form.get("mode")
        username=request.form.get("username", "").strip(); password=request.form.get("password", "")
        if mode == "viewer":
            patron=db.session.get(Patron,username) if username else None
            if not patron and re.fullmatch(r'[0-9]{3,30}',username) and password == username:
                try:
                    patron=Patron(pbik=username,password_hash=generate_password_hash(password))
                    db.session.add(patron); db.session.commit()
                except Exception:
                    db.session.rollback(); patron=db.session.get(Patron,username)
            if not patron or not check_password_hash(patron.password_hash,password):
                flash("Kullanıcı kodu veya şifre hatalı.","error"); return render_template("login.html",mode="viewer")
            session.clear(); session["role"]="viewer"; session["pbik"]=username; session.permanent=bool(request.form.get("remember"))
            return redirect(url_for("viewer_catalog" if patron.full_name else "profile"))
        user=User.query.filter_by(username=username,active=True).first()
        if not user or not check_password_hash(user.password_hash,password):
            flash("Kullanıcı adı veya parola hatalı.","error"); return render_template("login.html",mode="admin")
        session.clear(); session.permanent=bool(request.form.get("remember")); session["user_id"]=user.id; session["username"]=user.username; session["role"]=user.role
        if user.role == "main_admin":
            libs=Library.query.order_by(Library.id).all(); session["library_ids"]=[x.id for x in libs]
            session["library_id"]=libs[0].id if libs else None
        else:
            ids=[x.library_id for x in UserLibrary.query.filter_by(user_id=user.id).all()]
            session["library_ids"]=ids; session["library_id"]=ids[0] if ids else None
            if not ids: session.clear(); flash("Bu kullanıcıya kütüphane yetkisi verilmemiş.","error"); return render_template("login.html",mode="admin")
        return redirect(url_for("index"))
    return render_template("login.html")

@app.route("/logout")
def logout():
    session.clear(); return redirect(url_for("login"))

@app.route("/viewer")
def viewer_catalog():
    if session.get("role") != "viewer": return redirect(url_for("login"))
    q=request.args.get("q","").strip()
    query=Book.query.join(Library, Book.library_id==Library.id).options(selectinload(Book.loans),joinedload(Book.library))
    tab=request.args.get("library",type=int)
    if tab: query=query.filter(Book.library_id==tab)
    rows=query.order_by(Library.id,Book.title).all()
    rows, filters = catalog_filters(rows, tab)
    if q: rows=[b for b in rows if matches_search(q, b.title, b.author, b.isbn, b.inventory_no, b.library.name, b.shelf)]
    reservations={r.book_id:r for r in active_reservations().all()}
    status=request.args.get("status", ""); origin=request.args.get("origin", "")
    def state(b): return "Ödünçte" if b.active_loan else "Rezerve" if b.id in reservations else "Rafta"
    rows=[b for b in rows if (not status or state(b)==status) and (not origin or b.origin==origin)]
    sort=request.args.get("sort") or "added_at"
    if sort not in ("added_at","title","author","shelf","inventory_no"): sort="added_at"
    direction=request.args.get("direction") or ("desc" if sort=="added_at" else "asc")
    if sort=="shelf": rows.sort(key=lambda b: b.inventory_no or 0)
    rows.sort(key=lambda b: (b.added_at or date.min,b.id) if sort=="added_at" else normalize_search(getattr(b,sort,"")) if sort in ("title","author","shelf") else b.inventory_no or 0,reverse=direction=="desc")
    count=len(rows); pages=max(1,(count+19)//20); page=max(1,min(pages,request.args.get("page",1,type=int)))
    distribution={}
    if not tab and q:
        keys={isbn_key(b.isbn) for b in rows[(page-1)*20:page*20]}-{''}
        for isbn,name in db.session.query(Book.isbn,Library.name).join(Library,Book.library_id==Library.id).all():
            key=isbn_key(isbn)
            if key in keys:
                counts=distribution.setdefault(key,{})
                counts[name]=counts.get(name,0)+1
    return render_template("viewer.html",distribution=distribution,isbn_key=isbn_key,books=rows[(page-1)*20:page*20],q=q,tab=tab,**filters,libraries=Library.query.order_by(Library.id).all(),reservations=reservations,page=page,pages=pages,count=count,status=status,origin=origin,sort=sort,direction=direction)

@app.route("/switch-library", methods=["POST"])
def switch_library():
    lid=request.form.get("library_id",type=int)
    if lid not in session.get("library_ids",[]): abort(403)
    session["library_id"]=lid
    return redirect(request.referrer or url_for("index"))

@app.route("/admin/users", methods=["GET","POST"])
@require_admin
def manage_users():
    if request.method=="POST":
        username=request.form.get("username","").strip()
        password=request.form.get("password","")
        role=request.form.get("role","manager")
        ids=request.form.getlist("library_ids",type=int)
        valid_ids={x.id for x in Library.query.filter(Library.id.in_(ids)).all()}
        if current_role()=="manager" and (role!="manager" or not valid_ids.issubset(set(session["library_ids"]))): abort(403)
        if not username or len(password)<10 or role not in ("manager","main_admin"):
            flash("Kullanıcı adı, geçerli rol ve en az 10 karakterli parola girin.","error")
        elif role=="manager" and not valid_ids:
            flash("Kütüphane yetkilisi için en az bir kütüphane seçin.","error")
        elif User.query.filter_by(username=username).first():
            flash("Bu kullanıcı adı zaten kayıtlı.","error")
        else:
            u=User(username=username,password_hash=generate_password_hash(password),role=role)
            db.session.add(u); db.session.flush()
            if role=="manager":
                for lid in valid_ids: db.session.add(UserLibrary(user_id=u.id,library_id=lid))
            db.session.commit(); flash("Kullanıcı oluşturuldu.","success")
        return redirect(url_for("manage_users"))
    users=User.query.order_by(User.username).all()
    for u in users:
        u.library_ids=[x.library_id for x in UserLibrary.query.filter_by(user_id=u.id).all()]
    if current_role()=="manager":
        users=[u for u in users if u.role=="manager" and u.library_ids and set(u.library_ids).issubset(set(session["library_ids"]))]
    return render_template("users.html",users=users,libraries=Library.query.filter(Library.id.in_(session["library_ids"])).order_by(Library.id).all())

@app.route("/admin/users/<int:user_id>/permissions",methods=["POST"])
@require_main
def update_user_permissions(user_id):
    u=User.query.get_or_404(user_id)
    if u.role == "main_admin": abort(400)
    ids=request.form.getlist("library_ids",type=int)
    valid={x.id for x in Library.query.filter(Library.id.in_(ids)).all()}
    if not valid:
        flash("En az bir kütüphane yetkisi seçilmelidir.","error")
    else:
        UserLibrary.query.filter_by(user_id=u.id).delete()
        for lid in valid: db.session.add(UserLibrary(user_id=u.id,library_id=lid))
        db.session.commit(); flash("Kütüphane yetkileri güncellendi.","success")
    return redirect(url_for("manage_users"))

@app.route("/admin/users/<int:user_id>/role",methods=["POST"])
@require_main
def update_user_role(user_id):
    u=User.query.get_or_404(user_id)
    if u.id==session.get("user_id"):
        flash("Kendi yönetici rolünüzü bu ekrandan değiştiremezsiniz.","error")
        return redirect(url_for("manage_users"))
    role=request.form.get("role","")
    ids=request.form.getlist("library_ids",type=int)
    valid={x.id for x in Library.query.filter(Library.id.in_(ids)).all()}
    if role not in ("manager","main_admin") or (role=="manager" and not valid):
        flash("Rol veya kütüphane seçimi geçersiz.","error")
    else:
        u.role=role
        UserLibrary.query.filter_by(user_id=u.id).delete()
        if role=="manager":
            for lid in valid: db.session.add(UserLibrary(user_id=u.id,library_id=lid))
        db.session.commit(); flash("Kullanıcı rolü güncellendi.","success")
    return redirect(url_for("manage_users"))

@app.route("/admin/users/<int:user_id>/reset-password",methods=["POST"])
@require_main
def reset_user_password(user_id):
    u=User.query.get_or_404(user_id)
    password=request.form.get("new_password","")
    if len(password)<10:
        flash("Yeni parola en az 10 karakter olmalıdır.","error")
    else:
        u.password_hash=generate_password_hash(password)
        db.session.commit(); flash("Kullanıcı parolası sıfırlandı.","success")
    return redirect(url_for("manage_users"))

@app.route("/admin/users/<int:user_id>/deactivate",methods=["POST"])
@require_main
def deactivate_user(user_id):
    u=User.query.get_or_404(user_id)
    if u.id!=session.get("user_id"):
        u.active=False; db.session.commit(); flash("Kullanıcı pasifleştirildi.","success")
    return redirect(url_for("manage_users"))


@app.route("/admin/users/<int:user_id>/delete",methods=["POST"])
@require_admin
def delete_user(user_id):
    u=User.query.get_or_404(user_id)
    ids={x.library_id for x in UserLibrary.query.filter_by(user_id=u.id).all()}
    if u.id==session.get("user_id") or (current_role()=="manager" and (u.role!="manager" or not ids or not ids.issubset(set(session["library_ids"])))): abort(403)
    UserLibrary.query.filter_by(user_id=u.id).delete()
    db.session.delete(u); db.session.commit()
    return redirect(url_for("manage_users"))

@app.route("/delete-selected/<kind>",methods=["POST"])
@require_admin
def delete_selected(kind):
    ids=request.form.getlist("ids",type=int)
    if kind=="books":
        rows=Book.query.filter(Book.id.in_(ids)).all()
        for b in rows:
            if b.active_loan or active_reservations().filter_by(book_id=b.id).first(): continue
            for l in b.loans: db.session.delete(l)
            db.session.delete(b)
    elif kind in ("loans","personnel"):
        rows=Loan.query.filter(Loan.id.in_(ids)).all()
        if kind=="personnel":
            keys={(l.rank,l.full_name) for l in rows}
            rows=[l for l in Loan.query.all() if (l.rank,l.full_name) in keys]
            active={(l.rank,l.full_name) for l in rows if not l.return_date}
            rows=[l for l in rows if (l.rank,l.full_name) not in active]
        for l in rows:
            if l.return_date: db.session.delete(l)
    else: abort(404)
    db.session.commit(); flash("Silinebilir seçili kayıtlar silindi. Aktif ödünç kayıtları korundu.","success")
    return return_to_previous(kind)

from test56_routes import register
register(app, globals())

with app.app_context():
    db.create_all()
    for table,fields in {"loan":{"duty":"VARCHAR(200) DEFAULT ''"},"user":{"email":"VARCHAR(254) DEFAULT ''","verified":"BOOLEAN DEFAULT FALSE"}}.items():
        existing={c["name"] for c in inspect(db.engine).get_columns(table)}
        with db.engine.begin() as conn:
            for name,definition in fields.items():
                if name not in existing: conn.execute(text(f'ALTER TABLE "{table}" ADD COLUMN {name} {definition}'))
    # Yeni alanlar mevcut kayıtları değiştirmeden eklenir.
    columns = {c["name"] for c in inspect(db.engine).get_columns("book")}
    with db.engine.begin() as conn:
        for name, definition in (("cover_url", "VARCHAR(1000) DEFAULT ''"), ("cover_image", "TEXT DEFAULT ''"), ("genre", "VARCHAR(250) DEFAULT ''"), ("acquisition", "VARCHAR(30) DEFAULT 'Belirtilmemiş'"), ("donor", "VARCHAR(250) DEFAULT ''")):
            if name not in columns: conn.execute(text(f"ALTER TABLE book ADD COLUMN {name} {definition}"))
    # Geriye uyumlu, veri silmeyen şema genişletmesi.
    inspector=inspect(db.engine)
    for table in ("book","loan"):
        cols={c["name"] for c in inspector.get_columns(table)}
        if "library_id" not in cols:
            with db.engine.begin() as conn: conn.execute(text(f"ALTER TABLE {table} ADD COLUMN library_id INTEGER"))
    if "inventory_no" not in {col["name"] for col in inspect(db.engine).get_columns("book")}:
        with db.engine.begin() as conn: conn.execute(text("ALTER TABLE book ADD COLUMN inventory_no INTEGER"))
    if "page_count" not in {col["name"] for col in inspect(db.engine).get_columns("book")}:
        with db.engine.begin() as conn: conn.execute(text("ALTER TABLE book ADD COLUMN page_count VARCHAR(20) DEFAULT ''"))
    if "pbik" in {c["name"] for c in inspect(db.engine).get_columns("loan")}:
        with db.engine.begin() as conn: conn.execute(text("UPDATE loan SET pbik='' WHERE pbik IS NULL"))
    # Eski adları yeni kurumsal adlarla güncelle; mevcut kitap ve ödünç kayıtlarının library_id değerleri korunur.
    for old_name, new_name in zip(OLD_LIBRARY_NAMES, LIBRARY_NAMES):
        old_lib = Library.query.filter_by(name=old_name).first()
        new_lib = Library.query.filter_by(name=new_name).first()
        if old_lib and not new_lib:
            old_lib.name = new_name
    for name in LIBRARY_NAMES:
        if not Library.query.filter_by(name=name).first(): db.session.add(Library(name=name))
    db.session.commit()
    first=Library.query.filter_by(name=LIBRARY_NAMES[0]).first()
    with db.engine.begin() as conn:
        conn.execute(text("UPDATE book SET library_id=:lid WHERE library_id IS NULL"),{"lid":first.id})
        conn.execute(text("UPDATE loan SET library_id=:lid WHERE library_id IS NULL"),{"lid":first.id})
    # Eski kitaplara, her kütüphane içinde mevcut kayıt sırasını koruyarak envanter numarası ata.
    for lib in Library.query.order_by(Library.id).all():
        legacy = Book.query.filter_by(library_id=lib.id).filter(Book.inventory_no.is_(None)).order_by(Book.id).all()
        used = {x for (x,) in db.session.query(Book.inventory_no).filter_by(library_id=lib.id).filter(Book.inventory_no.isnot(None)).all()}
        candidate = 1
        for book in legacy:
            while candidate in used: candidate += 1
            book.inventory_no = candidate; used.add(candidate); candidate += 1
    db.session.commit()
    with db.engine.begin() as conn:
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_book_library_inventory ON book (library_id, inventory_no)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_loan_library_active ON loan (library_id, return_date, book_id)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_book_library_isbn ON book (library_id, isbn)"))
    # Ana yönetici ilk açılışta Render ortam değişkenlerinden oluşturulur; parola veritabanında hash saklanır.
    admin_name=os.environ.get("MAIN_ADMIN_USERNAME","").strip(); admin_pass=os.environ.get("MAIN_ADMIN_PASSWORD","")
    if admin_name and admin_pass and not User.query.filter_by(username=admin_name).first():
        db.session.add(User(username=admin_name,password_hash=generate_password_hash(admin_pass),role="main_admin")); db.session.commit()

if __name__=="__main__":
    app.run(host="0.0.0.0",port=int(os.environ.get("PORT",5000)),debug=True)
