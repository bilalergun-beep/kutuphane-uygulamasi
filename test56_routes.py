def register(app, ns):
    globals().update(ns)
    def lock_operations():
        if db.engine.dialect.name=='postgresql': db.session.execute(text('SELECT pg_advisory_xact_lock(560056)'))
        else: db.session.execute(text('BEGIN IMMEDIATE'))
    def active_reservations():
        return Reservation.query.filter(Reservation.state=='active',Reservation.expires>datetime.utcnow())
    def loan_count(pbik):
        return Loan.query.execution_options(all_libraries=True).filter_by(pbik=pbik,return_date=None).count()
    ns.update(lock_operations=lock_operations,active_reservations=active_reservations,loan_count=loan_count)
    def patron():
        if session.get('role')!='viewer': abort(403)
        return db.session.get(Patron,session['pbik'])
    def account():
        return patron() if session.get('role')=='viewer' else db.session.get(User,session.get('user_id'))
    def send_token(a,mode,kind,email):
        key=os.getenv('RESEND_API_KEY'); sender=os.getenv('MAIL_FROM'); root=os.getenv('PUBLIC_BASE_URL','').rstrip('/')
        if not key or not sender or not root.startswith('https://'): return False
        raw=secrets.token_urlsafe(32); ident=a.pbik if mode=='viewer' else a.username
        db.session.add(MailToken(digest=hashlib.sha256(raw.encode()).hexdigest(),kind=kind,account=ident,mode=mode,email=email,expires=datetime.utcnow()+timedelta(minutes=15)))
        try:
            r=requests.post('https://api.resend.com/emails',headers={'Authorization':'Bearer '+key},json={'from':sender,'to':[email],'subject':'Kütüphane hesap işlemi','text':root+url_for('mail_token',token=raw)},timeout=10); r.raise_for_status(); db.session.commit(); return True
        except requests.RequestException: db.session.rollback(); return False
    @app.route('/profile',methods=['GET','POST'])
    def profile():
        a=account()
        if not a: abort(403)
        if request.method=='POST':
            if isinstance(a,Patron):
                a.full_name=request.form.get('full_name','').strip()[:200]; a.rank=request.form.get('rank','').strip()[:100]; a.duty=request.form.get('duty','').strip()[:200]
                if not a.full_name: flash('Ad soyad zorunlu.','error'); return redirect(url_for('profile'))
            email=request.form.get('email','').strip()[:254]
            if email!=a.email: a.email=email; a.verified=False
            db.session.commit()
            if email and not a.verified: flash('Doğrulama bağlantısı gönderildi.' if send_token(a,'viewer' if isinstance(a,Patron) else 'admin','verify',email) else 'E-posta gönderimi yapılandırılmamış veya başarısız.','info')
            return redirect(url_for('viewer_catalog' if isinstance(a,Patron) else 'settings'))
        return render_template('profile56.html',a=a)
    @app.route('/change-password',methods=['GET','POST'])
    def change_password():
        a=account()
        mode=request.values.get('mode','viewer')
        if not a and request.method=='POST':
            ident=request.form.get('username','').strip()
            a=db.session.get(Patron,ident) if mode=='viewer' else User.query.filter_by(username=ident,active=True).first()
        if request.method=='POST':
            pw=request.form.get('new','')
            if a and check_password_hash(a.password_hash,request.form.get('old','')) and len(pw)>=8 and pw==request.form.get('confirm'):
                a.password_hash=generate_password_hash(pw); db.session.commit(); flash('Şifre değiştirildi.','success'); return redirect(url_for('profile' if session.get('role') else 'login'))
            flash('Mevcut şifre veya yeni şifre hatalı (en az 8 karakter).','error')
        return render_template('password56.html',reset=False,mode=mode,anonymous=not session.get('role'))
    @app.route('/forgot',methods=['GET','POST'])
    def forgot():
        if request.method=='POST':
            mode=request.form.get('mode'); ident=request.form.get('username','').strip(); email=request.form.get('email','').strip()
            a=db.session.get(Patron,ident) if mode=='viewer' else User.query.filter_by(username=ident,active=True).first()
            if a and a.verified and a.email==email: send_token(a,mode,'reset',email)
            flash('Bilgiler eşleşiyorsa ve e-posta hizmeti etkinse bağlantı gönderilir.','info')
        return render_template('forgot56.html',mode=request.values.get('mode','viewer'))
    @app.route('/mail/<token>',methods=['GET','POST'])
    def mail_token(token):
        t=db.session.get(MailToken,hashlib.sha256(token.encode()).hexdigest())
        if not t or t.expires<=datetime.utcnow(): abort(400)
        a=db.session.get(Patron,t.account) if t.mode=='viewer' else User.query.filter_by(username=t.account,active=True).first()
        if not a or a.email!=t.email: abort(400)
        if request.method=='POST':
            if t.kind=='verify': a.verified=True
            else:
                pw=request.form.get('new','')
                if len(pw)<8 or pw!=request.form.get('confirm'): abort(400)
                a.password_hash=generate_password_hash(pw)
            db.session.delete(t); db.session.commit(); flash('Hesap işlemi tamamlandı.','success'); return redirect(url_for('login'))
        return render_template('password56.html',reset=True,verify=t.kind=='verify')
    @app.route('/my-books')
    def my_books():
        a=patron(); loans=Loan.query.filter_by(pbik=a.pbik,return_date=None).all(); reservations=active_reservations().filter_by(pbik=a.pbik).all()
        books_by_id={b.id:b for b in Book.query.filter(Book.id.in_([r.book_id for r in reservations])).all()}
        return render_template('my_books56.html',loans=loans,reservations=reservations,books_by_id=books_by_id,now=datetime.utcnow())
    @app.post('/reserve/<int:book_id>')
    def reserve(book_id):
        a=patron(); lock_operations(); b=Book.query.get_or_404(book_id)
        if not a.full_name or b.active_loan or active_reservations().filter_by(book_id=b.id).first() or active_reservations().filter_by(pbik=a.pbik).count()>=3:
            db.session.rollback(); flash('Kitap uygun değil, profil eksik veya rezervasyon hakkı dolu.','error')
        else:
            db.session.add(Reservation(book_id=b.id,library_id=b.library_id,pbik=a.pbik,title=b.title,expires=datetime.utcnow()+timedelta(hours=24))); db.session.commit(); flash('Kitap 24 saatliğine ayrıldı.','success')
        return return_to_previous('viewer_catalog')
    @app.post('/reservation/<int:rid>/cancel')
    def cancel_reservation(rid):
        a=patron(); lock_operations(); r=active_reservations().filter_by(id=rid,pbik=a.pbik).first_or_404(); r.state='cancelled'; db.session.commit(); return return_to_previous('my_books')
    @app.get('/request-counts')
    @require_admin
    def request_counts():
        ids=session.get('library_ids',[])
        rows=db.session.query(Reservation.library_id,db.func.count(Reservation.id)).filter(Reservation.library_id.in_(ids),Reservation.state=='active',Reservation.expires>datetime.utcnow()).group_by(Reservation.library_id).all()
        counts=dict(rows)
        return {'total':sum(counts.values()),'libraries':[{'name':l.name,'count':counts[l.id],'url':url_for('requests56',library=l.id)} for l in Library.query.filter(Library.id.in_(ids)).order_by(Library.id).all() if counts.get(l.id)]},200,{'Cache-Control':'no-store'}
    @app.route('/requests')
    @require_admin
    def requests56():
        lid=request.args.get('library',type=int)
        if lid is not None:
            if lid not in session.get('library_ids',[]): abort(403)
            session['library_id']=lid
        rows=Reservation.query.filter_by(library_id=current_library_id()).order_by(Reservation.created.desc()).all(); history=request.args.get('history')=='1'; now=datetime.utcnow()
        rows=[r for r in rows if (r.state!='active' or r.expires<=now)==history]
        return render_template('requests56.html',rows=rows,now=now,history=history,tr_offset58=timedelta(hours=3),books_by_id={b.id:b for b in Book.query.filter(Book.id.in_([r.book_id for r in rows])).all()},patrons={r.pbik:db.session.get(Patron,r.pbik) for r in rows})
    @app.post('/requests/history/delete')
    @require_admin
    def delete_request_history():
        lid=current_library_id()
        if lid is None or lid not in session.get('library_ids',[]) or request.form.get('library_id',type=int)!=lid: abort(403)
        ids=request.form.getlist('ids',type=int)
        if not ids:
            flash('Silinecek talep seçilmedi.','error'); return redirect(url_for('requests56',history=1))
        lock_operations()
        now=datetime.utcnow()
        rows=Reservation.query.filter(Reservation.library_id==lid,Reservation.id.in_(ids),db.or_(Reservation.state!='active',Reservation.expires<=now)).all()
        for row in rows: db.session.delete(row)
        db.session.commit()
        flash(f'{len(rows)} geçmiş talep silindi.','success')
        return redirect(url_for('requests56',history=1))
    @app.post('/requests/<int:rid>')
    @require_admin
    def request_action(rid):
        lock_operations(); r=active_reservations().filter_by(id=rid,library_id=current_library_id()).first_or_404(); a=db.session.get(Patron,r.pbik); b=Book.query.get_or_404(r.book_id)
        if request.form.get('action')=='cancel': r.state='cancelled'
        elif a and not b.active_loan and loan_count(a.pbik)<3:
            db.session.add(Loan(book_id=b.id,library_id=b.library_id,pbik=a.pbik,rank=a.rank or '',full_name=a.full_name,duty=a.duty,loan_date=date.today(),due_date=date.today()+timedelta(days=15))); r.state='fulfilled'
        else: db.session.rollback(); flash('Ödünç hakkı dolu veya kitap uygun değil.','error'); return redirect(url_for('requests56'))
        db.session.commit(); return redirect(url_for('requests56'))
    @app.route('/patrons',methods=['GET','POST'])
    @require_main
    def patrons56():
        if request.method=='POST':
            pbik=request.form.get('pbik','').strip()
            if not re.fullmatch(r'[0-9]{3,30}',pbik): flash('Geçerli PİBİK giriniz.','error')
            elif db.session.get(Patron,pbik): flash('Bu PİBİK zaten kayıtlı.','error')
            else: db.session.add(Patron(pbik=pbik,password_hash=generate_password_hash(pbik))); db.session.commit(); flash('Hesap oluşturuldu.','success')
        return render_template('patrons56.html',rows=Patron.query.order_by(Patron.pbik).all())

    @app.post('/patrons/<pbik>/reset')
    @require_main
    def patron_reset56(pbik):
        a=db.session.get(Patron,pbik)
        if not a: abort(404)
        pw=request.form.get('password','')
        if len(pw)<8: abort(400)
        a.password_hash=generate_password_hash(pw); db.session.commit(); flash('Şifre sıfırlandı.','success'); return redirect(url_for('patrons56'))
