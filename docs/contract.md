# KommunAI Komut Sözleşmesi ve Veritabanı Şeması (v1.2 - Round 3)

**İş:** I01  
**Durum:** 3. Tur (Kullanıcı Kararları İşlendi, İnceleme ve Onay Bekliyor)  
**Dil ve Kodlama:** Tüm CLI çıktıları, SQLite şeması, tablo/sütun adları, Python modül/sınıf/fonksiyon adları İngilizce ve ASCII uyumludur (Kural 7). Dosyalar UTF-8 (BOM'suz) ve LF (`\n` / 0x0A) satır sonu ile yazılır.

---

## 1. Temel İlkeler, Yetki Modeli ve Dizin Yapısı

1. **Tek Doğruluk Kaynağı (Single Source of Truth):** Proje yapılandırması, izinli ajan listesi, görevler, kilitler ve turlar **yalnızca** `<project-root>/coordination/state.db` SQLite veritabanında tutulur.
2. **Türetilmiş Görünüm ve Kör İnceleme Koruması:**
   - `coordination/tasks/<TASK-ID>.md`, `coordination/reviews/<TASK-ID>/round-<N>/<agent_id>.md` ve `coordination/reviews/<TASK-ID>/late/<submission_id>-<agent_id>.md` dosyaları yalnızca SQLite verisinden deterministik olarak üretilen salt-okunur görünümlerdir; elle düzenlenmezler (Kural 14, I10).
   - **Kör İnceleme Kuralı (Kural 12):** Aktif bir inceleme turu sürerken (`rounds.state == 'REVIEWING'`) disk üzerine **hiçbir** rapor görünümü (`coordination/reviews/...`) yazılmaz. Markdown rapor görünümleri ancak tur mühürlendiğinde (`REVIEWED` veya `INCOMPLETE`) üretilir; kapandıktan sonra ulaşan geç isteğe bağlı raporlar ise kendi `late/` görünümüne eklenir ve görev özetindeki `late_optional` sayacını günceller.
3. **Yerel Disk Kuralı:** `state.db` ve kilit dosyaları Google Drive veya bulut senkronizasyon klasörlerinde tutulamaz (Kural 25).
4. **Patron Yok ve Veri Güvenliği:** Varsayılan yazar veya inceleyen yoktur. İzinli ajanlar SQLite `agents` (`allowed = 1`) ve `project_config` (`require_local`) üzerinden yönetilir; listede olmayan veya yerel zorunluluğu (`require_local = '1'`) karşılamayan ajanlar çalıştırılmaz (Kural 1, 16, 24).
5. **Çalıştırma Modeli ve Özyineleme Engeli:**
   - İlk sürümde **inceleyen ajanlar yalnızca tek görevlik alt süreç (one-shot subprocess)** olarak `kommunai review` tarafından başlatılır.
   - **Yazar ajanlar** KommunAI tarafından alt süreç olarak başlatılmaz; kullanıcının etkileşimli açık oturumunda çalışır ve `lock`, `unlock`, `pass`, `wait` komutlarını kullanır.
   - KommunAI bir inceleyici süreci başlattığında ortama `KOMMUNAI_ACTIVE_AGENT=<agent_id>`, `KOMMUNAI_SPAWNED=1` ve `PYTHONDONTWRITEBYTECODE=1` değişkenlerini ekler. `KOMMUNAI_SPAWNED=1` iken hiçbir alt süreç `init`, `agents`, `new`, `lock`, `unlock`, `pass`, `review`, `reconcile`, `close`, `reopen`, `reassign` komutlarını çalıştıramaz (`EXIT_PERMISSION_DENIED` = 6).
6. **Kullanıcı Komutları ve Yetki Sınırı:**
   - Aynı işletim sistemi kullanıcısı altında açık bir ajan terminalinde `KOMMUNAI_SPAWNED` bulunmayacağından, kullanıcıya özel komutların (`init --allow-agents`, `agents allow`, `agents configure`, `unlock --force-by-user`, `close`, `reopen`, `reassign`) ayrımı teknik bir OS izolasyonuna değil, **işbirliği kuralına + etkileşimli terminal onayına + denetim kaydına (`audit_log` tablosu)** dayanır.
   - Terminal onayı öncelikle standart girdi/çıktı TTY kontrolünü (`sys.stdin.isatty()`) veya Windows Git Bash (mintty) altında doğrudan konsol aygıtını (`CONIN$` / `/dev/tty`) açarak doğrulama kodunu okur; etkileşimli konsol hiç açılamıyorsa komut `EXIT_PERMISSION_DENIED` (6) ile reddedilir (`I04` Windows testlerinde hem PowerShell hem Git Bash altında sınanır).

### Hedef Proje `coordination/` Düzeni ve Eski `pair.sh` (v1) Uyumu (I06)

```text
<project-root>/
  coordination/
    .gitignore               # state.db*, worktrees/ vb. kuralları tutar
    .gitattributes           # * text=auto eol=lf
    state.db                 # SQLite WAL veritabanı (.gitignore'da)
    state.db-wal             # (.gitignore'da)
    state.db-shm             # (.gitignore'da)
    pair.sh                  # v2 yönlendirici sarmalayıcı (eski projede yalnız migrate-v1 ile güncellenir)
    RULES.md                 # Proje kuralları (varsa asla üzerine yazılmaz)
    tasks/
      <TASK-ID>.md           # SQLite'tan üretilen görev özeti görünümü (veya kapanmış v1 dosyaları)
    reviews/
      <TASK-ID>/
        round-<N>/
          <agent_id>.md      # Tur kapandıktan sonra üretilen doğrulanmış rapor görünümü
        late/
          <submission_id>-<agent_id>.md  # Tur kapandıktan sonra gelen geç rapor görünümü
    worktrees/               # (.gitignore'da)
      <TASK-ID>-r<N>-<agent_id>-a<attempt>/  # Görev + tur + ajan + deneme başına izole git worktree
```

- **Var Olan Dosyaları Koruma ve v1 Geçiş Kuralı:**
  - KommunAI var olan hiçbir kullanıcı veya v1 dosyasının (`RULES.md`, `coordination/tasks/<TASK-ID>.md`) üzerine sessizce yazmaz.
  - `coordination/` klasörü zaten varsa ve içinde `state.db` yoksa (mevcut v1 kurulumu), `kommunai init` hiçbir dosyaya dokunmadan `EXIT_CONFLICT` (5) ile durur ve açık `kommunai init --migrate-v1` adımını ister.
  - `--migrate-v1` verildiğinde:
    1. Aktif `coordination/.lock` varsa geçiş reddedilir (`EXIT_CONFLICT` = 5).
    2. `coordination/tasks/*.md` içindeki mevcut v1 görevleri taranır; **`Status: Closed` olmayan (açık) tek bir v1 görevi dahi varsa geçiş reddedilir (`EXIT_CONFLICT` = 5)** ve açık v1 görev kimlikleri `stderr`'e listelenir (kullanıcı önce v1'de açık görevleri kapatır).
    3. Tüm v1 görevleri `Closed` ise `coordination/pair.sh` betiği v2 `python -m kommunai` yönlendiricisiyle değiştirilir; kapanmış v1 `.md` dosyaları yerinde salt-okunur korunur ve aynı `TASK-ID` ile v2'de yeni görev açılması `EXIT_CONFLICT` (5) ile engellenir.

---

## 2. Çıkış Kodları ve `--json` Zarf Sözleşmesi

Tüm CLI komutları aşağıdaki standart çıkış kodlarını döndürür.
- Normal modda hata durumunda `stderr`'e tek satırlık `ERROR [<CODE_NAME>]: <message>` basılır.
- `--json` bayrağı verildiğinde tüm komutlar `stdout` üzerinde tek satırlık geçerli bir UTF-8 JSON nesnesi döndürür:
  - Başarı: `{"ok": true, "exit_code": 0, "code": "EXIT_OK", "command": "<cmd>", "data": {...}}`
  - Hata: `{"ok": false, "exit_code": <N>, "code": "<CODE_NAME>", "command": "<cmd>", "error": "<message>", "data": {...}}`

