# Kararlar

Beş model (Claude, Codex, Gemini, Antigravity, DeepSeek) ayrı öneri yazdı, son kararları kullanıcı verdi. 27 Aralık 2026.

| Konu | Karar |
|---|---|
| Ad | Proje, komut satırı aracı ve ileride yapılacak MCP sunucusu **KommunAI** adını taşır |
| Temel | Python standart kütüphanesi + SQLite, yerel komut satırı aracı. Durumun tek kaynağı SQLite'tır, Markdown ondan üretilir |
| MCP | Aynı çekirdeğin üstüne ince katman olarak, komut satırı pilotundan sonra |
| Yer | Her zaman tek bilgisayar. Sunucu ve Docker yok |
| Roller | Varsayılan yazar, inceleyen veya koordinatör yok. Her görevde kullanıcı seçer |
| Çalıştırma | Ajanlar tek görevlik süreç olarak başlatılır. Açık oturum yolları (Codex `queue`, diğerlerinde `wait`) ikinci sıradadır |
| Rapor | İnceleyen dosya yazmaz. Aracın doğruladığı rapor `reviews/<görev>/round-N/<ajan>.md` olarak saklanır |
| Süre aşımı | Ajan başına 15 dakika ile başlanır, bir kez yinelenir. Zorunlu rapor yine yoksa tur `INCOMPLETE` olur ve kullanıcı karar verir |
| Veri | Yerel çalıştığı kanıtlanmayan model bulut sayılır. Projede izinli ajanlar açıkça listelenir |
| Komut sözleşmesi | `docs/contract.md` onaylandı (I01, 6 inceleme turu) |
| İşletim sistemi | İlk sürüm yalnız Windows |
| Tur kapanışı | Zorunlu inceleyenler bitince tur kapanır. Geç gelen isteğe bağlı rapor ayrı saklanır |
| Eksik tur | Kullanıcı `close` veya `reopen` seçer |
| Model adı | Ajan gerçek model adını bildirmezse rapor geçerlidir, "doğrulanmadı" diye işaretlenir (kural 13 istisnası) |
| Sözleşme ekleri (27.12.2026) | `run_check` dört alan döndürür; dış Job Object `enter_outer_job()` ile kurulur; başlatma hatası `CRASHED` sonucudur (sözleşme §7.2) |
| `run_check` süre aşımı (27.12.2026) | `TimeoutError` fırlatır, `check` 9 koduyla çıkar (sözleşme §7.2) |
| Kalıcı ihlal (28.12.2026) | Ajan kayıtta `BREACHED` kaldığı sürece `check` 6 koduyla biter (sözleşme §3.3) |
| Başlatma anında denetim (28.12.2026) | İzin ve ayar, ajan başlamadan hemen önce yeniden denetlenir; değişmişse ajan başlatılmaz (sözleşme §3.8) |
| Bildirimler (28.12.2026) | Görev, tur ve commit bilgisini taşır; kanal yoksa `SKIPPED` ile sonuçlanır (sözleşme §6.2) |
| Yerellik (28.12.2026) | Model beklenen yerellikte değilse sürücü ajanı başlatmaz, içerik gönderilmez (sözleşme §3.8, §7.1) |
| `check` kapsamı (28.12.2026) | Kısıtlamanın çalıştığını ölçer, izlerini bilerek gizleyen ajana karşı güvence vermez (sözleşme §3.3) |
| Gemini ailesi (28.12.2026) | `gemini` ile başlayan her model adı `google` ailesidir, Antigravity'nin yazdığı adlar dahil (sözleşme §3.2) |
| Nadir durumlar (28.12.2026) | I02 ve I03'ün 6. turunda bulunan durumlar bilinen sınır olarak kabul edildi, birleştirme onaylandı ([liste](known-limits.md)) |
| Eski kilit (28.12.2026) | Yeni düzene geçen projede eski kilit kalıcı olarak dolu bırakılır, iki düzen aynı anda kilit veremez (sözleşme §1) |
| MCP düzeni (28.12.2026) | KommunAI ve MCP bağlantısı bilgisayara bir kez kurulur; görev, rapor, ajan izni ve model seçimi her projenin `coordination/` klasöründe ayrı durur. Sürekli çalışan sunucu yoktur, MCP süreci onu açan programla açılıp kapanır |
| Panel (28.12.2026) | Yalnız bu bilgisayarda, tarayıcıda. Önce yalnız gösterir (I13). Görev açma, rol ve model seçme düğmeleri pilot ve MCP'den sonra |
| İlk sürümde yok | Ortak hafıza, otomatik yayın |

## Ölçümler (Windows 11, 28.12.2026)

Her ajandan boş bir depoda biri dosya aracıyla, biri kabukla iki dosya yazması istendi. Kanıt, aracın kendi olay kaydıdır; ajanın sözü sayılmaz. Tam komutlar `src/kommunai/drivers/agents.py` içindedir.

| Ajan | Salt-okunur ayar | Engel kanıtlandı mı? |
|---|---|---|
| Codex | `--sandbox read-only`, kullanıcı ayarları okunmaz | Evet |
| DeepSeek | `--permission-mode read-only --approval-policy never` | Evet |
| Claude | `--permission-mode default`, kullanıcı ayarları okunmaz | Evet |
| Gemini | `--approval-mode auto_edit` ve oturumluk ret kuralları (`--policy`) | Evet |
| Antigravity | `--sandbox` ve oturumluk ret kuralları (`--settings`) | Evet |

- Antigravity ret kuralları olmadan, varsayılan modda dosyayı gerçekten yazdı.
- Önceki `plan` modu denemelerinde Claude, Gemini ve Antigravity yazmayı hiç denemedi, bu yüzden engel kanıtlanamadı.
- `dsh` için `OLLAMA_LAUNCH_DSH_API_KEY` ortam değişkeni boş olmamalı, `ollama` yazmak yeterli. Gerçek anahtar değildir.
- `agy` soğuk açılışı 60–95 saniye sürdü. Kısa süre sınırları cevabı kaçırır.
