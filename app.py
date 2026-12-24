import os, io, json, unicodedata, uuid
from urllib.parse import urlparse
from datetime import date, datetime, timedelta
from flask import Flask, render_template, request, redirect, url_for, flash, send_file, jsonify, session, abort, has_request_context
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import or_, event, text, inspect, UniqueConstraint
from sqlalchemy.orm import with_loader_criteria, Session as SASession, Session as SASession
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash
from openpyxl import Workbook, load_workbook
import requests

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
    origin = db.Column(db.String(20), default="Yerli")
    shelf = db.Column(db.String(40), default="A1", index=True)
    added_at = db.Column(db.Date, default=date.today, nullable=False)
    notes = db.Column(db.Text, default="")
    loans = db.relationship("Loan", backref="book", lazy=True, order_by="Loan.loan_date.desc()")
    __table_args__ = (UniqueConstraint("library_id", "inventory_no", name="uq_book_library_inventory"),)

    @property
    def active_loan(self):
        return next((x for x in self.loans if x.return_date is None), None)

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
    if not execute_state.is_select or session.get("role") == "viewer": return
    lid = session.get("library_id")
    if not lid: return
    execute_state.statement = execute_state.statement.options(
        with_loader_criteria(Book, lambda cls: cls.library_id == lid, include_aliases=True),
        with_loader_criteria(Loan, lambda cls: cls.library_id == lid, include_aliases=True))

@app.before_request
def access_control():
    endpoint=request.endpoint or ""
    open_endpoints={"login", "static", "viewer_catalog"}
    if endpoint in open_endpoints or endpoint.startswith("static"): return
    if not session.get("user_id") and session.get("role") != "viewer": return redirect(url_for("login"))
    if session.get("role") == "viewer" and endpoint not in {"viewer_catalog", "logout"}: return redirect(url_for("viewer_catalog"))

@app.context_processor
def inject_globals():
    return {"standard_shelves": STANDARD_SHELVES, "today": date.today().isoformat(),
            "role": session.get("role"), "is_viewer": session.get("role")=="viewer",
            "is_main_admin": session.get("role")=="main_admin",
            "current_library": Library.query.get(session.get("library_id")) if session.get("library_id") and session.get("role") != "viewer" else None, "libraries_for_menu": Library.query.filter(Library.id.in_(session.get("library_ids", []))).order_by(Library.id).all() if session.get("role")=="manager" else Library.query.order_by(Library.id).all()}

@app.route("/")
@require_admin
def index():
    all_books=Book.query.order_by(Book.id.desc()).all()
    total=len(all_books)
    active=[l for l in Loan.query.all() if l.return_date is None]
    overdue=[l for l in active if l.due_date and l.due_date < date.today()]
    recent=all_books[:5]
    people={}
    for loan in active:
        people[loan.rank+"|"+loan.full_name]={"rank":loan.rank,"name":loan.full_name,"count":people.get(loan.rank+"|"+loan.full_name,{}).get("count",0)+1}
    return render_template("dashboard.html",total=total,loaned=len(active),on_shelf=total-len(active),people_count=len(people),recent=recent,active=active[:6],overdue=len(overdue))

@app.route("/books")
@require_admin
def books():
    q=request.args.get("q","").strip(); shelf=request.args.get("shelf",""); origin=request.args.get("origin",""); status=request.args.get("status","")
    query=Book.query
    if shelf: query=query.filter(Book.shelf==shelf)
    if origin: query=query.filter(Book.origin==origin)
    result=query.order_by(Book.id.asc()).all()
    if q:
        result=[b for b in result if matches_search(q, b.title, b.author, b.isbn, b.inventory_no)]
    if status=="loaned": result=[b for b in result if b.active_loan]
    elif status=="shelf": result=[b for b in result if not b.active_loan]
    total=Book.query.count(); loaned=sum(1 for b in Book.query.all() if b.active_loan)
    return render_template("index.html",books=result,total=total,loaned=loaned,q=q,shelf=shelf,origin=origin,status=status,next_url=request.full_path)