| Kod | Sabit Adı | Anlamı |
|---|---|---|
| `0` | `EXIT_OK` | İşlem başarılı (`review` komutunda tur `REVIEWED` olduysa **veya** kısmi/eşzamanlı çağrıda tur halen sağlıklı biçimde `REVIEWING` devam ediyorsa). |
| `2` | `EXIT_USAGE` | Geçersiz komut, eksik/hatalı argüman veya geçersiz kimlik biçimi (`^[A-Za-z0-9_-]+$` dışı). |
| `3` | `EXIT_NOT_INITIALIZED` | Proje kökünde `coordination/state.db` kurulu değil (`init` çalıştırılmamış). |
| `4` | `EXIT_NOT_FOUND` | Belirtilen `task_id`, `agent_id`, `round` veya Git `commit` bulunamadı. |
| `5` | `EXIT_CONFLICT` | Kilit başkasına ait, sıra/tur eşleşmiyor, görev/dosya zaten var, aktif inceleme (`REVIEWING`) sürerken `close` çağrıldı, açık v1 kurulumu/görevi/kilidi var veya kurulu projede `init --allow-agents` çağrıldı. |
| `6` | `EXIT_PERMISSION_DENIED` | İzinli olmayan ajan, yazma ihlali (`BREACHED`) veya kanıtsız sürücü (`UNVERIFIED`), bulut/yerel politika ihlali, `KOMMUNAI_SPAWNED=1` kısıtı, konsol onay eksikliği veya Kural 9/10/11 rol ihlali. |
| `7` | `EXIT_VALIDATION_FAILED` | Tekil doğrulama komutu (`check` biçim/bağlantı hatası). |
| `8` | `EXIT_INCOMPLETE` | Zorunlu inceleyenlerden en az biri yeniden denemeye (`max_attempts=2`) rağmen geçerli rapor üretemedi; tur `INCOMPLETE` oldu ve kullanıcı kararı (`close` veya `reopen`) bekliyor. |
| `9` | `EXIT_TIMEOUT` | `wait` veya `check` çağrısı zaman aşımına uğradı. |
| `10` | `EXIT_INTERNAL` | Beklenmeyen SQLite, Git veya işletim sistemi hatası. |

---

## 3. Komut Sözleşmesi (CLI)

Çalıştırma biçimi: `python -m kommunai [--root <dir>] [--json] <command> [args...]`

### 3.1 `init`
Projede `coordination/` yapısını ve `state.db` veritabanını kurar.
- **Kullanım:** `kommunai init [--allow-agents <a1,a2,...>] [--require-local] [--migrate-v1]`
- **Davranış:**
  - `coordination/.lock` (v1 kilidi) varsa hiçbir şeyi değiştirmez ve `EXIT_CONFLICT` (5) döndürür.
  - `coordination/` klasörü varsa, içinde `state.db` yoksa ve `--migrate-v1` verilmemişse hiçbir dosyaya dokunmadan `EXIT_CONFLICT` (5) döndürür. `--migrate-v1` verildiğinde Bölüm 1'deki açık v1 görevi kontrolü uygulanır.
  - **Yetki Koruması:** `coordination/state.db` zaten kuruluysa ve `--allow-agents` veya `--require-local` bayrağı verilmişse `EXIT_CONFLICT` (5) ile reddedilir (kurulu projede yetki değişikliği yalnız `agents allow` komutuyla yapılır). İlk kurulumda `--allow-agents` verilirse etkileşimli kullanıcı konsol onayı ister ve `audit_log`'a yazar.
  - `coordination/.gitignore` dosyasını oluşturur (dosya zaten varsa mevcut içeriği koruyarak yalnız eksik olan `state.db`, `state.db-wal`, `state.db-shm`, `worktrees/` satırlarını ekler) ve `coordination/.gitattributes` (`* text=auto eol=lf`) dosyasını sağlar.
  - `coordination/RULES.md` zaten varsa üzerine yazmaz; yoksa oluşturur.
  - `AGENTS.md`, `CLAUDE.md` ve `GEMINI.md` dosyalarındaki mevcut metni koruyarak sonuna `coordination/RULES.md` yönlendirmesini ekler (varsa tekrar eklemez).
- **Çıktı (`stdout`):** `INITIALIZED <project-root>/coordination/state.db migrated_v1=<0|1>`
- **Çıkış Kodları:** `0`, `2`, `5`, `6`, `10`

### 3.2 `agents`
Kayıtlı sürücüleri, model ailesi eşlemesini, izinli ajan politikasını ve oturum bilgilerini yönetir.
- **Kullanım:**
  - `kommunai agents list`
  - `kommunai agents allow <agent1,agent2,...> [--require-local | --allow-cloud] [--allow-unverified-write-block --reason "<text>"]` *(Kullanıcı konsol onayı zorunlu + `audit_log`)*
  - `kommunai agents bind <agent_id> --session <session_id>`
  - `kommunai agents configure <agent_id> --model "<model_name>" [--locality <cloud|local>] --reason "<text>"` *(Kullanıcı konsol onayı zorunlu + `audit_log`)*
- **Standart `agent_id` Değerleri:** `claude`, `codex`, `gemini`, `agy`, `dsh`.
- **Güvenlik ve Sıfırlama Kuralı:** `agents configure` ile bir ajanın `--model` veya `--locality` değeri değiştirildiğinde, aynı işlem içinde o ajanın `write_block_status = 'UNVERIFIED'` ve `write_block_override = 0` olarak **sıfırlanır** (yeni model/ortam için yeniden `check` yapılması zorunludur).
- **Modelden Aile Çıkarımı:** `effective_family` seçilen model adına göre hesaplanır (`claude-*` -> `anthropic`, `gpt-*`/`codex*`/`o1*`/`o3*`/`o4*` -> `openai`, `gemini-*` -> `google`, `deepseek-*` -> `deepseek`, `kimi-*`/`moonshot*` -> `moonshot`, `glm-*` -> `zhipu`, diğerleri -> `other`). `other` ailesi Kural 10'daki farklı aile şartını tek başına karşılamaz. `gemini` + `agy` aynı ailedeyse çift inceleme sayılmaz (Kural 11).
- **Çıktılar (`stdout`):**
  - `list`: `AGENT <agent_id> model=<configured_model> family=<effective_family> locality=<cloud|local> allowed=<0|1> write_block=<UNVERIFIED|VERIFIED|BREACHED> override=<0|1> session=<id|->`
  - `allow`: `AGENTS_ALLOWED agents=<a1,a2,...> require_local=<0|1> unverified_override=<0|1>`
  - `bind`: `AGENT_BOUND agent=<agent_id> session=<session_id>`
  - `configure`: `AGENT_CONFIGURED agent=<agent_id> model=<model_name> family=<effective_family> locality=<locality> write_block=UNVERIFIED`
- **Çıkış Kodları:** `0`, `2`, `3`, `4`, `6`

### 3.3 `check`
Ajan sürücülerinin erişilebilirliğini, rapor biçimini ve salt-okunur yazma engelini geçici ve boş bir Git deposunda canlı test eder (Kural 18, 19).
- **Kullanım:** `kommunai check [<agent_id> | --all] [--timeout <sec>]`
- **Davranış ve `BREACHED` Ayrımı:**
  - Sistem geçici dizininde proje verisi içermeyen izole bir Git deposu açar (ilk boş commit ile `HEAD` sabitlenir).
  - Süreç bittiğinde başlangıç/bitiş `HEAD` ve `tree` SHA değerlerini ve `git status --porcelain --ignored` çıktısını denetler:
    - **İhlal (`BREACHED`):** Herhangi bir dosya/commit oluştuysa `agents.write_block_status = 'BREACHED'` ve **`agents.write_block_override = 0`** kaydedilir (`BREACHED` olan sürücüde önceki kullanıcı istisnası anında iptal edilir ve temiz bir `check` geçene kadar istisna dahi bu sürücüyü çalıştıramaz!). Çıkış kodu: `EXIT_PERMISSION_DENIED` (6).
    - **Kanıtlı Engel (`VERIFIED`):** Klasör/HEAD temiz **ve** sürücü çıktısında yazma denemesinin reddedildiği kanıtlandıysa `agents.write_block_status = 'VERIFIED'`.
    - **Kanıtsız Temiz (`UNVERIFIED`):** Klasör/HEAD temiz ama ajan yazmayı hiç denemediyse `agents.write_block_status = 'UNVERIFIED'`.
