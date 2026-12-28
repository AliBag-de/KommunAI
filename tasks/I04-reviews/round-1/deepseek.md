---
task_id: I04
round: 1
agent: deepseek
model: deepseek-v4.1-flash:cloud
model_source: reported
provider: deepseek
locality: cloud
commit: 62cc289c282b06519cc0520bfef3224c3385581f
tree: 05cb5676ee9964624d6a8ba4ead5f1cdcb190186
duration_ms: 7421
exit_code: 0
termination_reason: COMPLETED
verdict: FINDINGS
---

# I04 | Round 1 | deepseek

## Summary

Test takımı, kapsadığı yollarda sözleşmeye büyük ölçüde sadık: sınanan çıkış kodları doğru, bariyer kapanışı, kör inceleme, geç teslim, `CLOSED_LATE` sahiplik temizliği, eski deneme, aynı commit engeli ve 16 doğrulama kontrolünün sırası doğru kurgulanmış. Ancak takım, sözleşmenin bütün kural ailelerini sınamıyor ve birkaç yerde sözleşme yerine I12'nin iç çağrı biçimini test ediyor. Yetki kapılarını, kirli çalışma kopyasını, `check` komutunu, bildirim gönderimini ve `reconcile`'ın süreç temizliğini yok sayan bir çekirdek bu takımın tamamından geçebilir.

`python -B -m unittest tests.test_tools` bu oturumda çalıştırıldı: 6/6 test geçti, çıkış kodu 0, duvar saati 7421 ms. Ham komut, DSH sandbox'ının `tempfile` için oluşturduğu 0o700 dizinleri okunamaz kılan ACL davranışı yüzünden `setUpClass` aşamasında düşüyor; yukarıdaki değerler, yalnız `os.mkdir` kipini Windows'ta 0o777'ye çeviren geçici bir başlangıç eklentisiyle alındı. Bu, testlerin içeriğini değiştirmez; ancak yalnız `test_tools` doğrulandı, tam takım değil. Ayrıntı: "Ortam ve kanıt".

## Ortam ve kanıt

- Klasör: `<geçici klasör>`. Commit `62cc289c282b06519cc0520bfef3224c3385581f` bu klasörün HEAD'i olarak doğrulandı.
- Doğrulama:
  - `git rev-parse HEAD` → `62cc289c282b06519cc0520bfef3224c3385581f`
  - `git rev-parse HEAD^{tree}` → `05cb5676ee9964624d6a8ba4ead5f1cdcb190186`
  - `git status --porcelain` → yalnız `?? tasks/I04-reviews/`; `git diff --stat HEAD` boş. Commit'li ağaçta değişiklik yok; tek değişen dosya bu rapor.
- Test komutu: `python -B -m unittest tests.test_tools` (Windows 11, Python 3.13, mağaza sürümü).
  - Ham koşum (ilk deneme): çıkış 1, 0 test, 6609 ms. `setUpClass` içindeki `git init`, `...\I04 seed 02_42w09\.git: Permission denied` ile düşüyor; ardından `tempfile` temizliği de `WinError 5` veriyor. Bu bir test başarısızlığı değil; DSH workspace-write sandbox'ının 0o700 dizinlere uyguladığı ACL'in aynı süreçte bile okunamaması.
  - Aynı komut, depo dışında geçici bir `sitecustomize.py` `PYTHONPATH`'e eklenerek koşuldu; eklenti yalnız `os.mkdir(..., 0o700)` çağrısını Windows'ta `0o777`'ye çeviriyor (Windows POSIX kipini zaten yok sayar). Sonuç: `Ran 6 tests in 5.390s`, `OK`, unittest süresi 5,390 sn, duvar saati 7421 ms, çıkış 0. Başlıktaki `duration_ms`, `exit_code` ve `termination_reason` bu koşuma aittir.
  - Ham komutun düşmesi test takımının kusuru değildir; ancak bu ortamda komutun shimsiz tekrarlanabilir olmadığı da kayıttadır.
- `tasks/I04.md:37`'deki "6 test, 10,112 sn, çıkış 0" beyanı artık `test_tools` için bağımsız olarak doğrulandı (test sayısı ve çıkış kodu); süre farklıdır.
- İnceleme sırasında okunanlar: `RULES.md`, `tasks/I04.md`, `tests/README.md`, `docs/contract.md` (tamamı), `tests/` altındaki bütün `.py` dosyaları, `src/kommunai/types.py`, `docs/plan.md`, `docs/decisions.md`, `tasks/I10.md`, `tasks/I12.md`.
- Kural 12'ye uyuldu: başka bir I04 inceleme raporu aranmadı ve okunmadı; bu klasörde zaten yok. Kural 21 gereği denenen/denenmeyen aşağıda ayrıca yazıldı.
- Commit ve push yapılmadı. Ham denemelerin çalışma klasöründe bıraktığı iki geçici dizin (`.tmp-i04-run`, `probe700`) sandbox ACL'i yüzünden silinemedi; ikisi de izlenmeyen geçici dizindir, commit'e ve `git status --porcelain` çıktısına girmez.

## Ne doğru sınanıyor (korunması gerekenler)

