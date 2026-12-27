---
task_id: I01
round: 1
agent: claude
model: claude-opus-5-6
provider: anthropic
locality: cloud
commit: 520fc53cf1fba532b41df9a80b946e5b79e51c2d
tree: 2dc40477e1ca78c10ab140371f85165ece0dece0
duration_ms: 110000
exit_code: bilinmiyor (etkileşimli oturum)
termination_reason: COMPLETED
verdict: FINDINGS
---

## Özet

Sözleşme kapsamlı ve temeli sağlam: tek işlemli teslim, outbox, geç rapor kuralları ve modül ayrımı doğru yönde. **Bu haliyle onaya hazır değil.** 8 yüksek, 9 orta, 4 düşük bulgu var. Yüksek olanlar ya görevi çıkışsız bırakıyor ya da iki yazarın aynı maddeyi farklı uygulamasına yol açıyor.

Codex'in raporunu okumadım. Satır numaraları `docs/contract.md` içindir. "Denendi" yazanlar boş geçici klasörde çalıştırıldı, diğerleri metin incelemesidir.

## Bitti maddeleri

| Madde | Durum |
|---|---|
| Komutlar, girdiler, çıktılar, çıkış kodları | Kısmen: Y1, O6 |
| Tablolar, durumlar, geçişler | Kısmen: Y1, Y2, Y3 |
| Modül sınırları, paralel başlangıç | I10 başlayabilir ama Y5'i bekleyen kısmı var. I12 için Y6, I02 ve I04 için Y1–Y4 çözülmeli |
| Rapor başlığı kesin | Alanlar kesin, doldurma ve doğrulama yolu değil: Y5, O1 |
| Aynı anda iki rapor, çökme, geç rapor | Zorunlu raporlar için iyi; isteğe bağlılar ve çökme için eksik: Y2, Y4, Y6 |
| Kullanıcı onayı | Bekliyor |

## Bulgular

### Yüksek

**Y1. Kullanıcı kararı bekleyen görevden çıkış yok.** Satır 311–313, 318.
`INCOMPLETE` olunca `turn_role=USER`, `turn_owner=NULL` oluyor. Yeni tur açacak, eksikle devam edecek veya inceleyeni değiştirecek komut yok. `close` satır 313'te geçiyor ama 3. bölümde tanımlı değil. `pass`, sıra yazarda olmadığı için reddedilir (satır 139). Görev kilitli kalır, Kural 15 uygulanamaz.
*Öneri:* Kullanıcı komutları tanımlansın: `close`, `reopen`, `accept-incomplete`, `reassign`. Her biri için izinli başlangıç durumu ve çıkış kodu yazılsın.

**Y2. İsteğe bağlı inceleyen varken turun ne zaman kapandığı çelişkili.** Satır 160 ve 317'ye karşı 375.
160 ve 317 yalnız zorunluları şart koşuyor; 375 isteğe bağlıların bitmesine de bakıyor ve "veya" ile iki okuma bırakıyor. Bekleniyorsa ikinci sorun: kapanış yalnız rapor *teslimiyle* tetikleniyor. Son kalan isteğe bağlı ajan süre aşımına uğrarsa teslim olmaz ve tur `REVIEWING`'de kalabilir.
*Öneri:* Tek kural seçilsin. Önerim: isteğe bağlılar da bitene (`ACCEPTED` veya `FAILED`) kadar beklenir, süreleri zaten sınırlı. Kapanış kontrolü hem teslimde hem her `FAILED` geçişinde aynı işlem içinde çalışır.

**Y3. İkinci turun nasıl açıldığı tanımsız.** Satır 133–134, 141, 317, 319.
`REVIEWED` tur `REVIEWING`'e dönemez, ama `pass` "aktif turu `REVIEWING` yapar" diyor. Yeni `rounds` satırının ve `current_round + 1` artışının hangi adımda olduğu yok. `--expected-round N` eski turu mu yenisini mi gösteriyor, belli değil. İlk biçimde bu seçenek isteğe bağlı: tur kapandıktan sonra tekrarlanan eski bir `pass`, sıra yine yazarda olduğu için aynı commit'le yeni tur açar.
*Öneri:* `--expected-round` zorunlu olsun ve komut verildiği andaki `current_round` anlamına gelsin. Tur artışı işlem adımı olarak yazılsın. Son incelenen commit aynıysa `EXIT_CONFLICT`.

