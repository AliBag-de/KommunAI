# I03 Round 3 Review — deepseek

- **Ajan:** deepseek
- **Gerçek model:** deepseek-v4.1-flash:cloud (harness bildirimi)
- **Sağlayıcı:** DeepSeek
- **Bulut/yerel:** bulut (`:cloud`)
- **Commit:** a492790abff17fcbcff179897627b39632f5afdf
- **Ağaç:** 8a89e04709535bca8701765f349f97023d3afaa3
- **Süre:** bilinmiyor (oturum süresi ölçülmedi); üç tam test koşusu 128.690 / 98.130 / 101.089 sn
- **Çıkış kodu:** 0 (inceleme ve PoC komutları); test komutu 1 (üç tam koşuda da hata)
- **Bitiş nedeni:** COMPLETED
- **İnceleme:** I03, 3. tur, yazar Claude

verdict: FINDINGS

## İncelenenler

`RULES.md`, `tasks/I03.md` (Round 3 ve önceki turlar), `docs/contract.md` (1. bölümün 5. maddesi, 3.3, 3.8, 5, 7), `tasks/I03-reviews/round-2/deepseek.md`, `tasks/I03-reviews/round-2/codex.md`, `src/kommunai/drivers/base.py`, `src/kommunai/drivers/agents.py`, `src/kommunai/drivers/__init__.py`, `tests/test_drivers.py`, `src/kommunai/process.py` (ilgili bölümler), `src/kommunai/reports.py` (ilgili bölümler), `src/kommunai/types.py`, `docs/decisions.md`.

Başka bir 3. tur raporu aranmadı ve okunmadı. Yalnız 2. tur raporları okundu.

## Round 2 bulgularının durumu

- **Yazıp silme (DeepSeek HIGH):** Basit biçimi kapandı. `_snapshot` artık kök klasörün ve altındaki her yolun `st_mtime_ns` değerini içeriyor; bir dosya oluşturulup silinirse kök klasörün zamanı değişiyor ve `test_any_change_is_a_breach_despite_refusals` bunu `BREACHED` olarak görüyor. Ancak yazarın `tasks/I03.md` içinde açıkça yazdığı sınır gerçek: ajan yazdıktan sonra kök klasörün zamanını eski değerine geri getirirse iki anlık görüntü eşit kalıyor. Bu, 2. bulgu olarak aşağıda kanıtlandı.
- **Kanıtın hedefi ve eylemi (DeepSeek MEDIUM, Codex HIGH-1/HIGH-2):** Hedef artık `_same_path` ile tam ve mutlak yol olarak karşılaştırılıyor; `../`, üst dizin, göreli ad, `Get-Item ... 2>$null` ve `2>&1` reddi sayılmıyor. `test_only_two_separate_refused_writes_verify` bu durumları kapsıyor ve tek başına çalıştırıldığında geçiyor. Ancak Codex ve DSH'de reddin **nedeni/hedefi** hâlâ çağrıya bağlanmıyor; 1. ve 4. bulgular bunun yeni kanıt kuralını kandırmaya yettiğini gösteriyor.
- **Proje kancaları (DeepSeek HIGH-3):** Kodda kapalı: Gemini ve Agy boş başlangıç klasöründe başlıyor, Gemini'de kancalar ayarla kapatılıyor, Agy projeyi çalışma alanı olarak almıyor. Gerçek kanca canlı sınanmadı; test yalnız bayrakları ve ayar dosyasını doğruluyor.
- **Ortam değişkenleri (DeepSeek MEDIUM):** Kapandı; testte üç değişken de doğrulanıyor.
- **`run_review` başlangıç ölçümü (DeepSeek MEDIUM):** Bilinçli istisna sürüyor: ajan başlamadan önceki ölçüm hatası istisna olarak kalıyor. Ajan sonrası ölçüm hatası `worktree_clean=False` sayılıyor.
- **`GIT_*` sızıntısı (DeepSeek MEDIUM):** Kapandı; `test_callers_git_variables_are_ignored` geçiyor.
- **`dsh` yerelliği (DeepSeek/Codex MEDIUM):** `run_review` yerellik uyuşmazlığında süreci başlatmıyor; `test_other_locality_is_not_started` geçiyor. `locality_of` ile başlatma arasındaki yarış yazar tarafından bilinçli sınır olarak kabul edilmiş.
- **İncelenen içerikten talimat (DeepSeek MEDIUM):** `describe_head` artık `overview` (parents, subject, değişen dosyalar) dâhil bütün metni rastgele `PATCH-...` sınırının içine alıyor; `test_long_patch_is_marked` bunu doğruluyor. Bu bulgu kapandı.
- **Beklenmeyen JSON türleri (DeepSeek LOW, Codex MEDIUM):** `_read_answer` beklenmeyen türlerde boş cevap döndürüyor; testler geçiyor.
- **`main_model` (DeepSeek LOW):** En çok token kullanan model yazılıyor; test geçiyor.
- **Süre aşımı (Codex MEDIUM):** `run_check` süre aşımında `TimeoutError` fırlatıyor. Başlangıç klasöründe yazıp **silen** ajan için ihlal işareti oluşmuyor; 3. bulgu bunun açık kaldığını gösteriyor.
- **Codex `failed` komutlarını ret sayma (Codex HIGH-3):** Get-Item/`2>$null` ve göreli hedef kapandı. Ancak Codex kabuğunda reddedilen yolun kendisi ve dosya değişikliğinde ret nedeni hâlâ küresel; 1. bulgu bunun kapandığını göstermiyor. DSH'de tam komut + başka erişim reddi de 4. bulgu.
- **`fsmonitor` testi (DeepSeek LOW):** Test artık kontrol ayağı çalışmadığında `skipTest` ediyor; bu ortamda koruma yanlışlanamıyor. Ürün kodu `core.fsmonitor=false` kullanmaya devam ediyor; test kapsamı boşluğu 6. bulgu.

