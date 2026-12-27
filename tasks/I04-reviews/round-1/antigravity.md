---
task_id: I04
round: 1
agent: agy
model: gemini
model_source: requested
provider: google
locality: cloud
commit: 62cc289c282b06519cc0520bfef3224c3385581f
tree: 05cb5676ee9964624d6a8ba4ead5f1cdcb190186
duration_ms: 240000
exit_code: 0
termination_reason: COMPLETED
verdict: FINDINGS
---

## Summary
Model Display: gemini (unverified / dogrulanmadi)
Sonuc: **FINDINGS** (3 HIGH, 3 MEDIUM, 1 LOW).

`tests/` takimi temiz, yalnizca Python standart kutuphanesiyle, UTF-8 (BOM'suz) + LF ve ASCII uyumlu yazilmis; `src/kommunai/types.py` sozlesme §7.1 ile bayt duzeyinde eslesiyor (`4100` bayt) ve `src/kommunai/__init__.py` bos. Eszamanli `lock`/`pass`/rapor yarislari, canli yurutucu varken `reconcile` (§6.2.2(a)), kor inceleme gizliligi, PID oncesi/sonrasi tur kapanisi (Codex R6-1/R6-2), dis Job Object kurtarmasi (§6.2.2(d)) ve olu yurutucu kurtarmasi icin temel iskelet guclu.

Ancak incelemede (1) `FakeDriver.run_review` icinde `probe()` sonucunun yok sayilmasi nedeniyle sozlesme disi sentetik `COMPLETED` ciktisi uretilmesi, (2) guvenlik acisindan kritik `check` / `BREACHED` / `UNVERIFIED` / `config_generation` / `require_local` kurallarinin cekirdek testlerinde hic sinanmamasi, (3) 2. tur (`REVIEWED -> REVIEWING`), tikali `REVIEWING` kapatma, `PENDING` istege bagli -> `SKIPPED`, yetim canli cocuk (`active_pid`) oldurme, `DIRTY_WORKTREE` / `CANCELLED`, v1 gecis korumasi ve `reports.py` / `process.py` temel kurallarinin eksik kalmasi gibi yanlis bir cekirdegin gecebilmesine yol acacak onemli aciklar tespit edildi.

### Ne Denendi / Ne Denenmedi
- **Denendi:**
  - `RULES.md`, `docs/plan.md`, `docs/decisions.md`, `docs/contract.md`, `tasks/I04.md`, `tests/README.md`, `src/kommunai/types.py` ve `tests/` altindaki tum dosyalar (`__init__.py`, `support.py`, `windows.py`, `outer_runner.py`, `console.py`, `test_tools.py`, `test_core.py`, `test_cli.py`, `test_process.py`, `test_reports.py`) satir satir sozlesmeye karsi incelendi.
  - `src/kommunai/types.py` dosyasinin `docs/contract.md` §7.1 kod blogu ile bayt eslesmesi ve `tests/` dosyalarinin LF / BOM / ASCII durumu betikle dogrulandi.
  - PowerShell uzerinde `python -B -m unittest tests.test_tools`: 6/6 gecti (`6.779s`, cikis kodu `0`, Python `3.13.14`).
  - Git Bash uzerinde `python -B -m unittest tests.test_tools`: 6/6 gecti (`5.792s`, cikis kodu `0`).
- **Denenmedi:**
  - `test_core.py`, `test_cli.py`, `test_process.py`, `test_reports.py` (cekirdek, CLI, surec ve rapor modulleri bu commit'te henuz bulunmadigi icin calistirilmadi; talimat geregi bulgu sayilmadi).
  - `tests/console.py` gercek etkilesimli konsol (120 sn onay/zaman asimi) ve canli ajan suruculeri calistirilmadi.

## Findings

### [HIGH] 1. `FakeDriver.run_review`, `probe()` icindeki `CRASHED` sonucunu yok sayiyor ve `test_seal_before_pid_commit` hayalet `LATE_IGNORED` kaydini yakalamiyor
- **Konum:** `tests/support.py:107-174`, `tests/test_core.py:104-120`
- **Sozlesme:** `docs/contract.md` §6.1 adim 1, §6.2.2 adim 3, §7.2 (`run_process` baslatma hatasi)
- **Sorun:**
  - `test_seal_before_pid_commit` senaryosunda `claude` tur 1'i kapattiktan sonra `gemini` icin `req.on_process_start(info)` cagrilir; atama `CLOSED_LATE` oldugu icin `on_start` atamayi `SKIPPED` yapip istisna firlatir. §7.2 geregi `run_process`, istisnayi yakalar, askidaki cocugu `ResumeThread` cagirmadan sonlandirir ve `ProcessResult(exit_code=-1, ..., termination_reason="CRASHED", empty_output=True)` dondurur.
  - Buna ragmen `FakeDriver.run_review` (`tests/support.py:137-174`), `self.probe(req)` cagrisinin `self.finished` listesine yazdigi bu `CRASHED` sonucunu tamamen yok sayar ve ardindan `fault="ok"` ile sahte bir `ProcessResult(exit_code=0, ..., termination_reason="COMPLETED", empty_output=False)` ve gecerli bir `candidate_markdown` dondurur.
  - Bu durum iki yonlu soruna yol acar: (a) Surucu ciktisina bakarak §6.1 adim 1'i uygulayan sozlesmeye uyumlu bir cekirdek, hic baslatilmamis `SKIPPED` ajan icin `LATE_IGNORED` teslimi ve `late/<id>-gemini.md` dosyasi uretebilir; (b) `test_seal_before_pid_commit` ne `review_submissions` tablosunda `gemini` icin 0 kayit oldugunu / `late/` dosyasi olusmadigini ne de arka plandaki `self.review("gemini")` cagrisinin `CommandResult` cikis kodunu (`paused` donus degeri) kontrol eder. Ayni sekilde `test_seal_after_pid_commit:125` ve `test_stale_attempt_does_not_clear_new_claim:169` de arka plan `run_review` sonucunun `exit_code == 0` oldugunu dogrulamaz; `EXIT_INTERNAL` (10) donduren bozuk bir cekirdek testten gecebilir.
- **Oneri:** `FakeDriver.run_review`, `probe()` cagirildiysa ve `self.finished[-1].termination_reason != "COMPLETED"` ise gercek `ProcessResult` nesnesini ve `candidate_markdown=""` degerini dondurmelidir. `test_seal_before_pid_commit` icinde `review_submissions` tablosunda `gemini` kaydi (veya `late/` raporu) olusmadigi ve arka plan `run_review` sonucunun `exit_code == 0` oldugu dogrulanmalidir.

### [HIGH] 2. `check`, `BREACHED`/`UNVERIFIED` yazma engeli kaliciligi, `config_generation`, `require_local` ve `review` izin kapilari cekirdekte hic sinanmiyor
- **Konum:** `tests/test_core.py:17-27` (dosya geneli)
- **Sozlesme:** `docs/contract.md` §3.2, §3.3, §3.8, §4.2; `RULES.md` Kural 16, 19, 24
- **Sorun:**
  - `Contract.setUp()` her testte tum ajanlara `allow_unverified_write_block=True` verir ve `test_core.py` icinde `self.e.check_agents(...)` hic cagrilmaz (`test_tools.py` yalniz `FakeDriver.run_check` araci icin birim testi yapar).
  - Sonuc olarak asagidaki kritik guvenlik kurallarinin tamamini ihlal eden yanlis bir cekirdek tum testlerden gecer:
    1. `BREACHED` ajana `agents_allow(..., allow_unverified_write_block=True)` verildiginde SQLite `IntegrityError` yerine uygulama katmaninda `EXIT_PERMISSION_DENIED` (6) donmesi (§3.2).
    2. `agents_configure` veya `UNVERIFIED` bir `check` sonucunun onceki `BREACHED` durumunu temizlememesi; yalnizca `VERIFIED` `check` sonucunun `BREACHED` durumunu kaldirabilmesi; `agents_configure` sirasinda `VERIFIED -> UNVERIFIED`, `write_block_override = 0` ve `config_generation + 1` yapilmasi (§3.2, §3.3).
    3. `check` calisirken `agents_configure` (veya baska bir ihlal) ile `config_generation` degistiginde eski `VERIFIED`/`UNVERIFIED` sonucun `EXIT_CONFLICT` (5) ile atilmasi, ancak eski `BREACHED` sonucun her durumda kaydedilip `config_generation` artirmasi (§3.3).
    4. `check --all` cikis kodu onceligi (`6 > 9 > 7 > 5 > 0`) (§3.3).
    5. `run_review` ve `new_task` icinde `allowed == 0`, `configured_model == 'unknown'`, `require_local == '1'` (`cloud` engeli), istisnasiz `UNVERIFIED` ve `BREACHED` denetimi; zorunlu veya `--agent` secili ajan icin `EXIT_PERMISSION_DENIED` (6) ile hic ajan baslatmamasi, istege bagli ajan icin ise komutu durdurmadan `state = 'SKIPPED'` ve `last_error = 'PERMISSION_OR_CONFIG_DENIED'` yazmasi (§3.8).
- **Oneri:** `test_core.py` icine `check_agents` (eski `config_generation` yarisi ve `--all` onceligi dahil), `BREACHED` kaliciligi ve `require_local` / `unknown` / istege bagli `SKIPPED` izin kapilari icin ayri testler eklenmelidir.

### [HIGH] 3. Temel cekirdek durum gecisleri ve `reconcile` yetim surec temizligi test edilmiyor
- **Konum:** `tests/test_core.py:53-209`
- **Sozlesme:** `docs/contract.md` §3.7 (Yol A2), §3.8, §3.12, §4.3, §5.2 (satir 2, 5), §6.1, §6.2.1 (adim 1)
- **Sorun:** Asagidaki kurallari hatali uygulayan bir cekirdek mevcut testlerden gecebilir:
  1. **2. tur acma (`REVIEWED -> REVIEWING`, §3.7 Yol A2):** `test_core.py` yalniz 1. turu (`WRITING -> REVIEWING`), ayni commit reddini ve `reopen` (`INCOMPLETE -> WRITING`) yolunu sinar. `REVIEWED` durumundaki 1. turdan yeni bir commit ile `pass_turn(..., target="review", expected_round=1)` cagrilarak `current_round = 2` ve `rounds(T, 2, 'REVIEWING')` acilmasi hic test edilmemistir.
  2. **Zorunlu kapanista `PENDING` istege baglinin `SKIPPED` olmasi (§4.3, §6.1 adim 3):** `test_dead_runners_and_views:199-203` icinde `self.review("claude")` turu kapattiktan sonra `gemini` durumunun `SKIPPED` oldugu dogrulanmadan satir 203'te dogrudan `CLOSED_LATE` uzerine yazilir. `PENDING` istege baglilari `PENDING` birakan bir cekirdek yakalanmaz.
  3. **Tikali `REVIEWING` turunun `close_task` ile kapatilmasi (§3.12):** Hic `RUNNING` atama yokken (`PENDING` kalan, or. zorunlu ajan `BREACHED` oldugu icin tikanmis) `close_task` cagrisinin once `reconcile(task_id)` calistirip ardindan turu `INCOMPLETE`, kalan `PENDING` atamalari `SKIPPED` ve gorevi `CLOSED` yapmasi hic test edilmemistir.
  4. **`reconcile` ile canli yetim cocuk (`active_pid`) sonlandirma ve worktree temizligi (§6.2.1 adim 1):** Her iki olu yurutucu testi (`test_core.py:180, 193`) `active_pid = NULL` kullanir. Gercek bir alt surec baslatilip `runner_pid` olu birakildiginda `reconcile`'in canli `active_pid` surecini sonlandirdigi ve sahipsiz worktree'yi temizledigi sinanmiyor.
  5. **`DIRTY_WORKTREE`, `CANCELLED`, 2. denemede basari ve worktree temizligi (§3.8, §5.2):** `FakeDriver` `"cancel"` ve kirli agac desteklemesine ragmen `test_core.py` icinde `CANCELLED` veya `DIRTY_WORKTREE` reddi, 1. denemesi reddedilip 2. denemede `ACCEPTED` olan tekrar yolu, ana depo `HEAD` ilerlemisken detached worktree'nin kayitli `commit_sha`'da acilmasi ve inceleme bitince `coordination/worktrees/` altinin temizlenmesi sinanmiyor.
  6. **Eksik durum dogrulamalari:** `test_retry_barrier_and_reopen:163-165` icinde `reopen_task` sonrasi yalniz `rounds.state` kontrol edilir (`tasks.status == 'OPEN'`, `current_round == 2`, `turn_role == 'WRITER'`, `turn_owner == 'codex'`, `audit_log` kontrol edilmez). `test_dead_second_attempt_and_uncertain_notification` icinde `tasks.status == 'AWAITING_USER'`, `turn_role == 'USER'` ve `ROUND_INCOMPLETE` bildirimi kontrol edilmez.
  7. **Tek `run_review("T")` cagrisinda coklu ajan (`agent_id=None`):** `self.review()` filtresiz olarak yalniz tek ajanli `test_stale_attempt_does_not_clear_new_claim` testinde cagriliyor; tek `run_review` cagrisinin birden fazla zorunlu + istege bagli ajani paralel yurutmesi ve `CLOSED_LATE` istege bagliyi cikmadan beklemesi sinanmiyor.
- **Oneri:** Bu senaryolarin her biri icin `test_core.py` altinda dogrudan durum ve dosya sistemi dogrulamalari eklenmelidir.

### [MEDIUM] 4. `test_reports.py` kirilgan metin degistirme hatasi tasiyor ve `I10` dogrulama/gorunum kurallarinin buyuk kismini sinamiyor
- **Konum:** `tests/test_reports.py:1-31`
- **Sozlesme:** `docs/contract.md` §5.1, §5.2 (satir 6-16), §7.2 (`render_task_markdown`, `render_review_markdown`)
- **Sorun:**
  1. **Kirilgan `replace` hatasi (`tests/test_reports.py:19-29`):** `report.replace("1250", "999")` anahtar oneki olmadan calisir. Gecici Git deposundaki `self.sha` veya `self.tree` 40-hex degeri rastlantisal olarak `"1250"` alt dizisini icerdiginde `commit:`/`tree:` alani bozulur ve 14. satir (`INVALID_PROCESS_METRICS`) yerine 10./11. satir (`WRONG_COMMIT`/`WRONG_TREE`) tetiklenerek test rastgele basarisiz olur. Ayni riski onlemek icin `"duration_ms: 1250"`, `"model_source: requested"`, `"locality: cloud"`, `"termination_reason: COMPLETED"` gibi anahtar onekli degistirmeler kullanilmalidir.
  2. **Sinanmayan §5.2 kurallari:**
     - `verdict: NO_FINDINGS` gecerli durumu ve `verdict` / `## Findings` celiskisi (satir 16: `NO_FINDINGS` iken bulgu listesi veya `FINDINGS` iken bos/bulgu yok govdesi).
     - Onay bekleyen plan metni iceren govde ve eksik `## Findings` basligi (satir 15 `PLAN_OUTPUT_REJECTED`).
     - Bos `model:` (satir 12), hatali/bos `provider:` (satir 13), negatif/tamsayi olmayan `duration_ms` (satir 14), 40-hex disi `commit`/`tree` (satir 10-11), CRLF giris ve birden fazla hata ayni anda varken oncelik sirasi.
     - Gecerli durumda `result.verdict == "FINDINGS"`, `result.error_code is None` ve `model_source: reported` yolu hic kontrol edilmiyor.
  3. **`render_review_markdown` ve `render_task_markdown` dogrudan test edilmiyor:** Kural 13 istisnasi (`requested` icin `Model Display: <model> (unverified / dogrulanmadi)` yazilmasi, `reported` icin yazilmamasi), `render_task_markdown` icinde `- Review <agent_id>` alfabetik sirasi ve `state == 'REVIEWING'` iken rapor satirlarinin gizlenmesi sinanmiyor.
- **Oneri:** `test_reports.py` icindeki degistirmeler anahtar onekli yapilmali; §5.2'deki kalan kontrol dallari, oncelik sirasi, `model_source: reported` ve `render_*_markdown` ciktilari ayri testlerle sinanmalidir.

### [MEDIUM] 5. `test_process.py`, zaman asimi / iptal surec agaci sonlandirmasini, `NON_ZERO_EXIT` ve `AssignProcessToJobObject` hatasini sinamiyor
- **Konum:** `tests/test_process.py:1-82`, `tests/outer_runner.py:29-35`
- **Sozlesme:** `docs/contract.md` §6.2.2 (b), §7.2 (`process.py`)
- **Sorun:**
  - `run_process` icin `timeout_sec` asimi (`timed_out=True`, `termination_reason="TIMEOUT"`) ve `cancel_event` iptali (`termination_reason="CANCELLED"`) **torun (grandchild) surec** ile birlikte sinanmiyor; yalniz dogrudan cocugu oldurup torun sureci kaciran bir `I12` uygulamasi testten gecer.
  - `NON_ZERO_EXIT` (`exit_code != 0`, `timed_out=False`), `stdin_text` iletimi, `pid` / `started_at_iso` / `duration_ms` alanlari, gecersiz calistirilabilir dosya baslatma hatasi (`CRASHED`/`-1`) ve §6.2.2(b)'de acikca anilan `AssignProcessToJobObject` hatasi sinanmiyor.
  - Ayrica `tests/outer_runner.py:29-35`, `AssignProcessToJobObject` fonksiyonunu `ctypes.windll.kernel32` ve `kommunai.process` modul duzeyi nitelikleri uzerinden yamaliyor; `I12` Win32 sarmalayicisini ayri bir alt modulde veya fonksiyon icinde `ctypes.WinDLL("kernel32")` ile tutarsa bu kanca tetiklenmeyebilir.
- **Oneri:** `test_process.py` dosyasina torun surecli `TIMEOUT` ve `CANCELLED` agac temizligi, `NON_ZERO_EXIT`, `stdin_text`, gecersiz komut baslatma hatasi ve `AssignProcessToJobObject` hata testi eklenmelidir.

### [MEDIUM] 6. v1 gecis korumasi, `KOMMUNAI_SPAWNED` komut kapsami, `confirm_fn=False` reddi, CLI metin/JSON zarfi ve `pass`/`wait`/`reassign` kenar durumlari sinanmiyor
- **Konum:** `tests/test_cli.py:1-42`, `tests/test_core.py`
- **Sozlesme:** `docs/contract.md` §0, §1, §1.5, §1.6, §2, §3.1, §3.4, §3.6, §3.7, §3.9, §3.12, §6.1
- **Sorun:**
  1. **v1 gecis ve dosya koruma kurallari (§1, §3.1, §3.4):** `state.db` olmadan mevcut `coordination/` klasorunde `--migrate-v1` olmadan `init` reddi (`EXIT_CONFLICT`=5), `coordination/.lock` varken `init` reddi (5), `--migrate-v1` ile acik v1 gorevinde red (5) / kapali v1 gorevinde basari ve ayni `TASK-ID` ile `new_task` reddi (5), kurulu projede `init --allow-agents` reddi (5), mevcut `coordination/RULES.md` ve `coordination/.gitignore` iceriginin ezilmemesi hic test edilmiyor.
  2. **`KOMMUNAI_SPAWNED=1` kapsami (§1.5):** `test_cli.py:25` yalniz `init` komutunu dener; diger 10 yasakli komut (`agents`, `new`, `lock`, `unlock`, `pass`, `review`, `reconcile`, `close`, `reopen`, `reassign`) ile izinli salt-okunur `status`/`wait` komutlari denenmiyor.
  3. **CLI cikti zarfi ve hata kodlari (§2):** `test_cli.py`, JSON zarfinda `code` ve `error` alanlarini, `--json` olmadan metin ciktisi / `stderr` `ERROR [<CODE_NAME>]: <message>` bicimini, `init` oncesi `EXIT_NOT_INITIALIZED` (3) ve gecersiz `task_id` / cok satirli `--summary` icin `EXIT_USAGE` (2) durumlarini dogrulamiyor. Ek olarak `test_cli.py:21-22`, `agents allow` icin `envelope["command"] == "agents"` bekliyor; sozlesme §2 alt komut adinin `"agents"` mi `"agents allow"` mu olacagini acikca kilitlemedigi icin I02/I04 uyumu kontrol edilmelidir.
  4. **Kullanici onay reddi (`confirm_fn=False`, §1.6, §3.1, §3.2, §3.6, §3.12):** `test_core.py` her zaman `confirm_fn=lambda _: True` kullanir; onay reddedildiginde `init --allow-agents`, `agents_allow`, `agents_configure`, `unlock --force-by-user`, `close`, `reopen`, `reassign` komutlarinin veritabanini degistirmeden `EXIT_PERMISSION_DENIED` (6) dondugu sinanmiyor.
  5. **Diger sinanmayan kenar kurallar:**
     - `pass_turn`: aciklamali etiket (annotated tag) SHA'sinda `EXIT_NOT_FOUND` (4, §3.7), buyuk harf hex SHA (`EXIT_USAGE`=2), yanlis `expected_round` (5), cok satirli `summary` (2).
     - `new_task` / `reassign_task`: yazarin `optional_reviewers` icinde olmasi (Kural 9), `--core` gorevde yazar veya zorunlu inceleyenin `effective_family == 'other'` olmasi (Kural 10, §3.4), kilitliyken veya `REVIEWING` turundayken `reassign_task` reddi (5).
     - `wait_turn`: zaman asiminda `EXIT_TIMEOUT` (9), `--for writer` icin `--agent` eksikliginde `EXIT_USAGE` (2), yazarin `AWAITING_USER`/`CLOSED` durumunda uyanmasi.
     - Bozuk veya kirli worktree ile gelen gec istege bagli raporun `ROUND_ALREADY_CLOSED:<hata_kodu>` yazip `late/` dosyasi olusturmamasi (§6.1 adim 1) ve `CLOSED_LATE` uzerine eski `attempt_count`/`claim_token` geldiginde sahiplik alanlarinin temizlenmemesi.
     - `unlock_task` baskasinin kilidinde red ve `--force-by-user` + `audit_log`; `agents_list` ve `agents_bind`.
- **Oneri:** `test_cli.py` ve `test_core.py` bu sozlesme kenar durumlarini (ozellikle v1 korumasi, `KOMMUNAI_SPAWNED` matrisi, `confirm_fn=False` ve `pass_turn`/`wait_turn` sinirlari) kapsayacak sekilde genisletilmelidir.

### [LOW] 7. Test yardimcilarinda kucuk dayaniklilik ve uyum ayrintilari
- **Konum:** `tests/support.py:124, 146`, `tests/console.py:30-35`, `tests/windows.py:4-5`
- **Sorun:**
  1. `tests/support.py:124`: `FakeDriver.probe`, `req.timeout_sec` yerine sabit `4` saniye verir. `test_seal_after_pid_commit` icinde `on_start` (`after_pid`) duraklatilmisken ana is parcacigi `self.review("claude")` (git worktree olusturma/silme) + `wait_turn` + `close_task` calistirir; `run_process` sureyi `on_start` oncesinden olcerse veya disk yavassa `4s` dar gelip rastgele zaman asimina dusebilir.
  2. `tests/support.py:146`: `fault == "crash"` icin `code = 1` veriliyor; sozlesme §7.2 `CRASHED` icin `exit_code = -1` tanimlar (ikisi de `!= 0` oldugundan §5.2 satir 3 sonucu degismez ama `-1` sozlesmeye daha sadik olur).
  3. `tests/console.py:33-34`: `finally` blogunda `proc.kill()` sonrasi `proc.wait(timeout=5)` cagrilmiyor; zaman asimi halinde Windows'ta `state.db` acik kalip `TemporaryDirectory` temizliginde `PermissionError` olusabilir. Ayrica `confirm` modu `allowed = 1` ve `audit_log` kaydini dogrulamiyor.
  4. `tests/windows.py:4-5`: `kernel.OpenProcess.argtypes` tanimlanmamis; 64-bit Windows'ta `(wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)` olarak acikca belirtilmesi daha guvenlidir.
- **Oneri:** Bu dort kucuk yardimci iyilestirmesi bir sonraki turda uygulanabilir.