**Y4. Aynı anda iki `review` için koruma yok.** Satır 153–155, 34–35, 389.
Yalnız ölü `RUNNING` kayıtları ele alınıyor. `PENDING` atamanın atomik sahiplenilmesi yazılmamış, iki `review` aynı ajanı iki kez başlatabilir. Ayrıca çalışma kopyası göreve değil ajana ait: iki görev aynı anda incelenirse biri diğerinin `review-<agent>` klasörünü başka commit'e geçirir.
*Öneri:* `UPDATE ... SET state='RUNNING' WHERE state='PENDING'` ve etkilenen satır sayısı kontrolü. Çalışma kopyası için kiralama kaydı veya görev + ajan bazında klasör.

**Y5. Yanlış commit denetimi kendi kendini doğruluyor.** Satır 325, 351, 483–495.
Başlığı sürücü, istekte verilen `commit_sha` ile dolduruyor; doğrulayıcı da aynı değerle karşılaştırıyor. Hep eşleşir, ajanın gerçekte neyi incelediğini göstermez.
*Denendi:* Ajan çalışma kopyasında commit atarsa `git status --porcelain` boş dönüyor, `HEAD` ise değişmiş oluyor. `.gitignore`'daki dosyaya yazma da görünmüyor. Yani `worktree_clean` da bunu yakalamaz.
*Öneri:* Sürücü çalışma öncesi ve sonrası `HEAD` ile ağacı ölçsün, `DriverOutput` bunları taşısın, `git status --porcelain --ignored` kullanılsın. Başlığı kimin ürettiği tek cümleyle kesinleşsin.

**Y6. Çökme kurtarma, süreç arayüzüyle yapılamıyor.** Satır 262, 389, 425–444.
Kurtarma `active_pid`'e dayanıyor, ama `run_process` bitene kadar bekliyor ve PID'yi hiçbir yerde vermiyor. Çekirdek PID'yi kaydedemez. Ek olarak: Windows PID'leri yeniden kullanır; ana süreç ölüp ajan yaşarsa kayıt sonsuza dek "çalışıyor" görünür ve çıktısını toplayan kalmaz.
*Öneri:* `on_start(pid, process_start_time)` geri çağrısı eklensin. PID ile birlikte başlangıç zamanı ve çalıştıran sürecin kimliği saklansın. Ana süreç öldüğünde ajan ağacının da kapanması I12'nin şartı olsun. `CANCELLED` için iptal girdisi tanımlansın.

**Y7. İncelenmemiş commit kullanıcı onayına sunulabiliyor.** Satır 135–142.
`pass --to-user`, turun `REVIEWED` olmasını veya commit'in incelenen commit'le aynı olmasını istemiyor. Yazar 1. turda incelemeyi atlayabilir ya da temiz incelemeden sonra değişmiş bir commit sunabilir. Kural 2'ye aykırı.
*Öneri:* Yalnız `REVIEWED` turdan ve `commit_sha == rounds.commit_sha` ise kabul edilsin.

**Y8. Eski projede kullanıcı dosyaları ezilebilir ve eski kilit engellenmiyor.** Satır 26, 28–29, 68–71, 106.
v1'de `coordination/tasks/*.md` asıl kayıttır, v2 aynı klasöre üretilmiş görünüm yazıyor. `new` yalnız veritabanına baktığı için aynı adlı v1 görevinin üzerine yazar. `init` de doldurulmuş `RULES.md` için "varsa dokunma" demiyor.
*Denendi:* `v2.marker` varken v1 `pair.sh lock` yine `LOCK_OK` verdi, çünkü v1 bu dosyayı tanımıyor. I06'nın "iki kilit birlikte dağıtılamaz" şartı işaretçiyle sağlanmıyor.
*Öneri:* Var olan hiçbir dosyanın üzerine yazılmasın, aynı adda dosya varsa `EXIT_CONFLICT`. `init`, v1 kurulumunu görünce dursun ve açık bir geçiş adımı istesin; bu adım `coordination/pair.sh` dosyasını yeni araca yönlendiren sürümle değiştirsin.

### Orta

**O1. `model` alanı Codex, Antigravity ve DeepSeek raporlarını toptan reddettirebilir.** Satır 279, 352, 490.
*Denendi:* Önceki ölçümün JSON çıktılarında model adı yalnız Claude ve Gemini'de vardı; `codex exec --json`, `agy --output-format json` ve `dsh --json` çıktısında yoktu. `unknown` da yasak. Ayrıca modelsiz bir süre aşımı kaydı `NOT NULL` kısıtına takılıyor, yani başarısız deneme saklanamıyor.
*Öneri:* `model` + `model_source` (`reported` veya `requested`) alanları; reddedilen denemelerde boş değere izin.

**O2. Kör inceleme korunmuyor.** Satır 155, 380.
Görünümler her teslimden sonra yazılıyor, yani ilk rapor tur sürerken diskte. İnceleyen, proje içindeki çalışma kopyasından üst klasörü okuyabilir.
*Öneri:* Rapor görünümleri yalnız tur kapanınca üretilsin.