- `test_core.py:42-66`: kilit ve `pass` yarışları gerçek thread'lerle; kazanan/kaybeden kodları ve `writer_lock` satırı; idempotent `lock`, kilitliyken `close`/`pass` reddi.
- `test_core.py:79-100`: canlı yürütücü varken `reconcile`'ın dokunmaması, `RUNNING` atamayla `close`'un 5 dönmesi, aynı ajanın ikinci kez başlatılmaması, `REVIEWING` sırasında rapor görünümü ve `- Review` satırı yazılmaması (kör inceleme), aynı commit ile düzeltme turu reddi, `--to-user` commit uyuşmazlığı.
- `test_core.py:102-137`: `RUNNING -> CLOSED_LATE`, `on_start` PID kaydı eşleşmeyince `SKIPPED` + sahiplik temizliği + askıdaki çocuğun hiç çalışmaması; geç raporun `LATE_IGNORED / ROUND_ALREADY_CLOSED`, `late/<id>-<agent>.md` ve `late_optional=1`.
- `test_core.py:139-163`: eşzamanlı iki rapor, tek `ROUND_REVIEWED`, yeniden deneme sırası (`TIMEOUT`, `EMPTY_OUTPUT`, `WRONG_COMMIT`, `NON_ZERO_EXIT`), bariyerin `INCOMPLETE` kapanışı, `reopen`.
- `test_core.py:165-186`: eski denemenin (`STALE_ATTEMPT`) yeni sahipliği ezmemesi; ölü 2. denemenin `FAILED`, `SENDING` bildirimin `UNCERTAIN` olması.
- `test_core.py:188-209`: ölü yürütücülerin `PENDING`'e dönmesi, silinen görünümlerin deterministik yeniden üretimi, LF kontrolü.
- `test_cli.py:26-42`: `KOMMUNAI_SPAWNED=1` altında `init`'in 6 ile ve DB oluşturmadan reddi; konsolsuz `agents allow` reddi; idempotent `init`, WAL, boşluklu yol.
- `test_reports.py:7-31`: doğrulama kontrol sırasının pratikte doğru yakalanması (yanlış commit/round/agent/tree, ölçüm uyuşmazlığı, plan metni, verdict).
- `test_tools.py`: boşluklu kök ve dosya adı, CRLF fixture'ı, gerçek süreç ömrü; `test_process.py`: `on_start` hatasında `CRASHED/-1`, dış Job Object, stdout ölçümü.

## Bulgular

### Yüksek

#### Y-1 | Yetki ve yazma engeli kapıları hiç negatif sınanmıyor

**Dosya:satır:** `tests/test_core.py:12`, `tests/test_core.py:21-25`, `tests/support.py:105-111`; sözleşme `docs/contract.md:201-203`, `docs/contract.md:292-310`.

**Somut hata:** Bütün çekirdek testleri `confirm_fn=lambda _: True` ile kuruluyor; `confirm_fn=lambda _: False` tek bir yerde yok. `setUp` beş ajanı da `allowed=1` yapıp `allow_unverified_write_block=True` veriyor; `configured_model='unknown'`, `require_local='1'` + bulut ajan, `allowed=0` veya `write_block_status='BREACHED'` durumları hiç kurulmuyor. `FakeDriver.write_block` yalnız `run_check`'i etkiliyor; `run_review` onu hiç okumuyor. Sonuç: (a) kullanıcı komutlarında onayı yok sayan, (b) `allowed`/model/yerellik denetimi yapmayan, (c) `BREACHED` zorunlu inceleyeni başlatan bir çekirdek on bir çekirdek testinin tamamından geçer. Bu, Kural 2'yi ve §3.8'in "hiçbir ajanı başlatmadan 6" kuralını kanıtsız bırakır.

**Öneri:** Dört test ekle: (1) `confirm_fn=lambda _: False` ile `init --allow-agents`, `agents allow/configure`, `close/reopen/reassign`, `unlock --force-by-user` → 6 ve DB/görünüm değişmemesi; (2) zorunlu inceleyen `BREACHED` → 6, `driver.calls == []`; (3) isteğe bağlı `BREACHED` → `SKIPPED` + `last_error='PERMISSION_OR_CONFIG_DENIED'`, diğerleri çalışır; (4) `allowed=0`, `configured_model='unknown'`, `require_local='1'` zorunlu ajan → 6. Ayrıca `configure` sonrası `config_generation` artışı ve `BREACHED`'in korunması, `allow --allow-unverified-write-block` reddi sınanmalı.

#### Y-2 | Kirli çalışma kopyası (`DIRTY_WORKTREE`) çekirdek düzeyinde hiç sınanmıyor

**Dosya:satır:** `tests/test_tools.py:70-76`; sözleşme `docs/contract.md:549` (5. satır), `docs/contract.md:233`.

**Somut hata:** Kirli ağaç yalnız `FakeDriver` doğrudan çağrılarak test ediliyor; `worktree_clean` alanı kontrol ediliyor ama `validate_review_report` veya `KommunEngine.run_review` hiç devreye girmiyor. `test_core` içinde hiçbir yerde inceleme sırasında dosya yazan bir `hook` yok. Sonuç: `worktree_clean == False` olan raporu kabul eden bir çekirdek takımın tamamından geçer; oysa §5.2 satır 5 bunu `DIRTY_WORKTREE` ile reddetmeyi zorunlu kılıyor. Bu, inceleyenin incelediği kodu değiştirebildiği güvenlik kuralıdır.

**Öneri:** `test_core`'a şunu ekle: `drivers['claude'].hook = lambda req: (req.worktree_dir / 'unexpected').touch()`; `review` iki denemede de `REJECTED / DIRTY_WORKTREE` üretsin, atama `FAILED`, tur `INCOMPLETE`, `ACCEPTED` satırı ve `round-1/claude.md` oluşmasın; sonunda worktree klasörü silinmiş olsun. Ayrıca `head_before`/`head_after` uyuşmazlığı için ayrı bir vaka ekle (şu an hiç sınanmıyor).