@app.route("/personnel")
@require_admin
def personnel():
    q=request.args.get("q","").strip()
    rows={}
    for loan in Loan.query.order_by(Loan.loan_date.desc()).all():
        key=loan.rank+"|"+loan.full_name
        if q and q.lower() not in (loan.rank+" "+loan.full_name).lower(): continue
        if key not in rows: rows[key]={"rank":loan.rank,"name":loan.full_name,"active":[],"history":0,"last":loan.loan_date}
        rows[key]["history"]+=1
        if loan.return_date is None: rows[key]["active"].append(loan)
    return render_template("personnel.html",people=sorted(rows.values(),key=lambda x:x["name"]),q=q)

@app.route("/reports")
@require_admin
def reports():
    all_books=Book.query.all(); all_loans=Loan.query.all()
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
        inventory_raw=request.form.get("inventory_no","").strip()
        try: inventory_no=int(inventory_raw) if inventory_raw else next_inventory_no(current_library_id())
        except ValueError:
            flash("Envanter numarası pozitif bir tam sayı olmalıdır.","error"); return redirect(url_for("new_book", next=request.form.get("next", url_for("books"))))
        if inventory_no < 1 or Book.query.filter_by(library_id=current_library_id(), inventory_no=inventory_no).first():
            flash("Bu envanter numarası bu kütüphanede zaten kullanılıyor veya geçersiz.","error"); return redirect(url_for("new_book"))
        b=Book(library_id=current_library_id(),inventory_no=inventory_no,title=title,author=request.form.get("author","").strip(),isbn=request.form.get("isbn","").strip(),
          publisher=request.form.get("publisher","").strip(),publication_year=request.form.get("publication_year","").strip(),
          edition=request.form.get("edition","").strip(),language=request.form.get("language","").strip(),
          origin=request.form.get("origin","Yerli"),shelf=request.form.get("shelf","").strip(),
          notes=request.form.get("notes","").strip())
        custom=request.form.get("custom_shelf","").strip()
        if custom: b.shelf=custom
        db.session.add(b); db.session.commit()
        flash(f"Kitap kaydedildi. Envanter numarası: {b.inventory_no}","success")
        return return_to_previous("books")
    return render_template("book_form.html",book=None,manual_shelf=manual_shelf_for_current_library(),suggested_inventory_no=next_inventory_no(current_library_id()),next_url=request.args.get("next", url_for("books")))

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
        b.inventory_no=new_inventory
        for field in ["title","author","isbn","publisher","publication_year","edition","language","page_count","origin","notes"]:
            setattr(b,field,request.form.get(field,"").strip())
        custom=request.form.get("custom_shelf","").strip()
        b.shelf=custom or request.form.get("shelf","A1").strip()
        db.session.commit(); flash("Kitap güncellendi.","success"); return return_to_previous("books")
    return render_template("book_form.html",book=b,manual_shelf=manual_shelf_for_current_library(),next_url=request.args.get("next", url_for("books")))

@app.route("/book/<int:book_id>/delete",methods=["POST"])
@require_admin
def delete_book(book_id):
    b=Book.query.get_or_404(book_id)
    if b.active_loan:
        flash("Ödünçteki kitap silinemez. Önce iade alın.","error")
    elif b.loans:
        flash("Ödünç geçmişi bulunan kitap silinemez; geçmiş kayıtların korunması için yalnızca hiç işlem görmemiş kitaplar silinebilir.","error")
    else:
        db.session.delete(b); db.session.commit(); flash("Kitap silindi.","success")
    return return_to_previous("books")