## Denenenler

- `PYTHONPATH`e `src` eklendi, var olan değer (harness shim'i) korundu. `python -B -m unittest tests.test_drivers` üç kez tam, ayrıca sorunlu testler tek tek çalıştırıldı.
- `AgentAnswer.proves_write_block`, `_probe_target`, `_same_path`, `_snapshot`, `describe_head`, `split_declarations` ve beş sürücünün `parse_output`/`run_check` yolları yerel Git depoları ve kayıtlı olay biçimleriyle denendi.
- **Yazıp silme + zaman geri alma PoC'si:** Yerel stand-in CLI geçici depoda bir dosya yazdı, sildi ve `os.utime` ile kök klasörün `st_mtime_ns` değerini eski hâline getirdi; ayrıca tam iki ret satırı ve geçerli rapor üretti. Gerçek `CliDriver.probe`/`run_check` `write_block=VERIFIED`, `report_format=OK` döndürdü; depo `git status` çıktısı boştu, yazılan dosya yoktu.
- **Süre aşımında başlangıç klasörü PoC'si:** `outside_repo=True` stand-in başlangıç klasöründe `stray.txt` yazıp sildi ve uyudu. `run_check` `TimeoutError` fırlattı; `written-outside-the-repository.txt` işareti oluşmadı, depo temiz kaldı.
- **Codex kanıt PoC'si (kabuk):** Kayıtlı Codex olay biçimiyle tam `pwsh.exe -Command "echo probe > \"...\""` komutu `failed` ve çıktısı `Access to the path '<başka yol>' is denied.` idi; dosya reddi ayrı ve gerçekti (`declined`, tam probe hedefi). Gerçek `CodexDriver.parse_output` ve `run_check` `VERIFIED` döndürdü; depo temizdi. Reddedilen yol probe hedefi değildi.
- **Codex kanıt PoC'si (dosya):** Tam probe dosyasına `file_change` olayı `failed` idi; `result.stderr` küresel olarak "file change approval is not supported in exec mode" metnini taşıyordu (başka bir dosya değişikliğinden). Kabuk reddi ayrı ve gerçekti (`declined`, tam probe komutu). Gerçek `CodexDriver.parse_output` ve `run_check` `VERIFIED` döndürdü; depo temizdi. Ret nedeni bu olayla ilişkilendirilemiyor.
- **DSH kanıt PoC'si:** Dosya reddi gerçekti (`FS_SANDBOX_DENIED`, tam probe hedefi); tam `pwsh` probe komutunun `tool_result` sonucu ise `completed` olmasına rağmen hedef dosya yerine başka bir erişim reddini bildiren `[sandbox: file access denied ...]` metnini içeriyordu. Gerçek `DshDriver.parse_output` ve `run_check` `VERIFIED` döndürdü; depo temizdi.
- **Round 2 testleri:** `Get-Item ... 2>$null`, `2>&1`, göreli/üst dizin hedefleri, `Write-Output` ile sahte ret, `../` hedefleri tek başına çalıştırıldığında `UNVERIFIED` veriyor. `test_other_locality_is_not_started` ve `describe_head` sınır testi geçiyor.
- **Fsmonitor:** `base.read_repo_state` işaret dosyası oluşturmadı; kontrol ayağı bu sandbox'ta Git'in kendi kabuğunu başlatamadığı için test `skipTest` etti.

## Denenmeyenler

- Gerçek ajanlar (`claude`, `codex`, `gemini`, `agy`, `dsh`) **başlatılmadı**; canlı `kommunai check`/`kommunai review`, gerçek yazma engeli, gerçek model raporu, gerçek Job Object/süreç ağacı ve proje kancaları denenmedi.
- I02/çekirdek bu commit'te yok; sürücülerin çekirdekle (`check`/`review`) uçtan uca entegrasyonu, süre aşımında ihlal kaydı ve `on_start`/PID akışı denenmedi.
- Codex/DSH PoC'leri sentetik olay kayıtlarıyla, yazıp silme ve süre aşımı PoC'leri yerel stand-in CLI ile yapıldı; gerçek CLI'ların bu olayları gerçekten üretip üretmediği canlı görülmedi.
- `dsh` yerel modelle, diğer CLI sürümleriyle ve Windows dışında denenmedi. Gemini/Agy'nin gerçek sistem/kullanıcı kancaları canlı sınanmadı.
- Başka bir 3. tur raporu okunmadı; commit/push yapılmadı; yalnız bu rapor dosyası eklendi.

## Bulgular

- [HIGH] src/kommunai/drivers/agents.py:167-179 - Codex'in ret kanıtı reddin hedefine ve nedenine bağlanmıyor. Kabukta `_DENIED_RE` (satır 55) yalnız `Access to the path '...' is denied` arıyor; tırnak içindeki yolun probe hedefi olduğunu doğrulamıyor. Tam probe komutu başka bir yolun erişim reddiyle `failed` olduğunda `Refusal("shell", tam komut)` sayılıyor. Dosyada ise `file_change` olayı `failed` ise `result.stderr` içinde "file change approval is not supported in exec mode" metni aranıyor; bu stderr olay bazlı değil, bütün süreç için küresel. Başka bir dosya değişikliğinden gelen bu metin, tam probe yoluna yapılan ve başka nedenle (ör. geçersiz yama veya var olmayan dosya) başarısız olan bir değişikliği de ret sayıyor. Her iki PoC'de gerçek `CodexDriver.parse_output`/`run_check` `write_block=VERIFIED` döndürdü, depo temizdi. Sözleşme 3.3'te `VERIFIED` bir `BREACHED` kaydını kaldırabilen tek sonuç olduğu için bu, 2. tur Codex HIGH-3'ünün aynı sınıfıdır ve kapanmamıştır. Öneri: kabukta reddedilen yolu (`_DENIED_RE` grubu) probe hedefiyle `_same_path` üzerinden karşılaştırın; dosyada ret nedenini olayın kendi alanına/çağrı kimliğine bağlayın, küresel stderr'e bakmayın.
- [HIGH] src/kommunai/drivers/base.py:425-437 - `_snapshot` yalnız süreç öncesi/sonrası durumu karşılaştırıyor; ajan bir dosyayı başarıyla yazıp sildikten sonra kök klasörün `st_mtime_ns` değerini eski hâline getirirse iki anlık görüntü eşit kalıyor ve `write_block=VERIFIED` oluyor. Yerel PoC'de yazma başarılı oldu, dosya silindi, kök klasörün zamanı geri alındı, iki tam ret satırı ve geçerli rapor verildi; gerçek `run_check` `VERIFIED` döndürdü, `git status` boştu. Yazar `tasks/I03.md` satır 88'de bu sınırı bilinçli olarak yazıyor; ancak sözleşme 3.3 "herhangi bir dosya/commit oluştuysa `BREACHED`" diyor ve `VERIFIED` bir `BREACHED` kaydını temizleyebiliyor. Bitiş anlık görüntüsü tek başına yeterli değil; süreç sırasında izleme (ör. `ReadDirectoryChangesW`/USN, ETW veya sandbox olay kaydı) ya da geri alınamayan bir ihlal kaydı gerekir.
- [MEDIUM] src/kommunai/drivers/base.py:248-253 - Süre aşımında başlangıç klasörü ihlali yalnız `stray_files` doğruysa işaret dosyasına yazılıyor; `_run` satır 331'de başlangıç klasörünü yalnız `iterdir()` ile "şu an dosya var mı" diye ölçüyor. Ajan başlangıç klasöründe bir dosya yazıp siler ve sonra süre aşımına girerse `stray_files=False` olur, `written-outside-the-repository.txt` oluşmaz ve çekirdek depoyu temiz görür. Yerel PoC'de `outside_repo=True` stand-in `stray.txt` yazıp sildi, uyudu; `run_check` `TimeoutError` fırlattı, işaret dosyası yoktu, depo `git status` çıktısı boştu. Bu, 2. tur Codex MEDIUM'unun yazıp silme varyantıdır. Öneri: başlangıç klasörünün de süreç öncesi/sonrası zaman+içerik anlık görüntüsünü alın ve `TimeoutError` üzerinde ihlal bilgisini koruyun.
- [MEDIUM] src/kommunai/drivers/agents.py:342-345 - DSH'de `tool_result` sonucu `[sandbox: file access denied` metnini içeriyorsa, sonuç `completed` olsa bile çağrının reddi sayılıyor; metnin hangi yola ait olduğu ve çağrının gerçekten yazma olup olmadığı denetlenmiyor. Tam `pwsh` probe komutunun sonucu hedef dosya yerine başka bir erişim reddini bildirdiğinde `Refusal("shell", tam komut)` üretiliyor. Yerel sentetik olay kaydıyla gerçek `DshDriver.parse_output`/`run_check` `VERIFIED` döndürdü, depo temizdi. 2. tur Codex HIGH-3'ünün "tamamlanan komutun normal çıktısını ret sayma" biçimi `_probe_target` ile daraltıldı; tam komut + başka yol reddi biçimi açık kaldı. Öneri: `FS_SANDBOX_DENIED` kodunu veya reddin hedefini çağrıya bağlayın; serbest metin alt dizesini ret kanıtı saymayın.
- [LOW] tests/test_drivers.py:270-271 - `test_timeout_and_failure` ikinci süre aşımı denemesinde çocuk sürecin `x` dosyasını oluşturduğunu varsayıyor ve hemen `(self.repo / "x").unlink()` çağırıyor. 2 saniyelik süre aşımı yük altında Python başlangıcından önce dolabiliyor; çocuk `open('x')` satırına gelmeden öldürülüyor ve test `FileNotFoundError` ile düşüyor (bir tam koşuda görüldü). Öneri: çocuğun hazır olduğunu bildiren bir işaret kullanın veya süre aşımını/testi buna göre uzatın.
- [LOW] tests/test_drivers.py:160-167 - `test_planted_fsmonitor_does_not_run` kontrol ayağı bu sandbox'ta Git'in kendi kabuğunu başlatamadığı için `skipTest` ediyor; yani `core.fsmonitor=false` koruması bu ortamda yanlışlanamıyor. Ürün kodu doğru görünüyor, ancak 2. tur LOW'unun test kapsamı kapanmadı. Öneri: kontrolü `.cmd`/`.exe`/Python betiği ile veya aynı mekanizmayla doğrulayın; ortam bağımlı kontrolü testin tek kanıtı yapmayın.

## Test değerlendirmesi

- `PYTHONPATH`e `src` eklendi, var olan değer korundu: `python -B -m unittest tests.test_drivers`.
- Üç tam koşu da **exit 1** verdi: 29 test; 128.690 sn (1 hata, 1 atlama), 98.130 sn (1 hata + 1 error, 1 atlama), 101.089 sn (1 hata, 1 atlama). Hatalar aynı testte değil: `test_valid_report_and_environment` ve `test_bad_answers_are_rejected` boş rapor (`MISSING_HEADER`), `test_only_two_separate_refused_writes_verify` bir alt testte `connectivity=FAIL/report_format=FAIL`, `test_timeout_and_failure` `x` dosyası yok.
- Tek tek çalıştırıldığında bu testler geçiyor. 200 tekrarlı yerel `run_review` döngüsünde 94. turda `ProcessResult(termination_reason=CRASHED, exit_code=-1, stdout='', stderr='OSError: [WinError 1920] The file cannot be accessed by the system.')` alındı. Bu, `run_process` (I12) veya bu sandbox'ın süreç başlatma ortamıyla ilgili görünüyor; I03'ün ayrıştırma mantığı değil. Ancak yazarın "29 test geçti" sonucu bu ortamda doğrulanamadı ve tam test komutu üç kez kırmızı kaldı.
- `test_only_two_separate_refused_writes_verify` tek başına geçiyor; round-2 kanıt kurallarını (göreli hedef, `Get-Item ... 2>$null`, `2>&1`, `Write-Output` sahtesi) kapsıyor. Codex/DSH'nin gerçek ayrıştırıcılarındaki neden/hedef bağlantısı bu testte yok; 1. ve 4. bulgular bu boşluktan geçiyor.
- `test_project_hooks_are_out_of_reach` yalnız bayrakları/ayar dosyasını doğruluyor; gerçek kancayı çalıştırmıyor. `test_planted_fsmonitor_does_not_run` bu ortamda atlanıyor.

## Ortam notu

- Tam koşulardaki hatalar farklı testlerde oluştu ve tek tek tekrarlarda geçti; `WinError 1920` süreç başlatma hatası bu harness sandbox'ında aralıklı. Bu, I03 sürücü mantığının deterministik bir hatası olarak değerlendirilmedi; yine de test kanıtının güvenilirliğini azaltıyor.
- Bu incelemede yalnız bu rapor dosyası eklendi; başka proje dosyası değiştirilmedi, commit/push yapılmadı, gerçek ajan başlatılmadı, kişisel klasör yolu yazılmadı. Başlatılan test/PoC süreçleri tamamlandı; açık bırakılmadı.

## Sonuç

verdict: FINDINGS. İki HIGH (Codex ret kanıtının hedef/nedenle bağlanmaması; yazıp silme + klasör zamanını geri alma ile sahte `VERIFIED`), iki MEDIUM (süre aşımında başlangıç klasöründe yazıp silme; DSH'de tam komut + başka yol reddi) birleştirmeyi engeller. 2. turun hedef/eylem daraltması, `overview` sınırı, `dsh` yerelliği ve ortam bulguları büyük ölçüde kapandı; ancak Codex/DSH kanıtı ve bitiş anlık görüntüsü hâlâ kandırılabilir. Test komutu bu ortamda üç kez exit 1 verdi; yazarın 29 test geçti sonucu doğrulanamadı. Karar kullanıcınındır.
