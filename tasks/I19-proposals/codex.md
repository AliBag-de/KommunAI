# I19 · codex önerisi

## 1. İlk sürüm

- **Proje izinleri** — Kimlerin erişeceğini ve verinin buluta çıkıp çıkamayacağını seçerken eklenen ve çıkarılan ajanları gösterir.
- **Model seç** — Ajanın modelini, yerel veya bulut seçimini ve değişiklik nedenini kaydederken yeniden denetim gereğini açıklar.
- **Görev aç / rolleri değiştir** — Görev kodu, başlık ve belge yoluyla birlikte yazarı, zorunlu ve isteğe bağlı inceleyenleri kullanıcı seçer, çakışan rolleri ve çekirdek işlerde aile kuralını form açıklar.
- **Karar bekleyenler** — Eksik raporları ve sonucu gösterir, kullanıcı gerekçesiyle “Görevi kapat” veya “Yazara yeni tur aç” seçer ve kullanılamayan seçeneğin nedenini görür.
- **Ajanı denetle / İncelemeyi sürdür** — Kullanıcı yazma engelini sınar veya durmuş incelemeyi aynı sürümden sürdürür ve sonucu sayfada izler.
- **Olmasın** — Yazma engelini aşma, zorla kilit açma ve otomatik birleştirme düğmeleri koymayalım, yanlış tıklama korumaları kaldırmasın veya çalışmayı yayımlamasın.

## 2. Kullanıcı yerine kim onay verebilir?

127.0.0.1, Host/Origin kontrolü, tarayıcı belirteci ve KOMMUNAI_SPAWNED insanı kanıtlamaz.
Yerel kabuk da sayfayı okuyup istek gönderebilir. Dosyaya konan sır da okunabilir.
Panelin POST isteği yalnız işlem önerisi oluştursun. Tarayıcıdan veya MCP’den “onaylandı” kabul edilmesin.
Bugünkü §1 uyarınca yetkili işlemlerde ayrı kullanıcı konsolundaki 120 saniyelik kod korunur.
Kodu kaldırmak için önce §1, §3.2 ve §3.12 değişikliği onaylanmalı.
Önerim, panelin kendi Windows penceresinde her işlem için [Windows Hello doğrulaması](https://learn.microsoft.com/en-us/windows/win32/api/userconsentverifierinterop/nf-userconsentverifierinterop-iuserconsentverifierinterop-requestverificationforwindowasync) istemesi.
Pencere projeyi, işlemi, hedefi, turu, sürümü, eski ve yeni değerleri gösterir. Beklenmeyen istek reddedilir.
Panel yalnız kendi başlattığı doğrulamanın olumlu sonucunu bu tek istekte kullanır. İptal, hata veya 120 saniye aşımında işlem yapılmaz.
Beklerken veritabanı kilitlenmez. Çekirdek yazmadan önce durumu yeniden denetler, değişmişse yeni onay ister ve kararı gerekçesiyle kaydeder.
Bu, salt HTTP erişimiyle onayı engeller. Aynı Windows hesabında sürece veya veritabanına müdahaleyi önlemez. Güçlü ayrım için ajanlara ayrı, kısıtlı hesap gerekir.

## 3. Uzun işler

Onaydan sonra panel ayrı süreçte seçilen ajan için check veya hazır tur için review başlatıp hemen iş numarası döndürür.
Normal incelemeyi yazar MCP ile başlatır. Panel ve MCP aynı başlatma kilidini kullanır, çift tıklama mevcut işi gösterir.
Sayfa beş saniyede bir iş durumunu okur. Yeniden açılınca çalışan işi bulur, bekleme süresini, hatayı ve sonraki adımı gösterir.
check sonucunda bağlantı, rapor biçimi ve yazma engeli ayrı gösterilir. Kanıt yoksa “Güvenli” yazılmaz.
review sırasında yalnız atamalar görünür. Tur kapanınca raporlar açılır. 15 saniye canlı süreç görülmezse aynı tur ve sürüm için yeniden başlatma sunulur.

## 4. Bugünkü üç kusur

- `src/kommunai/panel.py:666-682` — Karar vermek için komut kopyalamak gerekiyor ve hazır İngilizce gerekçe kullanıcının gerçek kararını yansıtmayabilir.
- `src/kommunai/panel.html:1970-1984` — Model ve izin yalnız gösteriliyor, kullanıcı eksik ayarı aynı yerde düzeltemiyor.
- `src/kommunai/panel.py:501-504` — “İnceliyor” süresine sırada bekleme de katılıyor, ajan olduğundan yavaş görünüyor.

## 5. Gerekli kurallar

Sade Türkçe form tasarımı, alan yanında hata, klavye ve görünür odak, renksiz de anlaşılır durumlar gerekli.
Yetki sınırları, güvenilmeyen raporları düz metin gösterme, eski onay ve eşzamanlı başlatma testleri gerekli.
Marka çalışması, animasyon, çok kullanıcılı yönetim ve yeni arayüz kütüphanesi gereksiz.
