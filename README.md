# Safranbolu Jandarma Komando Eğitim Merkez Komutanlığı – Kütüphane Yönetim Sistemi

Bu paket, kütüphane uygulamasının geliştirilmiş arayüz ve işlev taslağıdır.

## Menü ve ekranlar
- Ana Sayfa: envanter özeti, son eklenen kitaplar, ödünç işlemleri ve personel kullanım özeti.
- Kitaplar: envanter numarası, ISBN, raf, yerli/yabancı, kitap durumu, arama ve filtreler.
- Ödünç İşlemleri: personel bilgileriyle ödünç verme, iade ve geçmiş kayıtlar.
- Personel Durumu: PBİK, rütbe, ad-soyad, üzerindeki kitaplar ve işlem geçmişi. Personel ana kaydı tutulmaz; bilgiler ödünç işlemlerinden derlenir.
- Raporlar: envanter ve ödünç/iade sayıları, yerli/yabancı dağılımı ve Excel çıktıları.
- Ayarlar: kurumsal bilgiler, Excel içe/dışa aktarma ve yayına hazırlık notları.

## Yerelde çalıştırma
Python 3.11+ önerilir.

```bash
python -m venv .venv
# Windows:
.venv\\Scripts\\activate
pip install -r requirements.txt
python app.py
```
Tarayıcıda http://127.0.0.1:5000 açın.

## Ortak kullanım için yayınlama
Uygulama henüz internette yayınlanmış değildir. Çok cihazlı kullanım için PostgreSQL bağlantısı (`DATABASE_URL`), güçlü `SECRET_KEY`, HTTPS ve Gunicorn gerekir. Kamera ile ISBN tarama için HTTPS zorunludur.

**Önemli:** Bu sürüm prototiptir. Gerçek kurumsal/personel verisi girilmeden önce kullanıcı girişi ve rol bazlı yetkilendirme, otomatik yedekleme, denetim kayıtları, güvenli oturum yönetimi ve veri koruma kontrolleri tamamlanmalıdır. Ayarlar ekranındaki dışa aktarma ve içe aktarma bağlantıları işlevseldir; güvenlik/backup yönetim paneli henüz uygulanmamıştır.

## Excel şablonu
Uygulamadaki Ayarlar > Excel Şablonunu İndir bağlantısını kullanın. Sütunlar: Kitap Adı, Yazar, ISBN, Yayınevi, Basım Yılı, Baskı, Dil, Yerli/Yabancı, Raf. Her fiziksel nüsha ayrı kayıt ve ayrı envanter numarası alır; aynı ISBN tekrarlanabilir.


### ISBN metadata update
- ISBN lookup merges Google Books and Open Library metadata, including page count where available.
- The book form includes separate barcode scanning and OCR reading controls. OCR uses Tesseract.js from a CDN and requires an internet connection.
- Existing databases are upgraded by adding the `page_count` column if it is missing; existing book and loan records are preserved.
- Public catalog coverage varies by ISBN; missing values can still be entered manually.

## Envanter numarası (güncel sürüm)
- Her kitap, ait olduğu kütüphane içinde benzersiz bir pozitif envanter numarası taşır.
- Kütüphaneler birbirinden bağımsız numaralandırılır; aynı numara farklı kütüphanelerde kullanılabilir.
- Yeni kitap formu, seçili kütüphanedeki en küçük boş pozitif numarayı önerir; kullanıcı bu numarayı elle değiştirebilir.
- Silinen kitapların boşalttığı en küçük numara yeniden önerilir.
- Excel şablonunda “Envanter No” isteğe bağlıdır. Boşsa aktarım sırasında sıradaki uygun numara verilir; doluysa aynı kütüphanede çakışma kontrolü yapılır.
- Eski kayıtlar ilk veritabanı açılışında, her kütüphane içinde mevcut kayıt sırasına göre numaralandırılır. Kitapların dahili veritabanı kimlikleri ve ödünç ilişkileri korunur.
