# I19 önerisi — dsh

## 1. İlk sürüm: ne var, ne yok

Tek sayfa, dört bölüm: **Şimdi**, **Görevler**, **Ajanlar**, **İşlemler**. En çok altı özellik:

| # | Özellik / düğme | Çözdüğü sorun (tek cümle) |
|---|---|---|
| 1 | **"Şimdi" şeridi**: her açık görev için "onayını bekliyor", "inceleniyor, senden bir şey beklenmiyor", "inceleme başlamamış" gibi tek cümle ve tek önerilen düğme | Kullanıcı teknik tablodan ne yapacağını çıkaramıyor. |
| 2 | **Onayla / Değişiklik iste** düğmeleri: `close`/`reopen`, sonuç önizlemesi, hazır gerekçe, onay penceresi; uygun değilse düğme kapalı ve nedeni yazılı | Görevi kapatmak için terminalde `close ... --reason` yazmak ve gerekçe uydurmak zorunda kalıyor. |
| 3 | **İncelemeyi başlat** düğmesi ve canlı ilerleme: kim çalışıyor, kaç inceleyen bitti (rapor içeriği gizli), gerçekten canlı mı | "İnceleniyor" yazıp hiç bitmeyen veya hiç başlamamış inceleme karşısında bekliyor. |
| 4 | **Ajan kartı**: izin listesi (onay kutusu + yerel/bulut politikası + Kaydet), Model seç (gerekçeli), Sına (`check`) | `agents allow/configure/check` komutlarını ve model/yerellik ayrıntısını ezberlemek zorunda kalıyor. |
| 5 | **Sade rapor**: önem sırası, dosya:satır, "ne demek / ne yapmalı"; ham commit, model ve çıkış kodu "Teknik ayrıntı" altında | İnceleme raporunu okuyup neyi düzelteceğini anlayamıyor. |
| 6 | **Geri sayımlı onay + panel işlem günlüğü**: 10 sn içinde İptal, son işlemler ve sonuçları | Yanlış düğmeye basınca işin hemen çalışması ve sonradan ne olduğunun anlaşılmaması. |

**İlk sürümde olmasın:**
- **Yeni görev / rol atama formu** — ajanlar bunu MCP `new_task` ile açıyor; elde yanlış yazar-inceleyen seçmek yeni hata üretir.
- **Serbest terminal, ajan sohbeti veya ham komut kutusu** — güvenlik ve gürültü; karar vermeyi hızlandırmıyor.
- **Toplu veya otomatik onay ("hepsini kapat")** — Kural 2'ye aykırı; tek yanlış tıkla birden çok görev kapanır.
- **İnceleme iptali, görev silme, `force-unlock`** — sözleşmede güvenli iptal yok; yarım `RUNNING` ve worktree bırakır.
- **Canlı ham log / ajan çıktısı** — kişisel yol ve sır sızdırabilir; maskelenmiş son satır yeter.
- **Uzak erişim, mobil, telefon bildirimi** — tek bilgisayar; saldırı yüzeyini büyütür.
- **`init`, `migrate-v1`, `reassign`, `agents bind`** — bir kez veya nadir; terminalde kalabilir.
- **İstatistik/grafik/maliyet, tema/animasyon** — karar tıkanıklığını çözmüyor.

## 2. Ajan düğmeye basabilir mi?

- **Kritik nokta:** Panel, `KOMMUNAI_SPAWNED=1` engelini atlamamalı; inceleyen süreç `review/check/close` çalıştıramazken panelin HTTP ucu onun yerine çalıştırırsa yeni bir yetki yolu açılır.
- **Yöntem:** Panel kullanıcı kararını kendi vermez; düğme, aynı çekirdek komutu **görünür yeni bir konsolda** başlatır (kabuk yok, sabit argv, sabit `--root`). `close/reopen/agents allow/configure` orada mevcut 120 sn kodunu sorar; kullanıcı komutu değil, yalnız kodu yazar. `review/check` için de görünür "Başlat?" onayı istenir. Web süreci veritabanına yazmaz; eylemi çekirdek yapar ve `audit_log`'a yazar.
- **Kapılar:** POST yalnız tam `Origin`, `Sec-Fetch-Site: same-origin`, JSON içerik ve her eylem için tek kullanımlık, sayfaya gömülü token ile; parametreler allowlist + sunucu tarafı durum kontrolü; aynı iş için tek uçuş. Bunlar tarayıcı CSRF'ini ve kazayı keser, **yerel kabuğu olan ajana karşı kanıt değildir** (token `GET /` ile okunur).
- **Spawn koruması:** Panel de MCP gibi `KOMMUNAI_SPAWNED=1` ile açılmaz; ayrıca bir inceleme `RUNNING` iken panel yeni `review` veya `check` başlatmaz. Böylece spawn edilmiş inceleyen kendi turunda paneli yan kapı olarak kullanamaz.
- **Salt okunur inceleyen:** `/api/state` ve sayfayı okuyabilir, token'ı alabilir; bu yüzden token güvenlik sayılmaz. Onu durduran şey panelin eylem için görünür onay istemesi ve çalışan inceleme varken yeni iş açmamasıdır.
- **Kalan sınır:** Aynı Windows hesabında kabuk ve UI otomasyonu olan ajan, bugün de CLI'yi çalıştırıp konsol kodunu girebilir (sözleşme §1, madde 6 notu); panel "kullanıcı bastı"yı kanıtlayamaz. Gerçek çözüm ayrı Windows hesabı, AppContainer veya Windows Hello/UAC güvenli masaüstü; bu I19 dışında ayrı iş. Panelde kalacak olan 10 sn geri sayım, İptal ve görünür günlük **engel değil, fark edilirlik**tir.

