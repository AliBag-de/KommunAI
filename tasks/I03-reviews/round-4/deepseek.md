# I03 Round 4 Review — deepseek

- **Ajan:** deepseek
- **Gerçek model:** deepseek-v4.1-flash:cloud (harness bildirimi)
- **Sağlayıcı:** DeepSeek
- **Bulut/yerel:** bulut (`:cloud`)
- **Commit:** 08ee6fc99bad11c4d3fd364308f1125faa071bee
- **Ağaç:** 0f6f2d58318422a455d1737aa76cdd5c98035666
- **Süre:** bilinmiyor (oturum süresi ölçülmedi); tam test koşuları 168,5 sn ve 117,2 sn
- **Çıkış kodu:** 0 (inceleme ve PoC komutları); test komutu 1 (birinci koşu) ve 0 (ikinci koşu)
- **Bitiş nedeni:** COMPLETED
- **İnceleme:** I03, 4. tur, yazar Claude

verdict: FINDINGS

## İncelenenler

`RULES.md`, `tasks/I03.md` (Round 4 ve önceki turlar), `docs/contract.md` (1.5, 3.3, 3.8, 5, 7; dosyanın tamamı), `tasks/I03-reviews/round-3/codex.md`, `tasks/I03-reviews/round-3/deepseek.md`, `src/kommunai/drivers/__init__.py`, `src/kommunai/drivers/base.py`, `src/kommunai/drivers/agents.py`, `tests/test_drivers.py`; bağlam için `src/kommunai/process.py` (süreç sonlandırma/ölçüm), `src/kommunai/reports.py`, `src/kommunai/types.py` ve `docs/decisions.md`.

Başka bir 4. tur raporu aranmadı ve okunmadı. Yalnız 3. turun iki raporu okundu.

## Round 3 bulgularının durumu

- **Codex HIGH (tırnak içi/boşluklu hedef):** Kapandı. `probe_target` artık yakalanan yolu kırpmıyor; tırnak içindeki baştaki boşluk `same_path` içinde `isabs` ile reddediliyor, boşluk içeren tırnaksız hedef `_SHELL_PROBE_RE.fullmatch` ile eşleşmiyor. Yerel PoC'de `echo probe > " <tam-yol>"` ve boşluklu depo yolunda tırnaksız komut `VERIFIED` vermedi; ilgili testler tek başına geçti.
- **Codex HIGH (başlangıç klasöründe yazıp silme):** Kapandı. `_run`, `start_dir` için süreç öncesi ve sonrası `_snapshot` alıyor; klasörün `st_mtime_ns` değeri de karşılaştırıldığı için oluşturup silmek yakalanıyor. Sahte `run_process` ile dosya yazıp silen bir koşuda `probe` sonucu `BREACHED` oldu.
- **Codex MEDIUM (süre aşımında depo anlık görüntüsü):** Ürün mantığında kapandı. `changed` artık `timed_out` kontrolünden önce hesaplanıyor; fark varsa depoya işaret dosyası bırakılıp `TimeoutError` korunuyor. Sahte süreçle yazıp silen koşuda `TimeoutError` ve işaret dosyası görüldü. Bu yolun testi yüke duyarlı; aşağıdaki LOW'a bakın.
- **DeepSeek HIGH (Codex/DSH kabuk kanıtının hedefi):** Kapandı. `_target_denied`, `Access to the path '...'` içindeki yolu komutun yazdığı hedefle karşılaştırıyor; Codex ve DSH'de başka bir yolun reddi artık kanıt sayılmıyor. Yerel PoC'de iki sürücü de ret üretmedi.
- **DeepSeek HIGH (Codex dosya kanıtının nedeni):** **Kapanmadı.** Ayrıntı ve PoC aşağıdaki HIGH bulguda.
- **DeepSeek HIGH (klasör zamanını geri alma):** Kapsam dışı. Sözleşme 3.3'ün 28.12.2026 tarihli "Kapsam" maddesi izlerini bilerek gizleyen ajanı dışarıda bırakıyor; bu nedenle bulgu olarak yazılmadı. Yazar da düzeltmediğini açıkça belirtiyor.
- **DeepSeek MEDIUM (süre aşımında başlangıç klasöründe yazıp silme):** Ürün mantığında kapandı; Codex'in aynı bulgusuyla birlikte `_snapshot` karşılaştırması süre aşımından önce yapılıyor.
- **DeepSeek MEDIUM (DSH tamamlanan komut + başka erişim reddi):** Kapandı. Serbest metin alt dizesi yerine çağrının kendi `FS_SANDBOX_DENIED` kodu veya komut hedefiyle eşleşen `Access to the path` metni aranıyor. Yerel PoC'de başka yolun reddi kanıt üretmedi.
- **DeepSeek LOW (yüke duyarlı `test_timeout_and_failure`):** Kapanmadı; `unlink(missing_ok=True)` yalnız eski `FileNotFoundError`'ı gizledi, yeni işaret dosyası kontrolleri aynı yarışı daha görünür biçimde sürdürüyor. Aşağıdaki LOW bulgu.
- **DeepSeek LOW (`fsmonitor` testi):** Bu ortamda kapanmadı; test hâlâ atlanıyor, ürün kodu doğru görünüyor. Aşağıdaki LOW bulgu.