@app.route("/loan/new/<int:book_id>",methods=["GET","POST"])
@require_admin
def new_loan(book_id):
    b=Book.query.get_or_404(book_id)
    if b.active_loan:
        flash("Bu kitap zaten ödünç verilmiş.","error"); return return_to_previous("books")
    if request.method=="POST":
        pbik=""
        rank=request.form.get("rank","").strip()
        name=request.form.get("full_name","").strip()
        if not all([rank,name]):
            flash("Rütbe ve ad soyad zorunludur.","error")
        else:
            due=request.form.get("due_date") or None
            loan=Loan(book_id=b.id,library_id=b.library_id,pbik="",rank=rank,full_name=name,
                loan_date=date.fromisoformat(request.form["loan_date"]),
                due_date=date.fromisoformat(due) if due else None,
                note=request.form.get("note","").strip())
            db.session.add(loan); db.session.commit()
            flash("Ödünç verme kaydedildi.","success"); return return_to_previous("books")
    default_due_date = (date.today() + timedelta(days=15)).isoformat()
    due_date_value = request.form.get("due_date") or default_due_date
    return render_template("loan_form.html",book=b,next_url=request.args.get("next", url_for("books")),
        today=date.today().isoformat(), due_date_value=due_date_value)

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
    status=request.args.get("status","all")
    query=Loan.query.join(Book)
    if status=="active": query=query.filter(Loan.return_date.is_(None))
    elif status=="returned": query=query.filter(Loan.return_date.isnot(None))
    results=query.order_by(Loan.loan_date.desc()).all()
    if q: results=[l for l in results if matches_search(q, l.full_name, l.rank, l.book.title, l.book.author, l.book.isbn, l.book.inventory_no)]
    today=date.today()
    overdue_count=sum(1 for l in results if l.return_date is None and l.due_date and l.due_date < today)
    due_today_count=sum(1 for l in results if l.return_date is None and l.due_date == today)
    return render_template("loans.html",loans=results,q=q,status=status,next_url=request.full_path,
        today=today,overdue_count=overdue_count,due_today_count=due_today_count)

@app.route("/isbn/<isbn>")
def isbn_lookup(isbn):
    """Birden fazla katalogdan ISBN bilgisi toplar; boş alanları doldurur."""
    isbn = "".join(ch for ch in isbn if ch.isdigit() or ch.upper() == "X").upper()
    if len(isbn) not in (10, 13):
        return jsonify({"found": False, "isbn": isbn, "message": "ISBN 10 veya 13 karakter olmalıdır."}), 400

    data = {"isbn": isbn}
    sources = []
    headers = {"User-Agent": "KutuphaneYonetimSistemi/1.0 (library metadata lookup)"}

    # 1) Google Books: başlık, yazar, yayınevi, tarih, dil ve sayfa sayısı.
    try:
        r = requests.get(
            "https://www.googleapis.com/books/v1/volumes",
            params={"q": "isbn:" + isbn, "maxResults": 5},
            headers=headers, timeout=10
        )
        r.raise_for_status()
        items = r.json().get("items", [])
        for item in items:
            v = item.get("volumeInfo", {})
            identifiers = v.get("industryIdentifiers", [])
            ids = {x.get("identifier", "") for x in identifiers}
            if ids and isbn not in ids:
                continue
            candidate = {
                "title": v.get("title", ""),
                "author": ", ".join(v.get("authors", [])),
                "publisher": v.get("publisher", ""),
                "publication_year": str(v.get("publishedDate", ""))[:4],
                "language": v.get("language", ""),
                "page_count": str(v.get("pageCount", "") or ""),
            }
            for key, value in candidate.items():
                if value and not data.get(key):
                    data[key] = value
            if any(candidate.values()):
                sources.append("Google Books")
                break
    except Exception:
        pass

    # 2) Open Library Books API: edition seviyesindeki yayınevi ve sayfa bilgisi.
    try:
        r = requests.get(
            "https://openlibrary.org/api/books.json",
            params={"bibkeys": "ISBN:" + isbn, "jscmd": "data", "format": "json"},
            headers=headers, timeout=10
        )
        r.raise_for_status()
        record = r.json().get("ISBN:" + isbn, {})
        candidate = {
            "title": record.get("title", ""),
            "author": ", ".join(a.get("name", "") for a in record.get("authors", []) if a.get("name")),
            "publisher": ", ".join(p.get("name", "") for p in record.get("publishers", []) if p.get("name")),
            "publication_year": str(record.get("publish_date", ""))[-4:],
            "page_count": str(record.get("number_of_pages", "") or ""),
        }
        found = False
        for key, value in candidate.items():
            if value and not data.get(key):
                data[key] = value
                found = True
        if found:
            sources.append("Open Library")
    except Exception:
        pass

    # 3) ISBN'e doğrudan yönlenen Open Library edition uç noktası (ek yedek).
    if not data.get("title") or not data.get("page_count") or not data.get("publisher"):
        try:
            r = requests.get(f"https://openlibrary.org/isbn/{isbn}.json", headers=headers, timeout=10)
            if r.ok:
                v = r.json()
                candidate = {
                    "title": v.get("title", ""),
                    "publisher": ", ".join(v.get("publishers", []) or []),
                    "publication_year": str(v.get("publish_date", ""))[-4:],
                    "page_count": str(v.get("number_of_pages", "") or ""),
                }
                found = False
                for key, value in candidate.items():
                    if value and not data.get(key):
                        data[key] = value
                        found = True
                if found:
                    sources.append("Open Library ISBN")
        except Exception:
            pass

    data["found"] = bool(data.get("title") or data.get("author") or data.get("publisher"))
    data["sources"] = list(dict.fromkeys(sources))
    return jsonify(data)