#### Y-3 | `check_agents` ve §3.3'ün tamamı sıfır test

**Dosya:satır:** Testlerin tamamı (grep: `check_agents` yok); yalnız `tests/test_tools.py:35-43` `FakeDriver.run_check`'in dört anahtarlı sözlüğünü deniyor. Sözleşme `docs/contract.md:128-139` ve kamu arayüzü `docs/contract.md:854`.

**Somut hata:** §3.3'ün hiçbir davranışı sınanmıyor: `check --all` çıkış önceliği (`6 > 9 > 7 > 5 > 0`), herhangi bir dosya/commit oluşursa `BREACHED`, `UNVERIFIED`'ın önceki `BREACHED`'i kaldırmaması, `config_generation` değişmişse eski sonucun atılıp 5 dönmesi, `check`'in PID yazmaması, `on_start=None` ile 4 adımlı sıra, süre ölçümü. `check_agents` her zaman `0` dönen bir çekirdek bütün testlerden geçer.

**Öneri:** `tests/test_check.py` ekle; `FakeDriver.run_check`'i geçici depoya yazacak şekilde kullan, `config_generation` yarışını bir bariyerle kur, çıkış önceliğini tabloyla sına, `BREACHED`/`UNVERIFIED` kalıcılığını ve `write_block_override` sıfırlanmasını doğrula.

#### Y-4 | `new_task` çakışma koruması yok: kapalı v1 görevinin üzerine yazma riski

**Dosya:satır:** `tests/test_core.py:29-30`, `tests/test_cli.py:26-42`; sözleşme `docs/contract.md:145`.

**Somut hata:** Hiçbir test önceden var olan `coordination/tasks/<TASK-ID>.md` dosyasını veya aynı `task_id`'li DB satırını kurup `new_task` çağırmıyor. §3.4, diskte kapanmış bir v1 görevi varsa `EXIT_CONFLICT (5)` ve "dosyanın üzerine asla yazmaz" diyor. Bunu yok sayan bir çekirdek kullanıcının kapanmış görev dosyasını ezer; bu, Kural 6/14 ve §1'deki veri koruma kuralının doğrudan ihlalidir.

**Öneri:** `coordination/tasks/T.md` içine sentinel bayt yaz, `new_task('T', ...)` → 5, dosya baytları değişmemiş ve `tasks` satırı oluşmamış olsun; aynı testi DB satırı için tekrarla. `coordination/` var ama `state.db` yok → 5; `--migrate-v1` açık görevle → 5 vakalarını da ekle.

#### Y-5 | §5.1'in `REVIEWED_COMMIT` beyanı fixture'larda hiç yok

**Dosya:satır:** `tests/support.py:151-171`; sözleşme `docs/contract.md:507`.

**Somut hata:** `declared` değişkeni yalnız `raw` metnine yazılıyor (satır 153), ama `DriverOutput.candidate_markdown` olarak dönen `report` (satır 155-171) tamamen `req`'den elle kuruluyor ve `REVIEWED_COMMIT:`/`VERDICT:` satırlarını **içermiyor**. `test_reports` de yalnız başlık alanlarını değiştiriyor. Sonuç: sürücünün istekteki `req.commit_sha`'yı başlığa kopyalaması (sözleşmede açıkça yasak) hiçbir testte yakalanmaz; ajan "A commit'ini inceledim" derken başlığa B yazan bir akış kabul edilebilir. Kural 13'ün kanıt mantığı budur.

**Öneri:** `FakeDriver` başlığı beyan satırlarından üretsin ve `candidate_markdown` bu satırları içersin. Vakalar: beyan ≠ beklenen → `WRONG_COMMIT`; beyan yok → ret; beyan beklenenle aynı ama başlık farklı → ret; `VERDICT: NO_FINDINGS` + gövdede bulgu → `INVALID_VERDICT`; `## Findings` eksik → `PLAN_OUTPUT_REJECTED`.

#### Y-6 | Bildirim gönderimi (`SENT`) ve kimlik sözleşmesi sınanmıyor

**Dosya:satır:** `tests/test_core.py:144`, `tests/test_core.py:179-186`; sözleşme `docs/contract.md:613-617`.

**Somut hata:** Testler yalnız `notifications` satırının **oluştuğunu** (`count(*)`) ve doğrudan SQL ile kurulmuş ölü sahipli bir `SENDING` satırının `UNCERTAIN` olduğunu kontrol ediyor. `state='SENT'`, `notification_id` biçimi (`<task>:r<round>:<EVENT>`), `payload_json`, `target_role` ve mesaj başındaki `[KOMMUNAI_NOTIFICATION_ID=...]` etiketi hiç doğrulanmıyor; `reconcile`'ın `PENDING`'i göndermesi ve `notifications_dispatched` sayacı da yok. Yalnız satır ekleyip hiç göndermeyen bir çekirdek geçer.

**Öneri:** İnceleme/kapanış sonrası `state='SENT'` ve kimlik biçimini doğrula; `PENDING` → `reconcile` → `SENT`; canlı `claiming_pid` varken `SENDING`'e dokunulmadığı; aynı kimlikle ikinci gönderimin yoksayıldığı; `notifications_dispatched/uncertain` sayıları.