**O3. Yazma engeli sonucu hiçbir şeyi etkilemiyor.** Satır 94–96, 148–162.
`check`, `UNVERIFIED` için de `0` döndürüyor ve `review` bu alana bakmıyor. Kararlara göre engeli kanıtlanmayan sürücü gerçek projeye alınmamalı.
*Öneri:* `review` böyle ajanı `EXIT_PERMISSION_DENIED` ile reddetsin. Kullanıcı istisnası olacaksa açık ve kayıtlı olsun.

**O4. Bildirim iki kez gidebilir.** Satır 302, 388, 390.
Codex'e mesaj gidip `SENT` yazılmadan çökülürse yeniden gönderilir. Aynı anda iki `reconcile` de aynı `PENDING` kaydı gönderebilir. "İkinci kez başlatılmaz" sözü dış sistem için verilemez.
*Öneri:* `SENDING` durumu ve atomik sahiplenme; mesajda `notification_id`; garanti "en az bir kez, aynı kimlikle" olarak yazılsın.

**O5. Açık oturumdaki inceleyenin yolu yarım.** Satır 81, 165–168, 223.
İnceleme sırasında `turn_owner` `NULL`, bu yüzden `wait T codex` uyanmaz. Uyansa bile raporu teslim edecek komut yok.
*Öneri:* İlk sürümde inceleme yalnız tek görevlik süreçle yapılır denip `wait` yazar ve kullanıcıyla sınırlansın, ya da `submit` tanımlansın. İlkini öneririm. Yazarın araçla başlatılmadığı da açıkça yazılsın; satır 16'ya göre başlatılan ajan zaten `lock` ve `pass` kullanamaz.

**O6. Kullanıcı yetkisi teknik olarak ayırt edilmiyor.** Satır 123–126, 313.
Açık bir ajan oturumunda `KOMMUNAI_SPAWNED` yoktur, bu yüzden `--force-by-user`, `agents allow` ve `close` çalışır. `--from` da yalnız beyan.
*Öneri:* Bunun işbirliğine dayalı olduğu yazılsın. Kullanıcı komutları etkileşimli terminal onayı istesin ve kim, ne zaman, neden bilgisiyle kaydedilsin.

**O7. Model ailesi sürücüye sabitlenmiş.** Satır 83, 204.
`agy` Claude modellerini, `dsh` Ollama'daki Kimi veya GLM modellerini de çalıştırabilir. O zaman Kural 10 ve 11 yanlış hesaplanır.
*Denendi:* `family='moonshot'` kısıt hatası veriyor.
*Öneri:* Aile, seçilen modelden belirlensin; bilinmeyen aile için `other` olsun ve farklı aile şartını sağlamış sayılmasın.

**O8. İzin listesinin iki kaynağı var.** Satır 15.
"`project.json` veya SQLite" deniyor. Tek doğruluk kaynağı kuralına aykırı.
*Öneri:* Yalnız SQLite.

**O9. Kirli kopya ve süre aşımı doğrulayıcının kodlarında yok.** Satır 157, 353, 463–467.
`validate_review_report` yalnız metin alıyor; `DIRTY_WORKTREE` ve `TIMEOUT` kararını kimin verdiği yazılmamış.
*Öneri:* Karar sırası (süreç, çalışma kopyası, rapor) ve sorumlu modül tabloyla yazılsın.

### Düşük

**D1.** Aynı atama için iki `ACCEPTED` kayda şema izin veriyor (*denendi*). Öneri: `disposition='ACCEPTED'` için kısmi benzersiz indeks.
**D2.** v1 kilidi varken satır 48 kod 3, satır 68 kod 5 diyor.
**D3.** `status` salt-okunur deniyor (175), ama 387 `status --reconcile` yazıyor; bu seçenek kullanımda yok.
**D4.** Metin bozulmuş: 311–318'de `$ightarrow$`, 5–6 ve 358–359'da kod içinde gerçek satır sonu.

## Denenmeyenler

- Kod olmadığı için eşzamanlılık davranışı çalıştırılmadı; Y2–Y4 metinden çıkarıldı.
- PID'nin yeniden kullanılması ve ana süreç ölünce ajanın yaşaması bu bilgisayarda denenmedi.
- `codex`, `agy` ve `dsh`'nin model adını başka bir seçenekle verip vermediği araştırılmadı.

## Sonuç

Yazara dönmeli. Y1–Y8 çözülmeden kullanıcı onayına sunulmasını önermiyorum. O1, O3 ve O9 da I03, I10 ve I12'yi doğrudan etkilediği için aynı turda ele alınmalı.