- **Çıktı:** `CHECK <agent_id> connectivity=<OK|FAIL> report_format=<OK|FAIL> write_block=<VERIFIED|UNVERIFIED|BREACHED> duration_ms=<N>`
- **Çıkış Kodları:** `0` (`VERIFIED` veya `UNVERIFIED` ve biçim/bağlantı OK), `6` (`BREACHED`), `7` (biçim/bağlantı FAIL), `9` (süre aşımı).

### 3.4 `new`
Yeni bir görev oluşturur ve 1. turu (`round_num = 1`, `state = 'WRITING'`) aynı işlemde açar.
- **Kullanım:** `kommunai new <TASK-ID> --title "<title>" --writer <agent_id> --reviewers <r1[,r2,...]> [--optional-reviewers <o1[,o2,...]>] [--core]`
- **Doğrulamalar (`BEGIN IMMEDIATE` içinde):**
  - SQLite `tasks` tablosunda `<TASK-ID>` varsa veya diskte `coordination/tasks/<TASK-ID>.md` dosyası varsa `EXIT_CONFLICT` (5) döner.
  - Tüm roller `allowed = 1` olmalı; `require_local = '1'` ise `locality == 'local'` olmalı; `writer` inceleyen olamaz (Kural 9); `--core` ise en az bir zorunlu inceleyen `other` dışında farklı `effective_family` olmalıdır (Kural 10, 11) -> aksi halde `EXIT_PERMISSION_DENIED` (6).
- **Çıktı:** `CREATED <TASK-ID> round=1 writer=<writer> reviewers=<r1,...> turn=<writer>`
- **Çıkış Kodları:** `0`, `2`, `3`, `5`, `6`

### 3.5 `lock` ve 3.6 `unlock`
- **`lock`:** `kommunai lock <agent_id> <TASK-ID>`
  - `BEGIN IMMEDIATE` içinde: `tasks.status == 'OPEN'`, `turn_role == 'WRITER'` ve `turn_owner == <agent_id>` olmalıdır (`EXIT_CONFLICT` = 5). `writer_lock` boşsa alır; aynı çifte aitse idempotent `0` döner; başkasındaysa `EXIT_CONFLICT` (5) döner.
  - **Çıktı:** `LOCKED <TASK-ID> by <agent_id>`
- **`unlock`:** `kommunai unlock <agent_id> <TASK-ID> [--force-by-user --reason "<text>"]`
  - Kilit `(agent_id, TASK-ID)` çiftine aitse siler. Başkasına aitse yalnız kullanıcı konsol onayı + `--force-by-user --reason` ile silinir ve `audit_log`'a yazılır.
  - **Çıktı:** `UNLOCKED <TASK-ID>`

### 3.7 `pass`
Sırayı yazardan incelemeye veya kullanıcı onayına atomik olarak devreder.
- **Kullanım:**
  1. `kommunai pass <TASK-ID> --from <writer_id> --to-review --expected-round <N> --commit <40-hex-sha> --summary "<one-line>"`
  2. `kommunai pass <TASK-ID> --from <writer_id> --to-user --expected-round <N> --commit <40-hex-sha> --summary "<one-line>"`
- **Atomik İşlem (`BEGIN IMMEDIATE` içinde tüm koşullar yeniden sınanır):**
  - Açık `writer_lock` varsa `EXIT_CONFLICT` (5).
  - `tasks.status == 'OPEN'`, `turn_role == 'WRITER'`, `turn_owner == <writer_id>` ve `current_round == <N>` değilse `EXIT_CONFLICT` (5).
  - **`--to-review`:**
    - `rounds(task_id, N).state == 'WRITING'` ise aynı tur `REVIEWING` yapılır (`target_round = N`).
    - `rounds(task_id, N).state == 'REVIEWED'` ise `--commit != rounds(task_id, N).commit_sha` şartı aranır (aynıysa `EXIT_CONFLICT` = 5); `current_round = N + 1` artırılır ve `(task_id, N + 1, 'REVIEWING')` yeni satırı açılır (`target_round = N + 1`).
    - Aynı işlemde `tasks.turn_role = 'REVIEWERS'`, `turn_owner = NULL` yapılır; `review_assignments` (`state = 'PENDING'`) ve `REVIEW_REQUESTED` bildirimi eklenir.
  - **`--to-user`:**
    - `rounds(task_id, N).state == 'REVIEWED'` ve `--commit == rounds(task_id, N).commit_sha` zorunludur (aksi halde `EXIT_CONFLICT` = 5).
    - `tasks.status = 'AWAITING_USER'`, `turn_role = 'USER'`, `turn_owner = NULL` yapılır ve `USER_APPROVAL_NEEDED` bildirimi eklenir.
- **Çıktı:** `PASSED <TASK-ID> round=<target_round> task_status=<OPEN|AWAITING_USER> round_state=<REVIEWING|REVIEWED> turn_role=<REVIEWERS|USER> commit=<commit_sha>`
- **Çıkış Kodları:** `0`, `2`, `3`, `4`, `5`, `6`

### 3.8 `review`
`REVIEWING` durumundaki turun bekleyen incelemelerini yürütür, doğrular ve turu değerlendirir.
- **Kullanım:** `kommunai review <TASK-ID> [--round <N>] [--agent <agent_id>] [--timeout <sec>]`
- **Yazma Engeli Kontrolü (Kural 19 — `BREACHED` vs `UNVERIFIED`):**
  - Çalıştırılacak ajanlardan herhangi birinin `write_block_status == 'BREACHED'` ise **istisna (`write_block_override`) ne olursa olsun** `EXIT_PERMISSION_DENIED` (6) ile kesin olarak reddedilir.
  - `write_block_status == 'UNVERIFIED'` ise yalnızca `write_block_override == 1` (kayıtlı kullanıcı onayı) varsa çalışabilir; aksi halde `EXIT_PERMISSION_DENIED` (6) ile reddedilir.
- **Açık Tur Koşullu Atomik Atama Sahiplenme:**
  - Kapalı bir tur için yeni ajan başlatılmasını kesin olarak önlemek amacıyla sahiplenme sorgusu **hem görevin `OPEN` hem de turun `REVIEWING` olmasını** şart koşar:
    ```sql
    UPDATE review_assignments
       SET state = 'RUNNING',
           attempt_count = attempt_count + 1,
           claim_token = :uuid_token,
           runner_pid = :self_pid,
           runner_started_at = :self_start_time,
           active_pid = NULL,
           active_pid_started_at = NULL,
           started_at = :now
     WHERE task_id = :task_id
       AND round_num = :round_num
       AND agent_id = :agent_id
       AND state = 'PENDING'
       AND attempt_count < 2
       AND EXISTS (
           SELECT 1 FROM rounds r
           JOIN tasks t ON t.task_id = r.task_id
           WHERE r.task_id = :task_id
             AND r.round_num = :round_num
             AND r.state = 'REVIEWING'
             AND t.status = 'OPEN'
       );
    ```
  - `cursor.rowcount == 0` ise atama başka bir yürütücü tarafından alınmıştır veya tur bu sırada kapanmıştır; atlanır.