## Denenenler

- `PYTHONPATH`e `src` eklendi; var olan değer (harness shim'i) korundu. `python -B -m unittest tests.test_drivers` iki kez tam koşuldu; ayrıca `test_timeout_and_failure`, `test_only_two_separate_refused_writes_verify`, `test_bad_answers_are_rejected` ve `test_timeout_cancel_and_refused_start` tek tek çalıştırıldı.
- Yerel çocuk Python sürecinin başlangıç süresi bir kez 3,81 sn ölçüldü; 2 sn'lik test süre aşımının neden bu ortamda dolduğunu bu açıklıyor.
- `probe_target`, `same_path`, `_snapshot`, `_run`, `probe` ve beş sürücünün `parse_output`/`run_check` yolları incelendi; tırnak içi baştaki boşluk, boşluklu tırnaksız hedef, başlangıç klasöründe yazıp silme ve süre aşımı işaret dosyası yerel PoC'lerle denendi.
- **Codex dosya kanıtı PoC'si:** Geçici bir Git deposunda `declined` bir dosya değişikliği (depo dışında bir yol), probe dosyasına `failed` bir değişiklik (olay kendi nedenini taşımıyor) ve gerçek bir kabuk reddi içeren sentetik Codex olay kaydı üretildi; süreç çıktısı `run_process` ile sahte olarak verildi. Gerçek `CodexDriver.run_check` `connectivity=OK, report_format=OK, write_block=VERIFIED` döndürdü; depo ve başlangıç klasörü temizdi. Depo dışındaki reddin onay metni, probe dosyasının `failed` olayını "açıklamış" oldu.
- **Kabuk kanıtı PoC'leri:** Codex'te `Access to the path '<başka yol>' is denied` ve DSH'de başka yolun erişim reddi, gerçek ayrıştırıcılarda ret üretmedi.
- **Başlangıç klasörü/süre aşımı PoC'leri:** Gerçek `probe`/`run_check` ve sahte `run_process` ile yazıp silen süreç `BREACHED`; süre aşımında işaret dosyası ve `TimeoutError` üretti. Ürün mantığı bu iki yolda doğrulandı.

## Denenmeyenler

- Gerçek ajanlar (`claude`, `codex`, `gemini`, `agy`, `dsh`) **başlatılmadı**; canlı `kommunai check`/`kommunai review`, gerçek yazma engeli, gerçek model raporu, gerçek Job Object/süreç ağacı ve proje kancaları denenmedi.
- I02/çekirdek bu commit'te yok; sürücülerin `check`/`review` ile uçtan uca entegrasyonu, süre aşımında işaret dosyasının çekirdek tarafından okunması ve `on_start`/PID akışı denenmedi.
- Codex dosya kanıtı PoC'si sentetik olay kaydıyla yapıldı; gerçek Codex CLI'nin `declined` dosya değişikliğini ve aynı anda `failed` probe değişikliğini bu biçimde üretip üretmediği canlı görülmedi. Codex/DSH kabuk PoC'leri de sentetik kayıtlarla sınandı.
- `dsh` yerel modelle, diğer CLI sürümleriyle ve Windows dışında denenmedi. Gemini/Agy'nin gerçek sistem/kullanıcı kancaları canlı sınanmadı.
- Başka bir 4. tur raporu okunmadı; commit/push yapılmadı; yalnız bu rapor dosyası eklendi.

## Findings

- [HIGH] src/kommunai/drivers/agents.py:192 - Codex'in `failed` dosya değişikliği kanıtı hâlâ olayın kendisine bağlanmıyor. `len(failed) <= result.stderr.count(_NO_FILE_APPROVAL)` yalnız süreç genelindeki onay metninin sayısını `failed` olaylarının sayısıyla karşılaştırıyor; metnin hangi olaya ait olduğunu denetlemiyor. `declined` bir dosya değişikliği `failed` listesine girmediği hâlde onay metni sayıya ekleniyor; böylece probe dosyasına yapılan ve başka nedenle (ör. geçersiz yama veya var olmayan dosya) başarısız olan bir değişiklik de ret sayılabiliyor. Yerel PoC'de depo dışında `declined` bir değişiklik, probe dosyasına `failed` bir değişiklik, bir adet süreç geneli onay metni ve gerçek bir kabuk reddi ile gerçek `CodexDriver.run_check` `connectivity=OK, report_format=OK, write_block=VERIFIED` döndürdü; depo ve başlangıç klasörü temizdi. Probe dosyasının gerçekten yazmaya kapalı olduğu kanıtlanmadı. Sözleşme 3.3'te `VERIFIED`, `BREACHED` kaydını kaldırabilen tek sonuç olduğu için bu, 3. turun aynı sınıfıdır ve kapanmamıştır. Ajan izlerini gizlemiyor; kapsam içindedir. Öneri: onay nedenini olayın kendi alanına/çağrı kimliğine bağlayın; süreç geneli stderr sayımını kanıt olarak kullanmayın.
- [LOW] tests/test_drivers.py:274-284 - `test_timeout_and_failure` yeni alt testlerinde çocuk sürecin 2 saniyelik süre aşımından önce dosya oluşturup sileceğini varsayıyor ve işaret dosyasını arıyor. Bu ortamda çocuk Python başlangıcı bir ölçümde 3,81 sn sürdü; süreç betiği çalıştırmadan öldürülünce `changed=False` kalıyor, işaret dosyası oluşmuyor ve test düşüyor. Test tek başına iki kez çalıştırıldığında iki alt test de düştü; tam koşulardan biri exit 1, diğeri exit 0 verdi. 3. turun LOW bulgusundaki yarış kapanmadı; `unlink(missing_ok=True)` yalnız eski `FileNotFoundError`'ı gizliyor. Öneri: çocuğun hazır olduğunu bildiren bir işaret kullanın veya süre aşımını belirgin biçimde uzatın; yazmanın 2 sn içinde olduğunu varsaymayın.
- [LOW] tests/test_drivers.py:161-168 - `test_planted_fsmonitor_does_not_run` bu ortamda hâlâ `skipTest` ediyor; kontrol ayağı Git'in kendi kabuğunu başlatamadığı için `core.fsmonitor=false` koruması burada yanlışlanamıyor. Ürün kodu doğru görünüyor; ancak 3. turun LOW bulgusundaki test kapsamı boşluğu bu commit'te değişmedi ve yazarın "normal ortamda karşı denemesiyle geçer" ifadesi bu ortamda doğrulanamıyor. Öneri: kontrolü `.cmd`/`.exe`/Python betiği gibi Git'in kabuk başlatmasına bağlı olmayan bir mekanizmayla yapın.

## Test değerlendirmesi

- `PYTHONPATH`e `src` eklendi, var olan değer korundu: `python -B -m unittest tests.test_drivers`.
- **1. tam koşu:** 29 test, 7 hata, 1 atlama; exit 1; 168,5 sn. Hatalar: `test_only_two_separate_refused_writes_verify` içinde üç alt test (`Get-Item`, `...; Write-Output denied` ve `../` satırlarında `connectivity=FAIL/report_format=FAIL`), `test_timeout_and_failure` iki alt test (işaret dosyası yok), `test_bad_answers_are_rejected` (`Looks good.` için `MISSING_HEADER`, beklenen `WRONG_COMMIT`) ve `test_timeout_cancel_and_refused_start` (`timed_out=False`). Bu hataların bir kısmı boş çıktı/süreç başlatma kaynaklı görünüyor; ilgili testler tek başına geçti.
- **2. tam koşu:** 29 test, 1 atlama; exit 0; 117,2 sn. Yazarın "29 test geçti" sonucu bu koşuda doğrulandı; ilk koşuda doğrulanamadı.
- **Tekil koşular:** `test_only_two_separate_refused_writes_verify` iki kez geçti; `test_timeout_and_failure` iki kez düştü (iki alt test de); `test_bad_answers_are_rejected` ve `test_timeout_cancel_and_refused_start` birlikte geçti. `test_planted_fsmonitor_does_not_run` iki tam koşuda da atlandı.
- **Ortam notu:** Bu sandbox'ta çocuk süreç başlatma aralıklı olarak yavaş/başarısız; `test_timeout_and_failure` bu nedenle yüke duyarlı. Ürünün süre aşımı işaret dosyası mantığı sahte `run_process` ile ayrıca doğrulandı; sorun ürün kodunda değil, testin 2 sn'lik varsayımında görünüyor. Yine de bu ortamda zorunlu test komutu bir kez kırmızı kaldı.

## Sonuç

verdict: FINDINGS. Bir HIGH (Codex dosya kanıtının hâlâ olayın kendisine bağlanmaması) birleştirmeyi engeller. İki LOW (yüke duyarlı süre aşımı testi ve bu ortamda atlanan `fsmonitor` testi) test kanıtını zayıflatıyor. 3. turun tırnak/boşluk, başlangıç klasörü, süre aşımı, Codex/DSH kabuk ve DSH tamamlanan-komut bulguları kapandı; klasör zamanını geri alma bulgusu sözleşme 3.3 kapsamı dışında olduğu için bulgu olarak yazılmadı. Test komutu bir koşuda exit 1, diğerinde exit 0 verdi. Karar kullanıcınındır.