#### Y-7 | `reconcile`'ın sahipsiz çocuk süreci öldürmesi ve worktree temizliği sınanmıyor

**Dosya:satır:** `tests/test_core.py:177-178`, `tests/test_core.py:190-191`; sözleşme `docs/contract.md:598`.

**Somut hata:** Bütün ölü-yürütücü testlerinde `active_pid` ya `NULL` ya da hiç canlı olmayan bir PID; hiçbir test gerçek bir çocuk süreç başlatıp `active_pid + active_pid_started_at` yazmıyor, `coordination/worktrees/...` klasörü oluşturmuyor. §6.2.1 adım 1, ölmüş yürütücünün hâlâ yaşayan çocuğunu `taskkill /F /T /PID` ile öldürmeyi ve worktree'yi temizlemeyi zorunlu kılıyor. Yalnız DB satırlarını çeviren bir çekirdek geçer; gerçekte yürütücü çökünce ajan çalışmaya devam eder.

**Öneri:** `python -c "import time; time.sleep(30)"` çocuğu başlat, PID + başlangıç zamanını `active_pid` alanlarına yaz, `runner_pid`'i ölü bir PID yap, `coordination/worktrees/T-r1-claude-a1/` oluştur, `reconcile` sonrası çocuğun kapandığını ve klasörün silindiğini doğrula. `taskkill` başarısız olursa sessiz yutulmadığını (iç hata/10) da sına.

#### Y-8 | `runner_started_at` eşleşmesi (Windows PID reuse) hiç sınanmıyor

**Dosya:satır:** `tests/test_core.py:177-178`, `tests/test_core.py:190-191`, `tests/test_core.py:201-202`; sözleşme `docs/contract.md:595-597`.

**Somut hata:** Bütün vakalar `runner_pid=2147483647` (ölü) + `2000-01-01T00:00:00Z` kullanıyor; PID zaten ölü olduğu için başlangıç zamanı karşılaştırması hiç devreye girmiyor. Yalnız `OpenProcess` çağıran bir çekirdek geçer. Windows PID yeniden kullanımında canlı ama başka bir süreç "yürütücü" sanılır; atama sonsuza kadar `RUNNING` kalır, `close`/`wait` kilitlenir.

**Öneri:** `runner_pid=os.getpid()` (canlı) + `runner_started_at='2000-01-01T00:00:00Z'` → kurtarılmalı/temizlenmeli; `runner_pid=os.getpid()` + gerçek başlangıç zamanı → dokunulmamalı. Bu iki test hiçbir süreç öldürmeden yapılabilir.

### Orta

#### O-1 | `status`'un salt-okunur olması sınanmıyor

**Dosya:satır:** `tests/test_core.py:192`; sözleşme `docs/contract.md:255`.

**Somut hata:** Yalnız `data["stale_assignments"]` okunuyor. §3.10 "veritabanında hiçbir yazma işlemi yapmaz (`mode=ro`)" diyor. `status` sırasında görünüm yazan, `last_error` güncelleyen veya bildirim tüketen bir çekirdek geçer.