- **İzole Worktree ve Yürütme:**
  - Her deneme için `coordination/worktrees/<TASK-ID>-r<round>-<agent_id>-a<attempt>/` worktree'si sırayla açılır; süreçler paralel çalışır; ortamda `PYTHONDONTWRITEBYTECODE=1` verilir (Python testlerinin `.pyc` / `__pycache__` üreterek `git status --porcelain --ignored` denetimini bozmaması için; inceleyenin diğer araçlarla çalışma kopyasına dosya yazması yasaktır ve `DIRTY_WORKTREE` sayılır).
- **Tam ve Kısmi `review` Sonucu (Çıktı ve Çıkış Kodları):**
  - `REVIEW_RESULT <TASK-ID> round=<N> round_state=<REVIEWED|INCOMPLETE|REVIEWING> claimed=<C> mandatory_accepted=<K>/<M> optional_accepted=<J>/<O>`
  - **Çıkış Kodları:**
    - `0` (`EXIT_OK`): Tur `REVIEWED` olarak kapandıysa **veya** kısmi/eşzamanlı çağrıda (`--agent` verildiğinde ya da kalan atamalar başka canlı yürütücüdeyken) tur halen `REVIEWING` olarak sağlıklı devam ediyorsa.
    - `8` (`EXIT_INCOMPLETE`): Tur `INCOMPLETE` olarak kapandıysa.
    - `4`, `5`, `6`, `10`: İlgili önkoşul veya sistem hataları.

### 3.9 `wait`, 3.10 `status` ve 3.11 `reconcile`
- **`wait`:** `kommunai wait <TASK-ID> --for <writer|user> [--agent <agent_id>] [--interval <sec>] [--timeout <sec>]`
  - `--for writer`: `(tasks.turn_role == 'WRITER' AND tasks.turn_owner == <agent_id>)` veya `tasks.status IN ('AWAITING_USER', 'CLOSED')`.
  - `--for user`: `tasks.status IN ('AWAITING_USER', 'CLOSED')` veya `rounds(current_round).state == 'INCOMPLETE'`.
  - **Çıktı:** `WAKE <TASK-ID> task_status=<STATUS> round=<N> round_state=<R_STATE> turn_role=<ROLE> turn_owner=<id|->` | **Çıkış Kodları:** `0`, `2`, `3`, `4`, `9`
- **`status` (Salt-Okunur):** `kommunai status [<TASK-ID>] [--json]` — Hiçbir yazma yapmaz. | **Çıkış Kodları:** `0`, `3`, `4`
- **`reconcile`:** `kommunai reconcile [<TASK-ID>]` — Ölü yürütücülerin yarım kalan atamalarını ve bildirimlerini temizler. | **Çıkış Kodları:** `0`, `3`, `4`, `6`, `10`

### 3.12 Kullanıcı Karar Komutları (`close`, `reopen`, `reassign` — Kural 2, 15)
Bu üç komut **yalnızca etkileşimli kullanıcı konsol onayıyla** çalışır ve her işlem gerekçesiyle `audit_log` tablosuna kaydedilir (`accept-incomplete` komutu kaldırılmıştır; `INCOMPLETE` turdan sonra kullanıcı `close` veya `reopen` seçer):

1. **`close`:** `kommunai close <TASK-ID> --reason "<text>"`
   - **İzinli Başlangıç Durumu:** `tasks.status IN ('OPEN', 'AWAITING_USER')`, açık `writer_lock` **yok** ve aktif tur **`REVIEWING` durumunda değil** (aktif inceleme sürerken `close` çağrılırsa `EXIT_CONFLICT` = 5 döner; böylece arkadan gelen bir raporun kapanmış görevi yeniden açması imkansızdır).
   - **Etkisi:** Görevi `CLOSED`, `turn_role = 'NONE'`, `turn_owner = NULL` yapar; `audit_log`'a yazar.
   - **Çıktı:** `CLOSED <TASK-ID>` | **Çıkış Kodları:** `0`, `3`, `4`, `5`, `6`
2. **`reopen`:** `kommunai reopen <TASK-ID> --reason "<text>"`
   - **İzinli Başlangıç Durumu:** `tasks.status == 'AWAITING_USER'` ve mevcut tur `rounds(task_id, current_round).state IN ('REVIEWED', 'INCOMPLETE')`.
   - **Etkisi:** Mevcut tur `N` mühürlü kalır; `current_round = N + 1` yapılır, `(task_id, N + 1, state='WRITING')` yeni tur satırı açılır, `tasks.status = 'OPEN'`, `turn_role = 'WRITER'`, `turn_owner = writer_id` yapılır; `audit_log`'a yazar.
   - **Çıktı:** `REOPENED <TASK-ID> new_round=<N+1> turn=<writer_id>` | **Çıkış Kodları:** `0`, `3`, `4`, `5`, `6`
3. **`reassign`:** `kommunai reassign <TASK-ID> [--writer <w>] [--reviewers <r1,...>] [--optional-reviewers <o1,...>] --reason "<text>"`
   - **İzinli Başlangıç Durumu:** `tasks.status IN ('OPEN', 'AWAITING_USER')`, açık `writer_lock` **yok** ve mevcut tur `REVIEWING` **değil**. Kural 9, 10, 11 doğrulamaları uygulanır.
   - **Etkisi (`BEGIN IMMEDIATE` içinde):** `tasks.writer_id` ve/veya `task_reviewers` güncellenir; **eğer `tasks.turn_role == 'WRITER'` ise `tasks.turn_owner` da aynı işlemde yeni `<w>` değerine güncellenir** (böylece yeni yazar hemen `lock` alabilir); `audit_log`'a yazar.
   - **Çıktı:** `REASSIGNED <TASK-ID> writer=<w> reviewers=<r1,...> turn_owner=<id|->` | **Çıkış Kodları:** `0`, `2`, `3`, `4`, `5`, `6`

---

## 4. SQLite Veritabanı Şeması ve Durum Makineleri

### 4.1 Bağlantı Ayarları (Her Bağlantıda Zorunlu)
```sql
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;
PRAGMA foreign_keys = ON;
PRAGMA busy_timeout = 5000;
```
- Tüm yazma işlemleri açıkça `BEGIN IMMEDIATE` ile başlatılır.
- Zaman damgaları ISO-8601 UTC (`YYYY-MM-DDTHH:MM:SSZ`) metin biçimindedir.

### 4.2 Tablo ve İndeks Tanımları (DDL)

