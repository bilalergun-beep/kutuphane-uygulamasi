import os, io, json
from datetime import date, datetime
from flask import Flask, render_template, request, redirect, url_for, flash, send_file, jsonify
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import or_
from openpyxl import Workbook, load_workbook
import requests

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-before-deployment")
app.config["SQLALCHEMY_DATABASE_URI"] = os.environ.get("DATABASE_URL", "sqlite:///kutupphanem.db")
if app.config["SQLALCHEMY_DATABASE_URI"].startswith("postgres://"):
    app.config["SQLALCHEMY_DATABASE_URI"] = app.config["SQLALCHEMY_DATABASE_URI"].replace("postgres://", "postgresql://", 1)
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
db = SQLAlchemy(app)

STANDARD_SHELVES = [f"{letter}{n}" for letter in "ABC" for n in range(1,6)]

class Book(db.Model):
    id = db.Column(db.Integer, primary_key=True)  # envanter numarası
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

    @property
    def active_loan(self):
        return next((x for x in self.loans if x.return_date is None), None)

class Loan(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    book_id = db.Column(db.Integer, db.ForeignKey("book.id"), nullable=False, index=True)
    pbik = db.Column(db.String(80), nullable=False, index=True)
    rank = db.Column(db.String(100), nullable=False)
    full_name = db.Column(db.String(200), nullable=False, index=True)
    loan_date = db.Column(db.Date, nullable=False, default=date.today)
    due_date = db.Column(db.Date, nullable=True)
    return_date = db.Column(db.Date, nullable=True)
    note = db.Column(db.Text, default="")

@app.context_processor
def inject_globals():
    return {"standard_shelves": STANDARD_SHELVES, "today": date.today().isoformat()}

@app.route("/")
def index():
    all_books=Book.query.order_by(Book.id.desc()).all()
    total=len(all_books)
    active=[l for l in Loan.query.all() if l.return_date is None]
    overdue=[l for l in active if l.due_date and l.due_date < date.today()]
    recent=all_books[:5]
    people={}
    for loan in active:
        people[loan.pbik]={"pbik":loan.pbik,"rank":loan.rank,"name":loan.full_name,"count":people.get(loan.pbik,{}).get("count",0)+1}
    return render_template("dashboard.html",total=total,loaned=len(active),on_shelf=total-len(active),people_count=len(people),recent=recent,active=active[:6],overdue=len(overdue))

@app.route("/books")
def books():
    q=request.args.get("q","").strip(); shelf=request.args.get("shelf",""); origin=request.args.get("origin",""); status=request.args.get("status","")
    query=Book.query
    if q: query=query.filter(or_(Book.title.ilike(f"%{q}%"),Book.author.ilike(f"%{q}%"),Book.isbn.ilike(f"%{q}%"),Book.id.cast(db.String).ilike(f"%{q}%")))
    if shelf: query=query.filter(Book.shelf==shelf)
    if origin: query=query.filter(Book.origin==origin)
    result=query.order_by(Book.id.asc()).all()
    if status=="loaned": result=[b for b in result if b.active_loan]
    elif status=="shelf": result=[b for b in result if not b.active_loan]
    total=Book.query.count(); loaned=sum(1 for b in Book.query.all() if b.active_loan)
    return render_template("index.html",books=result,total=total,loaned=loaned,q=q,shelf=shelf,origin=origin,status=status)

@app.route("/personnel")
def personnel():
    q=request.args.get("q","").strip()
    rows={}
    for loan in Loan.query.order_by(Loan.loan_date.desc()).all():
        key=loan.pbik
        if q and q.lower() not in (loan.pbik+" "+loan.rank+" "+loan.full_name).lower(): continue
        if key not in rows: rows[key]={"pbik":key,"rank":loan.rank,"name":loan.full_name,"active":[],"history":0,"last":loan.loan_date}
        rows[key]["history"]+=1
        if loan.return_date is None: rows[key]["active"].append(loan)
    return render_template("personnel.html",people=sorted(rows.values(),key=lambda x:x["name"]),q=q)

@app.route("/reports")
def reports():
    all_books=Book.query.all(); all_loans=Loan.query.all()
    active=[l for l in all_loans if l.return_date is None]
    overdue=[l for l in active if l.due_date and l.due_date < date.today()]
    return render_template("reports.html",total=len(all_books),active=len(active),returned=sum(1 for l in all_loans if l.return_date),overdue=len(overdue),local=sum(1 for b in all_books if b.origin=="Yerli"),foreign=sum(1 for b in all_books if b.origin=="Yabancı"))

@app.route("/settings")
def settings():
    return render_template("settings.html")

@app.route("/book/new",methods=["GET","POST"])
def new_book():
    if request.method=="POST":
        title=request.form.get("title","").strip()
        if not title:
            flash("Kitap adı zorunludur.","error"); return redirect(url_for("new_book"))
        b=Book(title=title,author=request.form.get("author","").strip(),isbn=request.form.get("isbn","").strip(),
          publisher=request.form.get("publisher","").strip(),publication_year=request.form.get("publication_year","").strip(),
          edition=request.form.get("edition","").strip(),language=request.form.get("language","").strip(),
          origin=request.form.get("origin","Yerli"),shelf=request.form.get("shelf","A1").strip(),
          notes=request.form.get("notes","").strip())
        custom=request.form.get("custom_shelf","").strip()
        if custom: b.shelf=custom
        db.session.add(b); db.session.commit()
        flash(f"Kitap kaydedildi. Envanter numarası: {b.id}","success")
        return redirect(url_for("index"))
    return render_template("book_form.html",book=None)

@app.route("/book/<int:book_id>/edit",methods=["GET","POST"])
def edit_book(book_id):
    b=Book.query.get_or_404(book_id)
    if request.method=="POST":
        for field in ["title","author","isbn","publisher","publication_year","edition","language","page_count","origin","notes"]:
            setattr(b,field,request.form.get(field,"").strip())
        custom=request.form.get("custom_shelf","").strip()
        b.shelf=custom or request.form.get("shelf","A1").strip()
        db.session.commit(); flash("Kitap güncellendi.","success"); return redirect(url_for("index"))
    return render_template("book_form.html",book=b)

@app.route("/book/<int:book_id>/delete",methods=["POST"])
def delete_book(book_id):
    b=Book.query.get_or_404(book_id)
    if b.active_loan:
        flash("Ödünçteki kitap silinemez. Önce iade alın.","error")
    elif b.loans:
        flash("Ödünç geçmişi bulunan kitap silinemez; geçmiş kayıtların korunması için yalnızca hiç işlem görmemiş kitaplar silinebilir.","error")
    else:
        db.session.delete(b); db.session.commit(); flash("Kitap silindi.","success")
    return redirect(url_for("index"))

@app.route("/loan/new/<int:book_id>",methods=["GET","POST"])
def new_loan(book_id):
    b=Book.query.get_or_404(book_id)
    if b.active_loan:
        flash("Bu kitap zaten ödünç verilmiş.","error"); return redirect(url_for("index"))
    if request.method=="POST":
        pbik=request.form.get("pbik","").strip()
        rank=request.form.get("rank","").strip()
        name=request.form.get("full_name","").strip()
        if not all([pbik,rank,name]):
            flash("PBİK, rütbe ve ad soyad zorunludur.","error")
        else:
            due=request.form.get("due_date") or None
            loan=Loan(book_id=b.id,pbik=pbik,rank=rank,full_name=name,
                loan_date=date.fromisoformat(request.form["loan_date"]),
                due_date=date.fromisoformat(due) if due else None,
                note=request.form.get("note","").strip())
            db.session.add(loan); db.session.commit()
            flash("Ödünç verme kaydedildi.","success"); return redirect(url_for("index"))
    return render_template("loan_form.html",book=b)

@app.route("/loan/<int:loan_id>/return",methods=["POST"])
def return_loan(loan_id):
    loan=Loan.query.get_or_404(loan_id)
    if loan.return_date is None:
        loan.return_date=date.today(); db.session.commit()
        flash("Kitap iade alındı.","success")
    return redirect(request.referrer or url_for("index"))

@app.route("/loans")
def loans():
    q=request.args.get("q","").strip()
    status=request.args.get("status","all")
    query=Loan.query.join(Book)
    if q: query=query.filter(or_(Loan.pbik.ilike(f"%{q}%"),Loan.full_name.ilike(f"%{q}%"),Loan.rank.ilike(f"%{q}%"),Book.title.ilike(f"%{q}%")))
    if status=="active": query=query.filter(Loan.return_date.is_(None))
    elif status=="returned": query=query.filter(Loan.return_date.isnot(None))
    return render_template("loans.html",loans=query.order_by(Loan.loan_date.desc()).all(),q=q,status=status)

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
def export_excel():
    wb=Workbook(); ws=wb.active; ws.title="Kitaplar"
    ws.append(["Envanter No","Kitap Adı","Yazar","ISBN","Yayınevi","Basım Yılı","Baskı","Dil","Yerli/Yabancı","Raf","Kayıt Tarihi","Durum","Üzerindeki Personel","PBİK"])
    for b in Book.query.order_by(Book.id).all():
        l=b.active_loan
        ws.append([b.id,b.title,b.author,b.isbn,b.publisher,b.publication_year,b.edition,b.language,b.origin,b.shelf,
          b.added_at.isoformat(), "Ödünçte" if l else "Rafta", f"{l.rank} {l.full_name}" if l else "",l.pbik if l else ""])
    out=io.BytesIO(); wb.save(out); out.seek(0)
    return send_file(out,as_attachment=True,download_name="kutuphane_kitap_listesi.xlsx",mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

# Eski şablon bağlantılarıyla uyumluluk: url_for('export') da çalışır.
app.add_url_rule("/export", endpoint="export", view_func=export_excel)

@app.route("/export/loans")
def export_loans():
    wb=Workbook(); ws=wb.active; ws.title="Odunc-Iade"
    ws.append(["İşlem No","Envanter No","Kitap Adı","PBİK","Rütbe","Ad Soyad","Veriliş Tarihi","Planlanan İade","Gerçek İade","Durum"])
    for l in Loan.query.join(Book).order_by(Loan.loan_date.desc()).all():
        ws.append([l.id,l.book_id,l.book.title,l.pbik,l.rank,l.full_name,l.loan_date.isoformat(),
          l.due_date.isoformat() if l.due_date else "",l.return_date.isoformat() if l.return_date else "",
          "Ödünçte" if not l.return_date else "İade edildi"])
    out=io.BytesIO(); wb.save(out); out.seek(0)
    return send_file(out,as_attachment=True,download_name="odunc_iade_gecmisi.xlsx",mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

@app.route("/import",methods=["GET","POST"])
def import_excel():
    if request.method=="POST":
        f=request.files.get("file")
        if not f or not f.filename.lower().endswith(".xlsx"):
            flash("Lütfen .xlsx uzantılı Excel dosyası seçin.","error"); return redirect(url_for("import_excel"))
        try:
            ws=load_workbook(f,data_only=True).active
            headers=[str(c or "").strip().casefold() for c in next(ws.iter_rows(min_row=1,max_row=1,values_only=True))]
            required={"isbn","kitap adı","yazar"}
            if not required.issubset(set(headers)):
                flash("Excel başlıkları ISBN, Kitap Adı ve Yazar olmalıdır. Güncel şablonu indirin.","error")
                return redirect(url_for("import_excel"))
            positions={name:headers.index(name) for name in required}
            added=0; looked_up=0; not_found=0
            for row in ws.iter_rows(min_row=2,values_only=True):
                vals=list(row)
                def cell(key):
                    i=positions[key]
                    return str(vals[i] or "").strip() if i < len(vals) else ""
                isbn=cell("isbn"); title=cell("kitap adı"); author=cell("yazar")
                if not any((isbn,title,author)): continue
                meta={}
                if isbn:
                    # Import sırasında ISBN kataloglarından ek bibliyografik alanları tamamla.
                    try:
                        r=requests.get("https://www.googleapis.com/books/v1/volumes",params={"q":"isbn:"+isbn,"maxResults":5},timeout=6)
                        if r.ok:
                            for item in r.json().get("items",[]):
                                v=item.get("volumeInfo",{})
                                ids={x.get("identifier","") for x in v.get("industryIdentifiers",[])}
                                if ids and isbn not in ids: continue
                                meta={"title":v.get("title", ""),"author":", ".join(v.get("authors",[])),
                                      "publisher":v.get("publisher", ""),"publication_year":str(v.get("publishedDate", ""))[:4],
                                      "language":v.get("language", ""),"page_count":str(v.get("pageCount", "") or "")}
                                break
                    except Exception: pass
                    if not meta.get("title") or not meta.get("publisher") or not meta.get("page_count"):
                        try:
                            r=requests.get("https://openlibrary.org/api/books.json",params={"bibkeys":"ISBN:"+isbn,"jscmd":"data","format":"json"},timeout=6)
                            if r.ok:
                                v=r.json().get("ISBN:"+isbn,{})
                                fallback={"title":v.get("title", ""),"author":", ".join(a.get("name","") for a in v.get("authors",[]) if a.get("name")),
                                  "publisher":", ".join(a.get("name","") for a in v.get("publishers",[]) if a.get("name")),
                                  "publication_year":str(v.get("publish_date", ""))[-4:],"page_count":str(v.get("number_of_pages", "") or "")}
                                for k,vv in fallback.items():
                                    if vv and not meta.get(k): meta[k]=vv
                        except Exception: pass
                if meta: looked_up+=1
                else: not_found+=1
                final_title=title or meta.get("title", "")
                if not final_title: continue
                final_author=author or meta.get("author", "")
                lang=meta.get("language", "")
                b=Book(title=final_title,author=final_author,isbn=isbn,
                  publisher=meta.get("publisher", ""),publication_year=meta.get("publication_year", ""),
                  edition="",language=lang,page_count=meta.get("page_count", ""),
                  origin=("Yerli" if lang.lower() in ("tr","tur") else "Yabancı" if lang else "Yerli"),shelf="A1")
                db.session.add(b); added+=1
            db.session.commit()
            flash(f"{added} kitap eklendi. {looked_up} kitapta ISBN bilgisi bulundu; {not_found} kitapta katalog bilgisi bulunamadı.","success")
        except Exception:
            db.session.rollback(); flash("Dosya okunamadı. ISBN, Kitap Adı ve Yazar sütunlarını kontrol edin.","error")
        return redirect(url_for("index"))
    return render_template("import.html")

@app.route("/template")
def template_excel():
    wb=Workbook(); ws=wb.active; ws.title="Kitaplar"
    ws.append(["ISBN","Kitap Adı","Yazar"])
    ws.append(["9789751705274","Nutuk","Mustafa Kemal Atatürk"])
    ws.column_dimensions["A"].width=20; ws.column_dimensions["B"].width=38; ws.column_dimensions["C"].width=30
    out=io.BytesIO(); wb.save(out); out.seek(0)
    return send_file(out,as_attachment=True,download_name="kitap_ekleme_sablonu.xlsx",mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

with app.app_context():
    db.create_all()
    # create_all mevcut tabloları değiştirmez; eski veritabanlarına alanı güvenle ekle.
    from sqlalchemy import inspect, text
    if "page_count" not in {col["name"] for col in inspect(db.engine).get_columns("book")}:
        with db.engine.begin() as conn:
            conn.execute(text("ALTER TABLE book ADD COLUMN page_count VARCHAR(20) DEFAULT ''"))

if __name__=="__main__":
    app.run(host="0.0.0.0",port=int(os.environ.get("PORT",5000)),debug=True)