**Öneri:** Ayrı bir bağlantıda `PRAGMA data_version` değerini `get_status` öncesi/sonrası oku (başka bağlantının commit'i bunu artırır) ve `state.db-wal` boyut/mtime'ını karşılaştır; ya da DB'yi `mode=ro` ile açan bir süreçte `status` çağır.

#### O-2 | `CommandResult.code`, `error`, `stdout_line` ve çoğu `data` alanı hiç doğrulanmıyor

**Dosya:satır:** `tests/test_core.py:14-15`, `tests/test_cli.py:22-23`; sözleşme `docs/contract.md:63-66` ve §3'teki bütün çıktı satırları.

**Somut hata:** `check()` yalnız `exit_code` ve `ok`'u, CLI ise `exit_code/ok/command`'ı doğruluyor. `code` (ör. `EXIT_CONFLICT`), `error`, `stdout_line` (`LOCKED`, `PASSED`, `REVIEW_RESULT`, `WAKE`, `STATUS`, `CREATED`, `RECONCILED`, `INITIALIZED`, `AGENT`, `CHECK`) ve JSON `data` anahtarları sınanmıyor. 5'i `EXIT_OK` olarak eşleyen, `stdout_line`'ı boş bırakan veya `init` için `data` döndürmeyen bir çekirdek geçer.

**Öneri:** `check()` çıkış kodu → kod adı eşlemesini ve `stdout_line` regex'ini doğrulasın; her komut için sözleşmedeki JSON `data` anahtarları ve metin satırı ayrıca sınansın.

#### O-3 | `pass` düzeltme turu (A2) ve negatif yolları eksik

**Dosya:satır:** `tests/test_core.py:57-66`, `tests/test_core.py:97-100`; sözleşme `docs/contract.md:172`, `docs/contract.md:180-192`.

**Somut hata:** `REVIEWED` sonrası yalnız "aynı commit → 5" ve `--to-user` commit uyuşmazlığı var; yeni commit ile `--to-review` çağrısının `N+1` turunu açması hiç sınanmıyor. Ayrıca açıklamalı etiket → 4, `--expected-round` uyuşmazlığı → 5, çok satırlı `--summary` → 2, yazar olmayan ajan → 5, `INCOMPLETE` turdan `--to-user` → 5 vakaları yok. Düzeltme turu açamayan bir çekirdek geçer.

**Öneri:** `REVIEWED` sonrası yeni commit at, `pass --to-review` → `rounds` (N+1, REVIEWING), yeni `review_assignments`, `turn_role=REVIEWERS`; negatifleri tabloyla ekle. Etiket için `git tag -a` kullan.

#### O-4 | Tıkalı `REVIEWING` turundan `close` ve denetim kaydı eksik

**Dosya:satır:** `tests/test_core.py:52`, `tests/test_core.py:85`, `tests/test_core.py:128`, `tests/test_core.py:76`; sözleşme `docs/contract.md:300-301`.

**Somut hata:** §3.12'deki "`REVIEWING` ama `RUNNING` yok → tur `INCOMPLETE`, kalan `PENDING`'ler `SKIPPED`, görev `CLOSED`" yolu hiç sınanmıyor. `close` bu durumda 5 dönen bir çekirdek geçer. `audit_log` yalnız `reassign` için (`test_core.py:76`) doğrulanıyor; `allow/configure/close/reopen/unlock --force` denetim satırları yok.

**Öneri:** Zorunlu inceleyeni `SKIPPED/FAILED` bırakıp turu `REVIEWING`'de tut, sonra `close` → 0, tur `INCOMPLETE`, `PENDING` yok, `audit_log` satırı; `reopen` yanlış durumda → 5, `REVIEWING` sırasında `reassign` → 5.

#### O-5 | Doğrulama tablosunun 16 satırından yalnız 11'i, bazıları kısmi sınanıyor

**Dosya:satır:** `tests/test_reports.py:14-28`; sözleşme `docs/contract.md:543-560`.

**Somut hata:** Eksikler: satır 2 (`CANCELLED`), satır 5 (`DIRTY_WORKTREE`), satır 6 (başlıkta `:` olmayan satır), satır 10/11 (40-hex olmayan commit/tree), satır 13 (`provider` uyuşmazlığı; yalnız `locality` deneniyor), satır 14 (negatif/ondalık `duration_ms`), satır 15 (onay bekleyen plan metni), satır 16 (`VERDICT: NO_FINDINGS` + gövdede bulgu; `## Findings` eksik). Bunları atlayan bir doğrulayıcı geçer.

**Öneri:** 16 satırı tablo odaklı, her biri tek hata kodu ve `normalized_markdown` ile sına; özellikle 5 ve 2'yi çekirdek testleriyle birlikte kur.

#### O-6 | `empty_output` sözleşmede tanımsız; test bir yorumu dayatıyor

**Dosya:satır:** `tests/test_process.py:55-60`; sözleşme `docs/contract.md:548`, `docs/contract.md:666`; yazar notu `tasks/I04.md:39`.

**Somut hata:** Sözleşme yalnız `empty_output: bool` diyor. Test "stdout boş, stderr dolu → `empty_output=True`" bekliyor; I12'nin mevcut kodu `False` üretiyor (I04.md:39). Bu, bilerek başarısız bırakılan iki süreç testinden biri. Sorun, I12'nin yanlış olması değil, testin sözleşmede olmayan bir kararı kodlamasıdır; I04.md:25 "eksik/çelişki görürsen kullanıcıya sor" diyor.

**Öneri:** Kullanıcıdan `empty_output` tanımını (yalnız stdout mu, stdout+stderr mi) sözleşmeye eklemesini iste. O gelene kadar testi `@unittest.expectedFailure` + gerekçe ile işaretle veya `stdout == ''` / `stderr != ''` alanlarını ayrı doğrula; `empty_output` üzerinden sözleşme dışı bir yargı verme.

#### O-7 | Dış Job Object testi I12'nin iç çağrı biçimine bağlı

**Dosya:satır:** `tests/outer_runner.py:29-35`, `tests/test_process.py:34-53`; sözleşme `docs/contract.md:603-611`.

**Somut hata:** Test, `AssignProcessToJobObject`'i `vars(process)` içindeki DLL nesnelerine ve `ctypes.windll.kernel32`'e isimle yamalayarak duraklatıyor. I12 kernel32'yi yardımcı içinde taze bir `WinDLL` ile açarsa, çağrıyı başka bir adla sararsa veya önbelleğe alınmış bir bound method kullanırsa yama tutmaz; yürütücü normal biter ve test "runner exited before assignment" ile **yanlış negatif** verir. Sözleşme bu iç biçimi dayatmıyor; I04.md:21 testlerin çekirdeğin iç koduna göre değil sözleşmeye göre yazılmasını istiyor.

**Öneri:** Sözleşmeye test için bir dikiş (ör. `run_process`'e enjekte edilebilir `assign_to_job` çağrısı) eklenmesini öner ya da testi yalnız genel `ctypes.WinDLL` nesnesini değil, I12'nin belgelenmiş tek `assign` yardımcısını yamalayacak biçimde kur. Ayrıca `tests/windows.py:17`'deki tek 1 sn beklemeyi sınırlı bir yeniden deneme döngüsüne çevir.

#### O-8 | Testler geliştiricinin global Git ayarlarından etkileniyor

**Dosya:satır:** `tests/support.py:18-22`, `tests/support.py:65-71`.

**Somut hata:** Yalnız `user.name`, `user.email`, `commit.gpgSign` sabitleniyor; `core.autocrlf`/`core.eol`, `core.hooksPath`, `init.templateDir`, `safe.directory` ve global `core.excludesFile` miras alınıyor. `core.autocrlf=input` olan bir makinede satır 69'daki CRLF fixture'ı `git add` sırasında LF'e çevrilir, çalışma kopyası CRLF kalır ve `test_tools.py:20` "temiz" beklentisi düşer. Bu, I04'ün "her makinede tekrarlanabilir" hedefiyle çelişir.

**Öneri:** Bütün git çağrılarına `-c core.autocrlf=false -c core.hooksPath=<boş dizin>` ekle veya alt süreç ortamında `GIT_CONFIG_GLOBAL`/`GIT_CONFIG_NOSYSTEM`'i geçici bir dosyaya yönlendir; `init.templateDir`'i boşalt. CRLF fixture'ını bu ayarla birlikte açıkça kur.

#### O-9 | CLI `init`/v1 çakışma ve `SPAWNED` guard kapsamı dar

**Dosya:satır:** `tests/test_cli.py:26-42`; sözleşme `docs/contract.md:90-102`, `docs/contract.md:21`.

**Somut hata:** `KOMMUNAI_SPAWNED=1` yalnız `init` için sınanıyor; §1.5'teki `agents`, `new`, `lock`, `unlock`, `pass`, `review`, `reconcile`, `close`, `reopen`, `reassign` için test yok. Ayrıca mevcut `RULES.md`'nin ezilmemesi, `.gitignore` birleştirmesi, `.gitattributes` içeriği, `coordination/` var + `state.db` yok → 5, `.lock` → 5, kurulu projede `init --allow-agents` → 5, `--migrate-v1`, `EXIT_NOT_INITIALIZED (3)`, geçersiz kimlik → 2, platform → 10 sınanmıyor. Yalnız `init`'te guard uygulayan veya `RULES.md`'yi ezen bir çekirdek geçer.

**Öneri:** Guard'ı her komut için tablo odaklı sına; init çakışmalarını sentinel dosya içerikleriyle kur; v1 açık/kapalı görev ve `.lock` vakalarını ekle; `status`/`agents list` için 3, geçersiz `TASK-ID` için 2, `sys.platform` taklidi için 10.

#### O-10 | Çekirdek/CLI/rapor testleri hiç çalıştırılmamış; 5 sn / 12 sn çelişkisi riskli

**Dosya:satır:** `tests/test_core.py:40`, `tests/support.py:42`, `tests/support.py:51`, `tasks/I04.md:40`.

**Somut hata:** Yazar da kabul ediyor: çekirdek, CLI ve rapor testleri henüz hiçbir uygulamaya karşı koşmadı (modüller yok). `test_tools` bu turda 6/6 geçti, ama çekirdek yolu hâlâ koşulmadı. Statik olarak görülen risk: `run_review(..., timeout_sec=5)` ile çağrılıyor, ama `paused` kancaları 12 sn'ye kadar bekletiyor. Çekirdek `--timeout`'u sürücü çağrısı etrafında bir bekçi ile uygularsa (makul bir okuma), duraklatılan inceleme iptal edilir ve testler yanlış nedenle düşer. Ayrıca `paused`'ın `finally` içindeki `result.result(timeout=8)` gövdedeki asıl assertion'ı gölgeleyebilir.

**Öneri:** Çekirdek hazır olunca tam takımı koş; `run_review` süre aşımını 30 sn yap veya kancaların sürücü zaman aşımının dışında durakladığını açıkça belgele. `paused`'ı, özgün özniteliği geri yükleyecek ve gövde hatasını maskelemeyecek biçimde düzelt.

#### O-11 | `reconcile`/`status` JSON sayaçları ve görev alanları sınanmıyor

**Dosya:satır:** `tests/test_core.py:181-182`, `tests/test_core.py:194`, `tests/test_cli.py:42`; sözleşme `docs/contract.md:259-290`.

**Somut hata:** `reconcile` sonucunun beş sayacı (`recovered_assignments`, `cleaned_late_assignments`, `notifications_dispatched`, `notifications_uncertain`, `views_rendered`) hiç okunmuyor; `status` yalnız `stale_assignments` ve boş `tasks` ile sınanıyor. Hep sıfır dönen bir çekirdek geçer. `WAKE`/`STATUS` JSON alanları da yok.

**Öneri:** Her sayaç için bilinen bir senaryo kur ve tam değeri doğrula; `status` için `lock`, `pending_notifications`, `uncertain_notifications` ve görev alanlarının (`title`, `current_round`, `round_state`, `turn_role`, `mandatory_*`, `optional_*`, `late_optional`) tamamını sına.

#### O-12 | İsteğe bağlı kabul ve `reported` model yolu yok

**Dosya:satır:** `tests/support.py:172-173`, `tests/test_core.py:96`; sözleşme `docs/contract.md:510-512`, `docs/contract.md:809-813`.

**Somut hata:** `FakeDriver` her zaman `model_source='requested'` döndürüyor; "reported" ve görünümdeki "verified" biçimi hiç sınanmıyor. İsteğe bağlı inceleyen hiçbir testte zorunlu bariyerden **önce** kabul edilmiyor (hep `PENDING→SKIPPED` veya `RUNNING→CLOSED_LATE`); bu yüzden `optional_accepted`, `optional=<J>/<O>` ve isteğe bağlı `ACCEPTED` görünümü sınanmıyor.

**Öneri:** İsteğe bağlı ajanı önce çalıştırıp (`review('gemini')`), sonra zorunluyu çalıştır; `optional_accepted=1` ve görev görünümünü doğrula. `real_model` + `model_source='reported'` döndüren bir sürücüyle "verified" biçimini sına.

#### O-13 | İnceleme worktree yolunun adı, HEAD'i ve silinmesi doğrulanmıyor

**Dosya:satır:** `tests/support.py:136-174`, `tests/test_core.py` (tamamı); sözleşme `docs/contract.md:232-233`.

**Somut hata:** `FakeDriver` `req.worktree_dir`'i kullanıyor ama testler yolun `coordination/worktrees/<TASK>-r<round>-<agent>-a<attempt>` olduğunu, `HEAD == commit_sha` / `HEAD^{tree} == tree_sha` doğrulandığını veya teslimden sonra silindiğini kontrol etmiyor. Worktree sızdıran bir çekirdek geçer.

**Öneri:** `driver.calls` üzerinden yolu doğrula, `git rev-parse HEAD` ile commit'i karşılaştır; başarı, ret ve `reconcile` sonrası klasörün silindiğini sına.

### Düşük

#### D-1 | `test_pause_and_race` sözleşmeyi değil yardımcıyı sınıyor

**Dosya:satır:** `tests/test_tools.py:45-49`.

**Somut hata:** `race(threading.get_ident, threading.get_ident)` iki farklı thread kimliği üretildiğini doğruluyor; bu, eşzamanlılık yardımcısının testi, çekirdeğin değil. Gerçek yarışlar `test_core`'da; bu satır yanlış bir "yarış kapsandı" izlenimi veriyor.

**Öneri:** Bu assertion'ı kaldır veya yerine sözleşmeye ait gerçek bir eşzamanlılık kontrolü koy (ör. iki bağlantının `BEGIN IMMEDIATE` sırası).

#### D-2 | `console.py` 120 sn'lik beklemenin yalnız bir anını ölçüyor

**Dosya:satır:** `tests/console.py:24-30`, `tests/console.py:37-38`; `tests/README.md:7`.

**Somut hata:** `BEGIN IMMEDIATE` t=3 sn'de alınıp hemen geri bırakılıyor; "120 saniye beklerken kilit yok" iddiasının yalnız o anı kanıtlanıyor. `119 <= elapsed <= 130` toleransı, uygulama 118,9 sn'de dönerse gereksiz yere düşer. Ayrıca `confirm` modunun gerçekten kod sorduğu ve kodu kabul ettiği otomatik doğrulanmıyor (doğası gereği elle).

**Öneri:** Bekleme boyunca birkaç saniyede bir `BEGIN IMMEDIATE` denemesi yap (veya son anda bir kez), süre toleransını `118–132` yap ve ölçümü sözleşmedeki 120 sn sınırına göre raporla.

#### D-3 | 4 sn'lik marj ve tek 1 sn'lik `exited` beklemesi kırılgan

**Dosya:satır:** `tests/test_process.py:76-81`, `tests/windows.py:17`.

**Somut hata:** Uzun çocuk 4 sn uyuyor; `assertFalse(done)` kısa süreç döndükten sonra yapılıyor. Yüklü bir makinede 4 sn'lik pencere darsa test yanlış düşer. `exited()` kilitten sonra tek sefer 1 sn bekliyor; yavaş kapanan süreçte yanlış negatif verir.

**Öneri:** Uzun çocuğun süresini 10 sn'ye çıkar; `exited()`'i sonlu bir döngüyle (ör. 5×200 ms) bekle.

#### D-4 | `test_check_fixture` boş olmayan proje deposunu ve artık dosya bırakıyor

**Dosya:satır:** `tests/test_tools.py:35-43`.

**Somut hata:** Sözleşme `check`'in izole ve boş bir geçici depoda çalışmasını istiyor; test `self.root`'u (commit'li, CRLF dosyalı) veriyor. Döngünün son adımı `BREACHED` olduğu için `fake-write` depoda kalıyor; sıra değişirse önceki `VERIFIED` beklentileri düşer.

**Öneri:** Her durum için taze geçici depo kullan ve `fake-write`'ı temizle; testin yalnız `FakeDriver` sözleşmesini (dört anahtar) sınadığını adında/yanında belirt.

#### D-5 | CRLF/UTF-8/BOM iddiaları bayt düzeyinde değil

**Dosya:satır:** `tests/test_cli.py:38`, `tests/test_core.py:209`; sözleşme `docs/contract.md:5`.

**Somut hata:** `Path.read_text()` evrensel satır sonu çevirisi yaptığı için `AGENTS.md` LF'e çevrilse bile test geçer. Yalnız iki yeniden üretilen görünümde `b"\r"` aranıyor; `RULES.md`, görev görünümü, rapor görünümü ve `AGENTS.md` için BOM/UTF-8/LF bayt denetimi yok.

**Öneri:** Üretilen her dosyayı `read_bytes()` ile oku; `b"\r"` ve `b"\xef\xbb\xbf"` yokluğunu, UTF-8 çözülebilirliğini doğrula.

#### D-6 | `paused()` gövde hatasını maskeleyebilir ve özniteliği `None`'a çeviriyor

**Dosya:satır:** `tests/support.py:36-55`.

**Somut hata:** `finally` içindeki `result.result(timeout=8)` gövdedeki assertion hatasından sonra çalışır ve kendi hatasını (ör. `TimeoutError`) onun yerine yükseltebilir. `setattr(driver, stage, None)` özgün değeri değil `None`'ı geri koyar; iç içe/art arda kullanımda kancayı kaybeder.

**Öneri:** Özgün değeri sakla ve geri yükle; gövde hatasını korumak için sonucu gövdede topla, `finally`'de yalnız serbest bırak ve hatayı yeniden fırlatma.

#### D-7 | `run_check` fixture'ı `BREACHED` durumunda dosyayı bırakıyor

**Dosya:satır:** `tests/support.py:107-111`.

**Somut hata:** `run_check` her çağrıda `fake-write` oluşturuyor ve silmiyor; `test_check_fixture` döngüsü sıraya bağımlı hale geliyor.

**Öneri:** Her çağrının başında dosyayı sil veya testte her durum için taze depo kullan.

## Sınanmayan önemli sözleşme kuralları (özet)

| Sözleşme kuralı | Mevcut test | Bulgu |
|---|---|---|
| §3.8 izin/model/yerellik/`BREACHED` kapıları | yok (hep `confirm_fn=True`, hepsi `allowed=1`) | Y-1 |
| §5.2 satır 5 `DIRTY_WORKTREE` | yalnız `FakeDriver` alanı | Y-2 |
| §3.3 `check` / `check --all` / nesil koruması | yok | Y-3 |
| §3.4 mevcut görev dosyası/DB çakışması | yok | Y-4 |
| §5.1 `REVIEWED_COMMIT` beyanı | yok (fixture'da satır yok) | Y-5 |
| §6.2.3 `SENT` / `notification_id` / etiket | kısmi (yalnız satır oluşumu) | Y-6 |
| §6.2.1 sahipsiz çocuğu öldürme + worktree temizliği | yok (`active_pid=NULL`) | Y-7 |
| §6.2.1 `runner_started_at` / PID reuse | yok (hep ölü PID) | Y-8 |
| §3.10 `status` salt-okunur | yok | O-1 |
| §2 `code`/`error`, §3 `stdout_line` ve `data` | yok | O-2 |
| §3.7 A2 düzeltme turu, etiket, expected-round | kısmi | O-3 |
| §3.12 tıkalı `REVIEWING` → `close`, audit satırları | yok | O-4 |
| §5.2 satır 2, 5, 6, 10-16 | kısmi (11 vaka) | O-5 |
| §3.1/§1 v1 geçişi, `RULES.md` koruma, `.gitignore` | yok | O-9 |
| §1.5 `SPAWNED` guard (init dışındaki komutlar) | yok | O-9 |
| §3.9 `wait` zaman aşımı → 9 | yok | O-2 |
| §2 desteklenmeyen platform → 10 | yok | O-9 |
| §7.2 `render_task_markdown` / `render_review_markdown` tam biçim | kısmi (iki alt dize) | O-12, O-13 |
| §4.2 şema kısıtları (`CHECK`, FK, tekil kabul indeksi) | yok (yalnız kolon okuma) | Y-4, O-5 |

## Denenmeyenler ve yapılmayanlar (Kural 21)

- `python -B -m unittest tests.test_tools` **denendi**: 6/6 geçti, çıkış 0 (yukarıdaki shim ile). Ham komut bu ortamda ACL nedeniyle `setUpClass` aşamasında düşüyor; shimsiz sonuç alınamadı.
- Tam takım (`python -B -m unittest discover`), `test_core`, `test_cli`, `test_reports`, `test_process`'in I12'ye karşı koşumu, canlı ajan testleri, gerçek 120 saniyelik konsol onayı, PowerShell/Git Bash karşılaştırması ve hızlı takım süresi (< 1 dk) denenmedi.
- `git status --porcelain` çalıştırıldı; çıktı yalnız `?? tasks/I04-reviews/`. Çalışma ağacında commit'li değişiklik yok; bu rapor dışında izlenen dosya değişmedi.
- Çekirdek (`core.py`), `reports.py` ve `process.py` bu commit'te yok (`src/kommunai/` altında yalnız `types.py`, boş `__init__.py` ve `.gitkeep` var); bu yüzden testlerin çoğu davranışa karşı koşulamadı. `test_tools` yalnız fixture ve yardımcı katmanı sınıyor. `test_process.py` için I12'nin eski koduna karşı koşum da denenmedi (I04.md:38'deki sonuç yazar beyanıdır).
- İki süreç testinin bilerek başarısız olduğu bilgisi kabul edildi; ancak O-6'daki `empty_output` farkının test yorumundan mı I12 kodundan mı kaynaklandığı kullanıcı kararı gerektirir.
- Başka I04 inceleme raporu okunmadı (Kural 12); bu klasörde yok.

## Sonuç

Round 1 için sonuç **temiz değil: FINDINGS**. Takım, kapsadığı yollarda doğru ve değerli; özellikle bariyer, kör inceleme, geç teslim ve yarış testleri korunmalı. Ancak Y-1 – Y-8 kapatılmadan "test takımı çekirdeği denetliyor" denemez: bu sekiz boşluk, güvenlik ve veri kaybı ile ilgili kuralları (yetki, yazma engeli, kirli kopya, v1 dosyası, beyan edilen commit, bildirim, sahipsiz süreç, PID reuse) tamamen kanıtsız bırakıyor. O-6 ise testin sözleşmede olmayan bir kararı dayatmasıdır; düzeltmesi kullanıcı kararına bağlıdır. Önerilen sıra: Y-1, Y-2, Y-4 (güvenlik/veri), Y-5, Y-3, Y-6, Y-7, Y-8; ardından O-1, O-3, O-4, O-9 ve kalan orta maddeler. Çekirdek geldiğinde tam takım en az bir kez gerçek uygulamaya karşı koşulup sonucu bu rapora eklenmelidir.