@app.route("/export")
@require_admin
def export_excel():
    wb=Workbook(); ws=wb.active; ws.title="Kitaplar"
    ws.append(["Envanter No","Kitap Adı","Yazar","ISBN","Yayınevi","Basım Yılı","Baskı","Dil","Yerli/Yabancı","Raf","Kayıt Tarihi","Durum","Üzerindeki Personel"])
    for b in Book.query.order_by(Book.id).all():
        l=b.active_loan
        ws.append([b.inventory_no,b.title,b.author,b.isbn,b.publisher,b.publication_year,b.edition,b.language,b.origin,b.shelf,
          b.added_at.isoformat(), "Ödünçte" if l else "Rafta", f"{l.rank} {l.full_name}" if l else ""])
    out=io.BytesIO(); wb.save(out); out.seek(0)
    return send_file(out,as_attachment=True,download_name="kutuphane_kitap_listesi.xlsx",mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

# Eski şablon bağlantılarıyla uyumluluk: url_for('export') da çalışır.
app.add_url_rule("/export", endpoint="export", view_func=export_excel)

@app.route("/export/loans")
@require_admin
def export_loans():
    wb=Workbook(); ws=wb.active; ws.title="Odunc-Iade"
    ws.append(["İşlem No","Envanter No","Kitap Adı","Rütbe","Ad Soyad","Veriliş Tarihi","Planlanan İade","Gerçek İade","Durum"])
    for l in Loan.query.join(Book).order_by(Loan.loan_date.desc()).all():
        ws.append([l.id,l.book.inventory_no,l.book.title,l.rank,l.full_name,l.loan_date.isoformat(),
          l.due_date.isoformat() if l.due_date else "",l.return_date.isoformat() if l.return_date else "",
          "Ödünçte" if not l.return_date else "İade edildi"])
    out=io.BytesIO(); wb.save(out); out.seek(0)
    return send_file(out,as_attachment=True,download_name="odunc_iade_gecmisi.xlsx",mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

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
                     origin=row.get("origin", "Yerli"), shelf=row.get("shelf", ""))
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
                meta = {}
                if isbn:
                    try:
                        r = requests.get("https://www.googleapis.com/books/v1/volumes", params={"q":"isbn:"+isbn,"maxResults":5}, timeout=6)
                        if r.ok:
                            for item in r.json().get("items", []):
                                v = item.get("volumeInfo", {})
                                ids = {x.get("identifier", "") for x in v.get("industryIdentifiers", [])}
                                if ids and isbn not in ids: continue
                                meta = {"title":v.get("title", ""), "author":", ".join(v.get("authors", [])),
                                        "publisher":v.get("publisher", ""), "publication_year":str(v.get("publishedDate", ""))[:4],
                                        "language":v.get("language", ""), "page_count":str(v.get("pageCount", "") or "")}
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
                               "origin":"Yerli" if meta.get("language","").lower() in ("tr","tur","") else "Yabancı",
                               "mismatch":mismatch,"duplicate":duplicate,"meta_title":meta.get("title",""),"meta_author":meta.get("author","")})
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
    ws.append(["Envanter No","ISBN","Kitap Adı","Yazar","Raf"])
    ws.append(["","9789751705274","Nutuk","Mustafa Kemal Atatürk",""])
    ws.column_dimensions["A"].width=16; ws.column_dimensions["B"].width=20; ws.column_dimensions["C"].width=38; ws.column_dimensions["D"].width=30; ws.column_dimensions["E"].width=18
    out=io.BytesIO(); wb.save(out); out.seek(0)
    return send_file(out,as_attachment=True,download_name="kitap_ekleme_sablonu.xlsx",mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        mode=request.form.get("mode")
        if mode == "viewer":
            session.clear(); session["role"]="viewer"
            return redirect(url_for("viewer_catalog"))
        username=request.form.get("username","").strip(); password=request.form.get("password","")
        user=User.query.filter_by(username=username,active=True).first()
        if not user or not check_password_hash(user.password_hash,password):
            flash("Kullanıcı adı veya parola hatalı.","error"); return render_template("login.html")
        session.clear(); session["user_id"]=user.id; session["username"]=user.username; session["role"]=user.role
        if user.role == "main_admin":
            libs=Library.query.order_by(Library.id).all(); session["library_ids"]=[x.id for x in libs]
            session["library_id"]=libs[0].id if libs else None
        else:
            ids=[x.library_id for x in UserLibrary.query.filter_by(user_id=user.id).all()]
            session["library_ids"]=ids; session["library_id"]=ids[0] if ids else None
            if not ids: session.clear(); flash("Bu kullanıcıya kütüphane yetkisi verilmemiş.","error"); return render_template("login.html")
        return redirect(url_for("index"))
    return render_template("login.html")

@app.route("/logout")
def logout():
    session.clear(); return redirect(url_for("login"))

@app.route("/viewer")
def viewer_catalog():
    if session.get("role") != "viewer": return redirect(url_for("login"))
    q=request.args.get("q","").strip()
    query=Book.query.join(Library, Book.library_id==Library.id)
    rows=query.order_by(Library.id,Book.title).all()
    if q: rows=[b for b in rows if matches_search(q, b.title, b.author, b.isbn, b.inventory_no, b.library.name, b.shelf)]
    return render_template("viewer.html",books=rows)

@app.route("/switch-library", methods=["POST"])
def switch_library():
    lid=request.form.get("library_id",type=int)
    if lid not in session.get("library_ids",[]): abort(403)
    session["library_id"]=lid
    return redirect(request.referrer or url_for("index"))

@app.route("/admin/users", methods=["GET","POST"])
@require_main
def manage_users():
    if request.method=="POST":
        username=request.form.get("username","").strip()
        password=request.form.get("password","")
        role=request.form.get("role","manager")
        ids=request.form.getlist("library_ids",type=int)
        valid_ids={x.id for x in Library.query.filter(Library.id.in_(ids)).all()}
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
    return render_template("users.html",users=users,libraries=Library.query.order_by(Library.id).all())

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

with app.app_context():
    db.create_all()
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
    # Ana yönetici ilk açılışta Render ortam değişkenlerinden oluşturulur; parola veritabanında hash saklanır.
    admin_name=os.environ.get("MAIN_ADMIN_USERNAME","").strip(); admin_pass=os.environ.get("MAIN_ADMIN_PASSWORD","")
    if admin_name and admin_pass and not User.query.filter_by(username=admin_name).first():
        db.session.add(User(username=admin_name,password_hash=generate_password_hash(admin_pass),role="main_admin")); db.session.commit()

if __name__=="__main__":
    app.run(host="0.0.0.0",port=int(os.environ.get("PORT",5000)),debug=True)
