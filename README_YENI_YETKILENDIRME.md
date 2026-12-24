# Çoklu Kütüphane ve Yetkilendirme Güncellemesi

## Önemli
Bu sürüm mevcut kitap/ödünç/personel kayıtlarını silmez. İlk açılışta dört kütüphane kaydı oluşturur; mevcut kitap ve ödünç kayıtlarının `library_id` alanını ilk kütüphaneye bağlar. Veritabanı değişikliği otomatik ve geriye dönük uyumludur. Yine de canlıya almadan önce Supabase yedeği alın.

## Render ortam değişkenleri
Render > kutuphane-uygulamasi > Environment bölümüne şu değişkenleri ekleyin:

- `SECRET_KEY`: Uzun, rastgele ve tahmin edilemez bir değer.
- `MAIN_ADMIN_USERNAME`: İlk ana yönetici için belirleyeceğiniz kullanıcı adı.
- `MAIN_ADMIN_PASSWORD`: İlk ana yönetici için en az 12 karakterli güçlü parola.

Parolayı sohbetten paylaşmayın. Render ortam değişkenlerine kendiniz girin. İlk açılışta bu bilgilerle ana yönetici hesabı oluşturulur; parola hash olarak saklanır. Aynı kullanıcı adıyla hesap zaten varsa parola otomatik değiştirilmez.

## Roller
- **Kullanıcı:** Giriş ekranında şifresiz "Kullanıcı olarak devam et" seçer. Dört kütüphanedeki kitapları, ISBN/yazar/kütüphane ve Rafta/Ödünçte durumuyla görür. Değişiklik yapamaz.
- **Kütüphane yetkilisi:** Ana yöneticinin oluşturduğu kullanıcı adı/parolayla girer. Sadece atandığı kütüphaneleri yönetir. Birden fazla atanmışsa üstteki kütüphane seçiminden geçiş yapar.
- **Ana yönetici:** Dört kütüphanenin tümünü yönetir. Kullanıcı Yetkileri ekranından yeni kütüphane yetkilisi veya yeni ana yönetici oluşturabilir; mevcut kullanıcının rolünü değiştirebilir, kütüphane yetkilerini düzenleyebilir, hesabı pasifleştirebilir ve en az 10 karakterli yeni parola belirleyerek parola sıfırlayabilir. Parolalar hash olarak saklanır.

## Excel ile kitap aktarımı
- Şablonda ISBN, Kitap Adı ve Yazar sütunları zorunludur.
- **Raf** sütunu isteğe bağlıdır. Boş bırakılırsa raf numarası boş kaydedilir; daha sonra kitap düzenleme ekranından elle girilebilir.
- Raf alanı serbest metindir; örneğin `A-01`, `B-12` veya `3. Raf`.

## Dağıtım
1. Önce Supabase projesinin yedeğini alın.
2. ZIP içindeki dosyaları GitHub deposunda aynı yollarla değiştirin. `app.py`, `templates/` ve `static/` klasörleri birlikte yüklenmelidir.
3. Render otomatik deploy tamamlanana kadar bekleyin.
4. Render Environment değişkenlerini kontrol edin ve servis yeniden başlatılsın.
5. İlk olarak ana yönetici girişi yapın; Kullanıcı Yetkileri ekranından kütüphane yetkililerini oluşturun.

## Kontrol notu
Bu çalışma ortamında Flask bağımlılıkları kurulu olmadığı için uygulama yerel test sunucusunda veya canlı PostgreSQL üzerinde uçtan uca çalıştırılamadı. `app.py` Python sözdizimi kontrolünden geçti. Bu nedenle bu paket henüz canlıya yüklenmeye hazır kabul edilmemelidir. Önce ayrı test ortamında doğrulama yapılmalıdır.
