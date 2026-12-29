# Panel düğmeleri (I19 arka taraf, I20 ekran)

Kullanıcı kararı modellere bıraktı (28.12.2026). Öneriler: `tasks/I19-proposals/`. Antigravity'nin önerisi teknik nedenle gelmedi.

## Kapsam

1. **Karar ver:** görevi kapat veya gerekçeyle düzeltmeye geri gönder.
2. **Ajan ayarla:** model, yerel/bulut, gerekçe.
3. **İzinler:** hangi ajanlar çalışabilir, yalnız yerel model kuralı.
4. **Denetle:** bir ajanın yazma engelini sına.
5. **Duran incelemeyi sürdür.**
6. **Ekibi hazırla:** izin, model ve denetim tek onayla (kullanıcı kararı, 29.12.2026). Karar kutusunda ekip hazır değilken görünür; panel kurulmamış projede açılınca aynı pencere çıkar.

Olmayacak: yeni görev formu (ajan MCP ile açar), tek başına zorla kilit açma (yalnız `reassign` ile, pencerede yazılarak), yazma engeli istisnası, otomatik onay, `setup` dışında toplu onay, silme, birleştirme, uzak erişim.

## Onay

Panel düğmesi yalnız istektir. Yerel kabuğu olan bir ajan da istek gönderebilir; bu yüzden her işlemde ayrı bir Windows penceresi işlemi, projeyi ve değerleri gösterir ve "Evet" bekler. Varsayılan düğme "Hayır"dır, 120 saniyede yanıt yoksa işlem yapılmaz. Pencere HTTP ile yanıtlanamaz. Aynı anda tek pencere açılır. Kalan sınır: aynı Windows hesabında ekranı kullanabilen bir ajan pencereye de basabilir; konsol kodunda da durum aynıdır.

`KOMMUNAI_SPAWNED=1` iken panel açılmaz.

## Uç nokta

`POST /api/action`, gövde JSON (en çok 16 KB), başlıklar `Content-Type: application/json` ve `X-KommunAI: 1`; `Origin` panelin adresi olmalıdır. Yanıt pencere yanıtlanınca gelir (en çok yaklaşık 2 dakika).

| `action` | Diğer alanlar |
|---|---|
| `close`, `reopen` | `task_id`, `round` (sayı), `reason` |
| `configure` | `agent_id`, `model`, `locality` (`cloud`/`local`), `reason` |
| `allow` | `agents` (izinli olacakların tam listesi), `require_local` (true/false) |
| `check` | `agent_id` |
| `resume_review` | `task_id`, `round` |
| `reassign` | `task_id`, `round`, `writer_id`, `reason`; yeni yazar inceleyenlerden çıkar, açık kilit kalkar |
| `setup` | yok; ajanları ve modelleri sunucu belirler, pencere hepsini gösterir |

Her istekte `lang`: `tr` veya `en` (pencerenin dili). Metin alanları tek satır ve en çok 300 karakterdir; pencerede tam gösterilemeyen değer reddedilir. Onaylanan durum yazma işleminin içinde yeniden karşılaştırılır.

Yanıt: `{"ok": bool, "code": "...", "error": "..."|null}`. Kodlar: çekirdeğin `EXIT_*` kodları ve `DECLINED` (Hayır, süre doldu), `BUSY` (başka pencere açık), `CHANGED` (pencere açıkken durum değişti), `BAD_REQUEST`. `check` ve `resume_review` işi başlatınca döner; sonuç `/api/state` içinde görünür.

## `/api/state` ekleri

- `pending_decisions[]` (görev kararları): `can_close`, `can_reopen` (bool). `commands` kalır.
- `pending_decisions[]` içinde `kind: "setup"`: `agents` hazır olmayan izinli ajanlar (boşsa hiçbir ajan izinli değil). Denetim sürerken görünmez.
- `tasks[].review_process`: tur `REVIEWING` ise `running` veya `stopped`, değilse `null`. `tasks[].review_error`: durma nedeninin `EXIT_*` kodu veya `null`; tur kapanmadan günlük metni gösterilmez.
- `agents[].check_running` (bool), `agents[].check_error` (son başarısız denetimin açıklaması veya `null`).

- `agents[].models`: programın kendi model listesi (`name`, `label`, `locality`); `agents[].usage`: ayarlı modeli ilgilendiren sınırlar (`window_minutes`, `used_percent`, `resets_at`) veya `null`; `agents[].usage_state`: `loading`, `ok`, `failed`, `not_offered`, `unmatched`, `local_only`.

## Model listesi ve kullanım (I23)

Kaynak her programın kendi sorgusudur; model çalıştırılmaz, giriş dosyası okunmaz:

| Ajan | Kaynak |
|---|---|
| `claude` | `claude -p` denetim iletileri: `initialize`, `get_usage` |
| `codex` | `codex app-server`: `model/list`, `account/rateLimits/read` |
| `agy` | `agy models`, `agy usage --json` |
| `dsh` | yerel Ollama listesi ve `ollama.com/api/tags` (kullanım bilgisi verilmez) |

Panel açıkken en çok beş dakikada bir, arka planda ve en çok ikisi aynı anda sorulur; yalnız yerel kuralı kalkınca bir kez hemen sorulur. Sorgu başarısızsa eski yüzde gösterilmez. Sıfırlanma zamanı geçmiş veya on dakikadan eski yüzde de gösterilmez. "Yalnız yerel" projede yalnız yerel Ollama sorulur. Listede olmayan ad elle yazılabilir. Seçim yine Windows penceresinde onaylanır.

## Ekran kuralları

- Formlar sayfanın içinde açılır, tarayıcı `alert`/`confirm` ve modal yok. Beş saniyelik yenileme yazılan metni, odağı veya açık formu silmez.
- Her düğme eylemini söyler. Basınca düğme kilitlenir ve "Windows penceresinde onay bekleniyor" yazar; sonuç aynı yerde `role="status"`, hata alanın yanında `role="alert"` olarak görünür.
- Hata sade dille ne olduğunu ve ne yapılacağını söyler; çekirdeğin İngilizce metni "Teknik ayrıntı" altında kalır.
- Klavye ile tam kullanım, görünür odak, en az 32 piksel yükseklik, etiketli alanlar, renk olmadan da anlaşılan durum. 390 piksel genişlikte yatay kaydırma yok.
- Görünüm eğlenceli ve bol çizimlidir (kullanıcı kararı, 28.12.2026): üstte atölye masası, her ajanın kendi karakteri, önünde duran iş paketleri, kullanıcının posta kutusu. Çizim her zaman gerçek durumu gösterir ve aynı bilgi yazıyla da vardır.
- Hareket azdır, Windows'ta animasyon kapalıysa hiç yoktur. Çizimler sayfanın içindedir, dışarıdan resim veya yazı tipi yüklenmez.
- "İşin yolculuğu" uzamaz: her tur, inceleyen ve bulgu tek satırdır, tıklayınca açılır. Yalnız son tur açık gelir; beşten eski turlar "Önceki N tur" altında toplanır. Açılan satır, yeni tur gelse de açık kalır.
- Çalışan incelemenin süresi "incelemeye verileli 5 dk" diye yazılır, "inceliyor, 5 dk" diye değil.