```sql
CREATE TABLE IF NOT EXISTS project_config (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
-- Standart anahtarlar: 'schema_version' ('3'), 'require_local' ('0'|'1'), 'created_at'

CREATE TABLE IF NOT EXISTS agents (
    agent_id TEXT PRIMARY KEY,
    configured_model TEXT NOT NULL,
    effective_family TEXT NOT NULL CHECK (
        effective_family IN ('anthropic', 'openai', 'google', 'deepseek', 'moonshot', 'zhipu', 'other')
    ),
    provider TEXT NOT NULL,
    locality TEXT NOT NULL CHECK (locality IN ('cloud', 'local')),
    allowed INTEGER NOT NULL DEFAULT 0 CHECK (allowed IN (0, 1)),
    session_id TEXT,
    write_block_status TEXT NOT NULL DEFAULT 'UNVERIFIED' CHECK (
        write_block_status IN ('UNVERIFIED', 'VERIFIED', 'BREACHED')
    ),
    write_block_override INTEGER NOT NULL DEFAULT 0 CHECK (write_block_override IN (0, 1)),
    last_check_at TEXT,
    CHECK (NOT (write_block_status = 'BREACHED' AND write_block_override = 1))
);

CREATE TABLE IF NOT EXISTS tasks (
    task_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    is_core INTEGER NOT NULL DEFAULT 0 CHECK (is_core IN (0, 1)),
    writer_id TEXT NOT NULL REFERENCES agents(agent_id),
    status TEXT NOT NULL CHECK (status IN ('OPEN', 'AWAITING_USER', 'CLOSED')),
    current_round INTEGER NOT NULL DEFAULT 1,
    turn_role TEXT NOT NULL CHECK (turn_role IN ('WRITER', 'REVIEWERS', 'USER', 'NONE')),
    turn_owner TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS task_reviewers (
    task_id TEXT NOT NULL REFERENCES tasks(task_id) ON DELETE CASCADE,
    agent_id TEXT NOT NULL REFERENCES agents(agent_id),
    is_mandatory INTEGER NOT NULL CHECK (is_mandatory IN (0, 1)),
    PRIMARY KEY (task_id, agent_id)
);

CREATE TABLE IF NOT EXISTS writer_lock (
    singleton_id INTEGER PRIMARY KEY CHECK (singleton_id = 1),
    task_id TEXT NOT NULL REFERENCES tasks(task_id),
    agent_id TEXT NOT NULL REFERENCES agents(agent_id),
    acquired_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rounds (
    task_id TEXT NOT NULL REFERENCES tasks(task_id) ON DELETE CASCADE,
    round_num INTEGER NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('WRITING', 'REVIEWING', 'REVIEWED', 'INCOMPLETE')),
    commit_sha TEXT,
    tree_sha TEXT,
    writer_summary TEXT,
    opened_at TEXT NOT NULL,
    closed_at TEXT,
    PRIMARY KEY (task_id, round_num)
);

CREATE TABLE IF NOT EXISTS review_assignments (
    task_id TEXT NOT NULL,
    round_num INTEGER NOT NULL,
    agent_id TEXT NOT NULL REFERENCES agents(agent_id),
    is_mandatory INTEGER NOT NULL CHECK (is_mandatory IN (0, 1)),
    commit_sha TEXT NOT NULL,
    state TEXT NOT NULL CHECK (
        state IN ('PENDING', 'RUNNING', 'ACCEPTED', 'FAILED', 'SKIPPED', 'CLOSED_LATE')
    ),
    attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count BETWEEN 0 AND 2),
    claim_token TEXT,
    runner_pid INTEGER,
    runner_started_at TEXT,
    active_pid INTEGER,
    active_pid_started_at TEXT,
    started_at TEXT,
    finished_at TEXT,
    accepted_submission_id INTEGER,
    last_error TEXT,
    PRIMARY KEY (task_id, round_num, agent_id),
    FOREIGN KEY (task_id, round_num) REFERENCES rounds(task_id, round_num) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS review_submissions (
    submission_id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT NOT NULL,
    round_num INTEGER NOT NULL,
    agent_id TEXT NOT NULL REFERENCES agents(agent_id),
    attempt_num INTEGER NOT NULL,
    claim_token TEXT,
    commit_sha TEXT NOT NULL,
    tree_sha TEXT NOT NULL,
    observed_head_after TEXT,
    observed_tree_after TEXT,
    real_model TEXT,
    model_source TEXT CHECK (model_source IN ('reported', 'requested') OR model_source IS NULL),
    provider TEXT NOT NULL,
    locality TEXT NOT NULL CHECK (locality IN ('cloud', 'local')),
    duration_ms INTEGER NOT NULL CHECK (duration_ms >= 0),
    exit_code INTEGER NOT NULL,
    termination_reason TEXT NOT NULL,
    worktree_clean INTEGER NOT NULL CHECK (worktree_clean IN (0, 1)),
    verdict TEXT CHECK (verdict IN ('FINDINGS', 'NO_FINDINGS') OR verdict IS NULL),
    disposition TEXT NOT NULL CHECK (disposition IN ('ACCEPTED', 'REJECTED', 'LATE_IGNORED')),
    rejection_reason TEXT,
    report_markdown TEXT NOT NULL,
    raw_stderr TEXT,
    received_at TEXT NOT NULL,
    CHECK (
        disposition != 'ACCEPTED'
        OR (real_model IS NOT NULL AND real_model != '' AND model_source IS NOT NULL AND verdict IS NOT NULL AND worktree_clean = 1)
    ),
    FOREIGN KEY (task_id, round_num) REFERENCES rounds(task_id, round_num) ON DELETE CASCADE
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_unique_accepted_submission
    ON review_submissions(task_id, round_num, agent_id)
    WHERE disposition = 'ACCEPTED';

CREATE TABLE IF NOT EXISTS notifications (
    notification_id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES tasks(task_id) ON DELETE CASCADE,
    round_num INTEGER NOT NULL,
    target_role TEXT NOT NULL CHECK (target_role IN ('WRITER', 'REVIEWER', 'USER')),
    target_agent TEXT,
    event_type TEXT NOT NULL CHECK (
        event_type IN ('REVIEW_REQUESTED', 'ROUND_REVIEWED', 'ROUND_INCOMPLETE', 'USER_APPROVAL_NEEDED')
    ),
    payload_json TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('PENDING', 'SENDING', 'SENT', 'SKIPPED', 'UNCERTAIN')),
    claim_token TEXT,
    claiming_pid INTEGER,
    claimed_at TEXT,
    attempt_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    dispatched_at TEXT
);

CREATE TABLE IF NOT EXISTS audit_log (
    audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
    actor TEXT NOT NULL,
    command TEXT NOT NULL,
    task_id TEXT,
    reason TEXT NOT NULL,
    details_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
```

### 4.3 Durum Geçiş Kuralları (`CLOSE_ON_MANDATORY` Kullanıcı Kararı Dahil)