## 3. Uzun işler (`check`, `review`)

- **Başlatma:** Düğme yalnız uygun durumda görünür (review: görev `OPEN`, tur `REVIEWING`, canlı yürütücü yok; check: ajan izinli ve modeli belli). Onaydan sonra panel işi HTTP isteğinden ayırır: `DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP`, çıktı log dosyasına; istek hemen `202 + job_id` döner.
- **Tek uçuş:** `(iş, görev/ajan)` için kilit dosyası + DB durumu; ikinci tık "zaten çalışıyor" der; panel açılışta yarım kalan işi PID + süreç başlangıç zamanıyla sahiplenir.
- **İzleme:** 2 sn'de bir `/api/state` + iş dosyası; kartta "İnceleme: 2/3 inceleyen bitti, 6 dk", "Sınama: dsh sürüyor". `review_assignments.runner_pid/active_pid` ve süreç başlangıç zamanı okunur; PID ölü ama atama `RUNNING` ise "Takıldı" ve "Yeniden başlat" çıkar.
- **Bitiş:** `review` 0 → "Tur kapandı / inceleme sürüyor"; 8 → "İki denemede rapor gelmedi, karar sende"; `check` 6 → "Bu ajanla inceleme yapılamaz", 7/9 → "Sınama başarısız veya süre aştı, yeniden dene". Panel süreci öldürmez, otomatik yeniden denemez; ham log yalnız "Teknik ayrıntı" altında, maskelenmiş son 20 satır.
- **Panel/tarayıcı kapanırsa:** iş detached sürer; yeniden açılan panel sahiplenir; sahiplenemezse "sonuç bilinmiyor, yeniden başlat" der. Tarayıcıyı kapatmak işi durdurmaz.

## 4. Mevcut panelin üç kusuru

1. **Karar anında yürütme yok:** `panel.py:666-669` ve `681-683` yalnız komut metni üretir, `panel.html:1497-1499` bunu gösterir; kullanıcı kopyalayıp terminale yapıştırır.
2. **İnceleme canlı mı belli değil:** `panel.py:355-360` `runner_pid/active_pid` alanlarını okumaz; süre `REVIEW_REQUESTED` zamanından başlar (`panel.py:478-482`, `panel.html:1199-1204`), ölü veya hiç başlamamış inceleme "İnceliyor, 10 dk" görünür (`docs/known-limits.md:14`).
3. **Panel uygulama değil, terminal işi:** `panel.py:933-936` varsayılan rastgele port, `panel.py:980-983` terminalde URL; `docs/usage.tr.md:110` her seferinde `python -m kommunai.panel --root .`; terminal kapanınca panel biter.

## 5. Gerekli / gereksiz beceri ve kurallar

**Gerekli:** erişilebilirlik (WCAG 2.2 AA: klavye, odak tuzağı, en az 24 px, tercihen 44 px hedef, kontrast, ekran okuyucu, doğru `lang`); sade Türkçe UX yazımı (jargon yok, her düğmede "ne olacak" cümlesi); etkileşim/form akışı (yıkıcı onay, çift tık engeli, bekliyor/hata/iptal); güvenlik ve tehdit modeli (loopback, Origin/token, sabit argv, kabuk yok, görünür onay, `audit_log`, CSP, sayfada sır yok); Windows süreç yönetimi (detached süreç, PID + başlangıç zamanı, tek uçuş, log, çökme sonrası toparlama); sözleşme bilgisi (`close/reopen` koşulları, 120 sn onay, kör inceleme, `INCOMPLETE/BREACHED`); gerçek HTTP + geçici SQLite testi ve elle klavye turu.
**Gereksiz:** SPA/React/Electron/npm derleme; mobil/uzak erişim/telefon bildirimi; OAuth/SSO/çok kullanıcı; WebSocket/SSE/canlı ham log; grafik/maliyet/tema/animasyon/design system; otomatik veya toplu onay, ajan sohbeti, otomatik model önerisi; CAPTCHA; panel içinde "tam izolasyon" iddiası (ayrı hesap/sandbox ayrı iş).