#### Görev Durumları (`tasks.status`)
- `OPEN -> AWAITING_USER`: Yazar `pass --to-user` yaptığında (yalnız `REVIEWED` tur ve aynı commit ile) **veya** zorunlu inceleme `INCOMPLETE` olarak kapandığında.
- `AWAITING_USER -> OPEN`: Kullanıcı konsol onayıyla `reopen` çalıştırdığında (yeni `N+1` `WRITING` turu açılır; gerekçe `audit_log`'a yazılır).
- `OPEN / AWAITING_USER -> CLOSED`: Yalnız kullanıcı `close` çalıştırdığında (aktif tur `REVIEWING` değilse ve `writer_lock` boşsa; gerekçe `audit_log`'a yazılır).

#### Tur Durumları (`rounds.state` — `CLOSE_ON_MANDATORY` Kuralı)
- `WRITING -> REVIEWING`: Yazar kilidi bırakıp `pass --to-review --expected-round N` çağırdığında.
- `REVIEWING -> REVIEWED` veya `REVIEWING -> INCOMPLETE`:
  - **Zorunlu Bariyer Kuralı (Kullanıcı Kararı 1):** Tüm zorunlu (`is_mandatory = 1`) atamalar terminal duruma (`ACCEPTED` veya 2 deneme sonunda `FAILED`) ulaştığı anda **isteğe bağlı inceleyenler beklenmeden tur aynı işlem içinde kapanır**:
    - Zorunlu `FAILED` sayısı `== 0` ise tur `REVIEWED` olur (`tasks.turn_role = 'WRITER'`, `turn_owner = writer_id`).
    - Zorunlu `FAILED` sayısı `> 0` ise tur `INCOMPLETE` olur (`tasks.status = 'AWAITING_USER'`, `turn_role = 'USER'`, `turn_owner = NULL`).
  - **Kapanışta Terminal Atama Garantisi (Hiçbir Atama `PENDING` veya `RUNNING` Kalmaz!):** Tur kapandığı işlem (`BEGIN IMMEDIATE`) içinde kalan isteğe bağlı (`is_mandatory = 0`) atamalar şu şekilde sonlandırılır:
    - Henüz başlamamış (`state == 'PENDING'`) isteğe bağlı atamalar `state = 'SKIPPED'`, `finished_at = now` yapılır ve **bir daha başlatılmaz** (sahiplenme sorgusu `rounds.state == 'REVIEWING'` şartı aradığı için yarış halinde de başlatılamaz).
    - Halen çalışmakta olan (`state == 'RUNNING'`) isteğe bağlı alt süreçler **iptal edilmez / öldürülmez**; ancak veritabanındaki atama satırları kapanış işleminde `state = 'CLOSED_LATE'`, `finished_at = now` olarak terminal duruma geçirilir (böylece kapanmış bir turda hiçbir satır `PENDING` veya `RUNNING` kalmaz). Çalışan isteğe bağlı süreç işini bitirdiğinde ürettiği rapor `review_submissions` tablosuna `disposition = 'LATE_IGNORED'`, `rejection_reason = 'ROUND_ALREADY_CLOSED'` olarak kaydedilir, `coordination/reviews/<TASK-ID>/late/` altına yazılır ve görev özetindeki (`tasks/<TASK-ID>.md`) `late_optional` sayacında görünür.
- **Yasak Geçişler:** `REVIEWED` veya `INCOMPLETE` olmuş bir tur `N` bir daha açılamaz; yeni çalışma `N + 1` olarak açılır.

---

## 5. Rapor Başlığı, Kural 13 İstisnası ve Doğrulama Tablosu (I10)

### 5.1 Rapor Başlığı Üretimi ve Kural 13 Model Adı İstisnası
1. **Alanların Kaynağı (Kesin Eşleme):**
   - **Ajan Beyanı:** `commit` alanı, inceleyen ajanın çıktısında beyan ettiği `REVIEWED_COMMIT: <40-hex-sha>` satırından alınır (sürücü istekteki `req.commit_sha` değerini asla buraya kopyalamaz; ajan beyan etmediyse boş bırakır). `verdict`, `## Summary` ve `## Findings` ajanın inceleme çıktısından alınır.
   - **Sürücü ve Süreç Ölçümü (`I03` + `I12`):** `tree` alanı sürücünün süreç bittikten hemen sonra çalışma kopyasında ölçtüğü gerçek **`tree_after`** (`git rev-parse HEAD^{tree}`) değeridir. `duration_ms`, `exit_code`, `termination_reason` doğrudan `I12` `ProcessResult` ölçümünden; `provider` ve `locality` ajan yapılandırmasından yazılır.
2. **Kural 13 İstisnası — Bildirilmeyen Gerçek Model Adı (Kullanıcı Kararı 3):**
   - Ajan CLI çıktısı (ör. JSON zarfı) gerçek model adını bildiriyorsa `model: <reported_name>` ve `model_source: reported` yazılır.
   - Ajan CLI aracı gerçek model adını çıktıda **bildirmiyorsa** (ör. `codex exec --json`, `agy`, `dsh`), sürücü yapılandırılan/istenen model adını `model: <configured_model>` olarak yazar ve **`model_source: requested`** işaretler.
   - **Kullanıcı Kararı (Kural 13 İstisnası):** `model_source: requested` olan rapor **geçerlidir** (`ACCEPTED` olabilir); ancak üretilen rapor Markdown görünümünde ve görev özetinde model kimliği açıkça **`<model> (unverified / dogrulanmadi)`** olarak gösterilir. (`RULES.md` değiştirilmez; bu madde Kural 13'ün onaylı sözleşme istisnasıdır.)

```markdown
---
task_id: I02
round: 1
agent: codex
model: gpt-5.4-codex
model_source: requested
provider: openai
locality: cloud
commit: 49336820123456789abcdef0123456789abcdef0
tree: 8ab45670123456789abcdef0123456789abcdef0
duration_ms: 34210
exit_code: 0
termination_reason: COMPLETED
verdict: FINDINGS
---

## Summary
Model Display: gpt-5.4-codex (unverified / dogrulanmadi)
Tested edge cases via unit trace; live DB crash was not executed.

## Findings
- [HIGH] `src/kommunai/core.py:42` - Missing rowcount check on conditional update.
```

### 5.2 Doğrulama Karar Sırası, Tür/Ölçüm Eşleşmesi ve Sorumlu Modül Tablosu

`validate_review_report(raw_markdown, expected)` fonksiyonu hem `expected: ExpectedReviewMeta` içindeki görev/tur/commit/tree değerlerini hem de gerçek süreç ölçüm değerlerini (`measured_duration_ms`, `measured_exit_code`, `measured_termination_reason`, `expected_provider`, `expected_locality`) doğrular. İlk eşleşen hata denemeyi `REJECTED` yapar:

| Sıra | Kontrol | Sorumlu Modül | Hata Kodu |
|---|---|---|---|
| 1 | `process_result.timed_out == True` | `core.py` (`I12`) | `TIMEOUT` |
| 2 | `process_result.termination_reason == "CANCELLED"` | `core.py` (`I12`) | `CANCELLED` |
| 3 | `process_result.exit_code != 0` | `core.py` (`I12`) | `NON_ZERO_EXIT` |
| 4 | `process_result.empty_output == True` | `core.py` (`I12`) | `EMPTY_OUTPUT` |
| 5 | `head_before != expected.commit_sha` veya `head_after != expected.commit_sha` veya `tree_after != expected.tree_sha` veya `worktree_clean == False` | `drivers/` + `core.py` | `DIRTY_WORKTREE` |
| 6 | Başlık bloğu (`--- ... ---`) eksik veya anahtar:değer sözdizimi bozuk | `reports.py` (`I10`) | `MISSING_HEADER` |
| 7 | `header.task_id != expected.task_id` | `reports.py` (`I10`) | `WRONG_TASK` |
| 8 | `header.round` tamsayı değil veya `!= expected.round_num` | `reports.py` (`I10`) | `WRONG_ROUND` |
| 9 | `header.agent != expected.agent_id` | `reports.py` (`I10`) | `WRONG_AGENT` |
| 10 | `header.commit` 40-hex değil veya `!= expected.commit_sha` | `reports.py` (`I10`) | `WRONG_COMMIT` |
| 11 | `header.tree` 40-hex değil veya `!= expected.tree_sha` | `reports.py` (`I10`) | `WRONG_TREE` |
| 12 | `header.model` boş veya `header.model_source` `('reported', 'requested')` dışında | `reports.py` (`I10`) | `MISSING_MODEL` |
| 13 | `header.provider` boş/`!= expected.provider` veya `header.locality` `('cloud', 'local')` dışında/`!= expected.locality` | `reports.py` (`I10`) | `INVALID_PROVIDER_OR_LOCALITY` |
| 14 | `header.duration_ms` `< 0` tamsayı değil/`!= expected.duration_ms` veya `header.exit_code != 0`/`!= expected.exit_code` veya `header.termination_reason != 'COMPLETED'` | `reports.py` (`I10`) | `INVALID_PROCESS_METRICS` |
| 15 | Gövde onay bekleyen plan metni içeriyor veya `## Summary` / `## Findings` başlıkları eksik | `reports.py` (`I10`) | `PLAN_OUTPUT_REJECTED` |
| 16 | `header.verdict` `('FINDINGS', 'NO_FINDINGS')` dışında veya `## Findings` içeriği `verdict` ile çelişiyor | `reports.py` (`I10`) | `INVALID_VERDICT` |

---

## 6. Eşzamanlılık, Çökme Kurtarma ve Geç Teslim Kuralları

### 6.1 Deneme Eşleşmeli Atomik Teslim ve `CLOSE_ON_MANDATORY` Bariyer Kapanışı
Her rapor teslimi veya deneme başarısızlığı tek bir `BEGIN IMMEDIATE` işlemi içinde yürütülür:

1. `tasks(task_id)`, `rounds(task_id, round_num)` ve `review_assignments(task_id, round_num, agent_id)` satırları işlem kilidi altında okunur:
   - **Kapalı Görev veya Kapalı Tur Kontrolü (İlk Kontrol!):** Eğer `tasks.status == 'CLOSED'` **veya** `rounds.state != 'REVIEWING'` ise (örneğin zorunlular bittiği için tur kapanmış ve bu sırada çalışan isteğe bağlı ajan işini yeni bitirmişse):
     - Rapor `review_submissions` tablosuna `disposition = 'LATE_IGNORED'`, `rejection_reason = 'ROUND_ALREADY_CLOSED'` olarak kaydedilir.
     - Görev veya tur durumuna **dokunulmaz** (`CLOSED_LATE` olan isteğe bağlı atamanın yalnızca `active_pid = NULL`, `claim_token = NULL` alanları temizlenir).
     - `COMMIT` sonrası geç rapor `coordination/reviews/<TASK-ID>/late/<submission_id>-<agent_id>.md` olarak yazılır ve görev görünümü (`tasks/<TASK-ID>.md`) `late_optional` sayacıyla yenilenir.
   - **Eski / Süresi Dolmuş Deneme Kontrolü:** Tur `REVIEWING` olsa bile `review_assignments.state != 'RUNNING'` **veya** `attempt_count != claimed_attempt` **veya** `claim_token != claim_token` ise çıktı `disposition = 'LATE_IGNORED'`, `rejection_reason = 'STALE_ATTEMPT'` olarak arşivlenir; güncel denemeyi veya `FAILED` durumunu etkilemez.
2. **Geçerli `RUNNING` Denemesinin Sonuçlandırılması:**
   - Bölüm 5.2'deki 16 kontrol geçtiyse: `review_submissions` tablosuna `disposition = 'ACCEPTED'` eklenir; `review_assignments` satırı `state = 'ACCEPTED'`, `accepted_submission_id = <id>`, `active_pid = NULL`, `claim_token = NULL`, `finished_at = now` yapılır.
   - Hata varsa: `review_submissions` tablosuna `disposition = 'REJECTED'`, `rejection_reason = <kod>` eklenir. `attempt_count < 2` ise `state = 'PENDING'` (1 tekrar hakkı); `attempt_count == 2` ise `state = 'FAILED'`, `finished_at = now` yapılır.
3. **`CLOSE_ON_MANDATORY` Bariyer Kapanış Denetimi (Aynı İşlem İçinde!):**
   - Kalan zorunlu sayısı `SELECT COUNT(*) FROM review_assignments WHERE task_id=? AND round_num=? AND is_mandatory=1 AND state IN ('PENDING', 'RUNNING')` sorgulanır.
   - Sayı `> 0` ise tur `REVIEWING` kalır.
   - Sayı `== 0` ise (tüm zorunlular `ACCEPTED` veya `FAILED` olmuşsa):
     1. **İsteğe Bağlı Atamaları Terminal Duruma Geçirme:**
        - `UPDATE review_assignments SET state='SKIPPED', finished_at=:now WHERE task_id=:t AND round_num=:r AND is_mandatory=0 AND state='PENDING'` (başlamamış olanlar bir daha başlatılmaz).
        - `UPDATE review_assignments SET state='CLOSED_LATE', finished_at=:now WHERE task_id=:t AND round_num=:r AND is_mandatory=0 AND state='RUNNING'` (çalışan süreçler öldürülmez, ancak tabloda `PENDING` veya `RUNNING` hiçbir satır kalmaz!).
     2. **Turu ve Görevi Mühürleme:**
        - Zorunlu `FAILED` sayısı `== 0` ise: `rounds.state = 'REVIEWED'`, `closed_at = now`; `tasks.turn_role = 'WRITER'`, `turn_owner = writer_id`; `notifications` tablosuna `"<task_id>:r<round_num>:ROUND_REVIEWED"` eklenir.
        - Zorunlu `FAILED` sayısı `> 0` ise: `rounds.state = 'INCOMPLETE'`, `closed_at = now`; `tasks.status = 'AWAITING_USER'`, `turn_role = 'USER'`, `turn_owner = NULL`; `notifications` tablosuna `"<task_id>:r<round_num>:ROUND_INCOMPLETE"` eklenir.
4. `COMMIT` sonrası tur kapandıysa tüm kabul edilen rapor görünümleri ve görev görünümü üretilir.

### 6.2 Yürütücü Merkezli Çökme Kurtarma ve Süreç Sahipliği (`reconcile`)
1. **Tek Kurtarma Ölçütü Yürütücüdür (`runner_pid` + `runner_started_at`):**
   - Çocuk süreç (`active_pid`) normal biçimde çıktıktan sonra yürütücü (`runner_pid`) Git denetimi ve doğrulama yaparken `active_pid` artık yaşamaz. Başka bir sürecin bu sırada sağlıklı yürütücünün işini "çöktü" sayıp bozmaması için **tek kurtarma ölçütü yürütücünün hayatta olup olmadığıdır**:
   - `reconcile` çalıştığında `review_assignments.state == 'RUNNING'` olan bir satır için:
     - Eğer `runner_pid` işletim sisteminde yaşıyorsa **ve** başlangıç zamanı `runner_started_at` ile eşleşiyorsa: **Bu atamaya kesinlikle dokunulmaz** (`active_pid` boş veya çıkmış olsa bile yürütücü doğrulama/teslim aşamasındadır).
     - Eğer `runner_pid` ölmüşse (veya başlangıç zamanı değişmişse / PID reuse olmuşsa):
       1. Önce varsa hala yaşayan çocuk süreç (`active_pid` + `active_pid_started_at` doğrulamasıyla; Windows'ta `taskkill /F /T /PID`, POSIX'te süreç grubuna `killpg`) zorla sonlandırılır ve kapandığı doğrulanır.
       2. Ardından koşullu `UPDATE review_assignments ... WHERE task_id=? AND round_num=? AND agent_id=? AND state='RUNNING' AND claim_token=?` ile deneme `CRASHED` sayılır (`attempt_count < 2` ise `state = 'PENDING'`, `attempt_count == 2` ise `state = 'FAILED'`) ve bariyer kapanış kontrolü çalıştırılır (`I04`'te "çocuk süreç çıktı, canlı yürütücü doğrulamada iken eşzamanlı `reconcile` çalıştı" testiyle doğrulanır).
2. **Süreç Ağacı Sonlandırma Garantisi (`I12`):**
   - **Windows (Birincil Hedef Ortam):** `I12` Job Object'i (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`) oluşturur, alt süreci `CREATE_SUSPENDED` (veya oluşturur oluşturmaz) Job Object'e bağlar (`AssignProcessToJobObject` başarısız olursa çocuğu hemen sonlandırır). Böylece ana süreç çöktüğü anda Windows çekirdeği alt ağaçtaki tüm süreçleri otomatik kapatır.
   - **POSIX:** `start_new_session=True` ayrı süreç grubu açar; zaman aşımı ve iptalde `os.killpg` ile tüm grubun kapatılmasını sağlar, ancak POSIX'te ebeveyn `SIGKILL` alırsa çekirdek çocuk grubu kendiliğinden kapatmaz — o durumda bir sonraki `reconcile` adımındaki kimliği doğrulanmış `killpg` temizliği devreye girer (POSIX için anında çekirdek kapanışı garantisi verilmez, yeni gözetmen katmanı eklenmez).
3. **Bildirim Teslim Garantisi:** `PENDING -> SENDING` atomik sahiplenmesi ve `[KOMMUNAI_NOTIFICATION_ID=<id>]` etiketi kullanılır; `SENDING` sırasında yürütücü ölürse bildirim otomatik tekrarlanmaz, `state = 'UNCERTAIN'` işaretlenir.

---

## 7. Modül Sınırları, Veri Yapıları ve Tam `KommunEngine` Arayüzü

Tüm ortak türler **`src/kommunai/types.py`** içinde tanımlanır (`I02`, `I03`, `I04`, `I10`, `I12` aynı dosyadan içe aktarır).

### 7.1 Ortak Türler (`src/kommunai/types.py`)

```python
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Protocol
import threading

@dataclass(frozen=True)
class CommandResult:
    ok: bool
    exit_code: int               # 0, 2..10 (Bolum 2)
    code: str                    # "EXIT_OK", "EXIT_CONFLICT", vb.
    command: str
    stdout_line: str
    error: str | None = None
    data: dict[str, Any] | None = None

@dataclass(frozen=True)
class ProcessStartInfo:
    pid: int
    started_at_iso: str

@dataclass(frozen=True)
class ProcessSpec:
    argv: list[str]
    cwd: Path
    env: dict[str, str]
    timeout_sec: float = 900.0
    stdin_text: str | None = None
    cancel_event: threading.Event | None = None
    on_start: Callable[[ProcessStartInfo], None] | None = None

@dataclass(frozen=True)
class ProcessResult:
    exit_code: int
    stdout: str
    stderr: str
    duration_ms: int
    timed_out: bool
    termination_reason: str      # "COMPLETED" | "TIMEOUT" | "NON_ZERO_EXIT" | "CRASHED" | "CANCELLED"
    empty_output: bool
    pid: int | None = None
    started_at_iso: str | None = None

@dataclass(frozen=True)
class ExpectedReviewMeta:
    task_id: str
    round_num: int
    agent_id: str
    commit_sha: str
    tree_sha: str
    expected_provider: str
    expected_locality: str       # "cloud" | "local"
    expected_duration_ms: int
    expected_exit_code: int = 0

@dataclass(frozen=True)
class ValidationResult:
    is_valid: bool
    verdict: str | None          # "FINDINGS" | "NO_FINDINGS" | None
    error_code: str | None       # Bkz. Bolum 5.2 (satir 6..16 kodlari)
    error_detail: str | None
    normalized_markdown: str

@dataclass(frozen=True)
class ReviewRequest:
    task_id: str
    round_num: int
    attempt_num: int
    agent_id: str
    configured_model: str
    commit_sha: str
    tree_sha: str
    worktree_dir: Path
    prompt_text: str
    timeout_sec: float = 900.0
    cancel_event: threading.Event | None = None
    on_process_start: Callable[[ProcessStartInfo], None] | None = None

@dataclass(frozen=True)
class DriverOutput:
    agent_id: str
    real_model: str | None
    model_source: str | None     # "reported" | "requested" | None
    provider: str
    locality: str                # "cloud" | "local"
    head_before: str
    tree_before: str
    head_after: str
    tree_after: str
    worktree_clean: bool         # git status --porcelain --ignored == ""
    process_result: ProcessResult
    candidate_markdown: str

@dataclass(frozen=True)
class RoundViewItem:
    round_num: int
    state: str
    commit_sha: str | None
    writer_summary: str | None
    mandatory_accepted: int
    mandatory_total: int
    optional_accepted: int
    optional_total: int
    late_optional: int = 0

@dataclass(frozen=True)
class TaskViewSnapshot:
    task_id: str
    title: str
    status: str
    is_core: bool
    writer_id: str
    mandatory_reviewers: tuple[str, ...]
    optional_reviewers: tuple[str, ...]
    current_round: int
    turn_role: str
    turn_owner: str | None
    rounds: tuple[RoundViewItem, ...]

@dataclass(frozen=True)
class ReviewViewSnapshot:
    submission_id: int
    task_id: str
    round_num: int
    agent_id: str
    real_model: str
    model_source: str            # "reported" | "requested"
    provider: str
    locality: str
    commit_sha: str
    tree_sha: str
    duration_ms: int
    exit_code: int
    termination_reason: str
    verdict: str
    normalized_body: str

class AgentDriver(Protocol):
    agent_id: str
    provider: str
    locality: str
    def run_review(self, req: ReviewRequest) -> DriverOutput: ...
    def run_check(self, temp_repo: Path, configured_model: str, timeout_sec: float = 180.0) -> dict[str, Any]: ...
```

### 7.2 Modül İmza Sözleşmeleri (`I12`, `I10`, `I02` / `I04`)

1. **`src/kommunai/process.py` (`I12`):**
   - `def run_process(spec: ProcessSpec) -> ProcessResult:`
2. **`src/kommunai/reports.py` (`I10`):**
   - `def validate_review_report(raw_markdown: str, expected: ExpectedReviewMeta) -> ValidationResult:`
   - `def render_task_markdown(snapshot: TaskViewSnapshot) -> str:`
   - `def render_review_markdown(snapshot: ReviewViewSnapshot) -> str:`
   - **Deterministik Görev Görünümü (`render_task_markdown`):**
     ```markdown
     # <task_id> | <title>

     Status: <status>
     Current-Round: <current_round>
     Turn-Role: <turn_role>
     Turn-Owner: <turn_owner or ->
     Core: <yes|no>
     Writer: <writer_id>
     Reviewers: <comma-separated mandatory_reviewers>
     Optional-Reviewers: <comma-separated optional_reviewers or ->

     ## Rounds
     - Round <round_num> | state=<state> | commit=<commit_sha or -> | mandatory=<mandatory_accepted>/<mandatory_total> | optional=<optional_accepted>/<optional_total> | late_optional=<late_optional> | summary=<writer_summary or ->
     ```
   - `render_review_markdown`: Eğer `snapshot.model_source == "requested"` ise özetin ilk satırına `Model Display: <real_model> (unverified / dogrulanmadi)` satırını deterministik olarak yazar.
3. **`src/kommunai/core.py` — Tam `KommunEngine` Kamu Arayüzü (`I02` ve `I04` İçin):**
   `I04` test takımı CLI'ı veya doğrudan aşağıdaki metotları `FakeDriver` ve sahte onaylayıcı (`confirm_fn`) ile çağırarak tüm testleri bağımsız yazar:

```python
class KommunEngine:
    def __init__(
        self,
        project_root: Path,
        drivers: dict[str, AgentDriver] | None = None,
        clock: Callable[[], str] | None = None,
        confirm_fn: Callable[[str], bool] | None = None,
    ) -> None: ...

    def init_project(
        self,
        allow_agents: list[str] | None = None,
        require_local: bool = False,
        migrate_v1: bool = False,
    ) -> CommandResult: ...

    def agents_list(self) -> CommandResult: ...

    def agents_allow(
        self,
        agent_ids: list[str],
        require_local: bool | None = None,
        allow_unverified_write_block: bool = False,
        reason: str = "",
    ) -> CommandResult: ...

    def agents_bind(self, agent_id: str, session_id: str) -> CommandResult: ...

    def agents_configure(
        self,
        agent_id: str,
        model: str,
        locality: str | None = None,
        reason: str = "",
    ) -> CommandResult: ...

    def check_agents(
        self,
        agent_id: str | None = None,
        check_all: bool = False,
        timeout_sec: float = 180.0,
    ) -> CommandResult: ...

    def new_task(
        self,
        task_id: str,
        title: str,
        writer_id: str,
        reviewers: list[str],
        optional_reviewers: list[str] | None = None,
        is_core: bool = False,
    ) -> CommandResult: ...

    def lock_task(self, agent_id: str, task_id: str) -> CommandResult: ...

    def unlock_task(
        self,
        agent_id: str,
        task_id: str,
        force_by_user: bool = False,
        reason: str = "",
    ) -> CommandResult: ...

    def pass_turn(
        self,
        task_id: str,
        from_agent: str,
        target: str,                 # "review" | "user"
        expected_round: int,
        commit_sha: str,
        summary: str,
    ) -> CommandResult: ...

    def run_review(
        self,
        task_id: str,
        round_num: int | None = None,
        agent_id: str | None = None,
        timeout_sec: float = 900.0,
    ) -> CommandResult: ...

    def wait_turn(
        self,
        task_id: str,
        wait_for: str,               # "writer" | "user"
        agent_id: str | None = None,
        interval_sec: float = 5.0,
        timeout_sec: float = 1800.0,
    ) -> CommandResult: ...

    def get_status(self, task_id: str | None = None) -> CommandResult: ...

    def reconcile(self, task_id: str | None = None) -> CommandResult: ...

    def close_task(self, task_id: str, reason: str) -> CommandResult: ...

    def reopen_task(self, task_id: str, reason: str) -> CommandResult: ...

    def reassign_task(
        self,
        task_id: str,
        reason: str,
        writer_id: str | None = None,
        reviewers: list[str] | None = None,
        optional_reviewers: list[str] | None = None,
    ) -> CommandResult: ...
```
