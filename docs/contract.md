# KommunAI Komut Sözleşmesi ve Veritabanı Şeması (v1.0)

**İş:** I01  
**Durum:** Taslak (İnceleme Bekliyor)  
**Dil ve Kodlama:** Tüm CLI çıktıları, SQLite şeması, tablo/sütun adları, Python modül/sınıf/fonksiyon adları İngilizce ve ASCII uyumludur (Kural 7). Dosyalar UTF-8 (BOM'suz) ve LF (`
`) satır sonu ile yazılır.

---

## 1. Temel İlkeler ve Dizin Yapısı

1. **Tek Doğruluk Kaynağı:** Durumun tek yetkili kaynağı hedef projedeki `<proje-kökü>/coordination/state.db` SQLite veritabanıdır.
2. **Türetilmiş Görünüm:** `coordination/tasks/<TASK-ID>.md` ve `coordination/reviews/<TASK-ID>/round-<N>/<agent>.md` dosyaları yalnızca SQLite verisinden deterministik olarak üretilen salt-okunur görünümlerdir; elle düzenlenmezler (Kural 14, I10).
3. **Yerel Disk Kuralı:** `state.db` ve `.lock` dizinleri Google Drive veya bulut senkronizasyon klasörlerinde tutulamaz (Kural 25).
4. **Patron Yok ve Veri Güvenliği:** Varsayılan yazar veya inceleyen yoktur. İzinli ajanlar `coordination/project.json` veya SQLite `project_config` tablosunda açıkça listelenir; listede olmayan veya yerel zorunluluğu (`require_local=1`) karşılamayan bulut ajanları çalıştırılmaz (Kural 1, 16, 24).
5. **Özyineleme Engeli:** KommunAI bir ajan sürecini başlattığında ortama `KOMMUNAI_ACTIVE_AGENT=<agent_id>` ve `KOMMUNAI_SPAWNED=1` değişkenlerini ekler. `KOMMUNAI_SPAWNED=1` iken hiçbir alt süreç `pass`, `review`, `new`, `lock` veya `unlock` komutlarını çalıştıramaz (`EXIT_PERMISSION_DENIED` ile reddedilir).

### Hedef Proje `coordination/` Düzeni

```text
<project-root>/
  coordination/
    state.db                 # SQLite WAL veritabanı (.gitignore'da)
    state.db-wal             # (.gitignore'da)
    state.db-shm             # (.gitignore'da)
    v2.marker                # Eski pair.sh kilit çakışmasını önleyen işaretçi (I06)
    RULES.md                 # Proje kuralları
    tasks/
      <TASK-ID>.md           # SQLite'tan üretilen görev özeti görünümü
    reviews/
      <TASK-ID>/
        round-<N>/
          <agent_id>.md      # Doğrulanmış inceleme raporu görünümü
    worktrees/               # (.gitignore'da)
      review-<agent_id>/     # Her inceleyen için izole git worktree
```

---

## 2. Çıkış Kodları (Exit Codes)

Tüm CLI komutları aşağıdaki standart çıkış kodlarını döndürür. Hata durumunda `stderr`'e tek satırlık makinece ayrıştırılabilir `ERROR [<KOD_ADI>]: <mesaj>` basılır.

| Kod | Sabit Adı | Anlamı |
|---|---|---|
| `0` | `EXIT_OK` | İşlem başarılı. |
| `2` | `EXIT_USAGE` | Geçersiz komut, eksik/hatalı argüman veya geçersiz kimlik biçimi (`[A-Za-z0-9_-]+` dışı). |
| `3` | `EXIT_NOT_INITIALIZED` | Proje kökünde `coordination/state.db` bulunamadı veya eski v1 kilidi aktif. |
| `4` | `EXIT_NOT_FOUND` | Belirtilen `task_id`, `agent_id`, `round` veya `commit` bulunamadı. |
| `5` | `EXIT_CONFLICT` | Kilit başkasına ait (`lock`), sıra/tur eşleşmiyor (`pass`), görev zaten var (`new`) veya çalışma kopyası kirli. |
| `6` | `EXIT_PERMISSION_DENIED` | İzinli olmayan ajan, bulut/yerel politika ihlali, iç içe ajan çağrısı (`KOMMUNAI_SPAWNED=1`) veya yazar=inceleyen ihlali (Kural 9). |
| `7` | `EXIT_VALIDATION_FAILED` | Rapor doğrulaması başarısız (eksik başlık, yanlış commit, plan çıktısı, kirli worktree). |
| `8` | `EXIT_INCOMPLETE` | Zorunlu inceleyenlerden en az biri yeniden denemeye rağmen geçerli rapor üretemedi; tur `INCOMPLETE` kaldı. |
| `9` | `EXIT_TIMEOUT` | `wait` veya sürücü çağrısı zaman aşımına uğradı. |
| `10` | `EXIT_INTERNAL` | Beklenmeyen SQLite, Git veya işletim sistemi hatası. |

---

## 3. Komut Sözleşmesi (CLI)

Çalıştırma biçimi: `python -m kommunai [--root <dir>] [--json] <command> [args...]`  
(`--root` verilmezse geçerli çalışma dizini kullanılır. `--json` verilirse `stdout` tek bir UTF-8 JSON nesnesi döndürür.)

### 3.1 `init`
Projede `coordination/` yapısını ve `state.db` veritabanını kurar.
- **Kullanım:** `kommunai init [--allow-agents <a1,a2,...>] [--require-local]`
- **Davranış:**
  - `coordination/.lock` (eski `pair.sh` v1 aktif kilidi) varsa **hiçbir şeyi değiştirmez** ve `EXIT_CONFLICT` (5) döndürür (I06).
  - `coordination/state.db` zaten varsa idempotent davranır (şemayı doğrular, veri silmez).
  - `coordination/v2.marker`, `.gitignore`, `.gitattributes` (`* text=auto eol=lf`) ve `RULES.md` oluşturur.
  - `AGENTS.md`, `CLAUDE.md` ve `GEMINI.md` dosyalarındaki mevcut metni koruyarak sonuna `coordination/RULES.md` yönlendirmesini ekler (varsa tekrar eklemez).
  - `--allow-agents` verilmezse izinli ajan listesi boş başlar (hiçbir ajan çalıştırılamaz; kullanıcı sonradan `agents allow` ile veya `init --allow-agents` ile açar).
- **Çıktı (`stdout`):** `INITIALIZED <project-root>/coordination/state.db`
- **Çıkış Kodları:** `0`, `2`, `5`, `10`

### 3.2 `agents`
Kayıtlı sürücüleri, izinli ajan politikasını ve oturum bilgilerini yönetir.
- **Kullanım:**
  - `kommunai agents list`
  - `kommunai agents allow <agent1,agent2,...> [--require-local | --allow-cloud]`
  - `kommunai agents bind <agent_id> --session <session_id>` (Codex `queue` gibi açık oturum kimliği bağlamak için)
- **Desteklenen Standart `agent_id` Değerleri:** `claude`, `codex`, `gemini`, `agy`, `dsh`.
- **Kural:** Her ajanın sürücü tanımında `family` (`anthropic`, `openai`, `google`, `deepseek`) ve `locality` (`cloud` veya `local`) kayıtlıdır. `gemini` ve `agy` aynı `google` ailesindedir; tek başlarına çift inceleme sayılmazlar (Kural 11).
- **Çıktı (`list`):** Her satırda `agent_id | family | locality | allowed | write_block_verified | last_check_status`.
- **Çıkış Kodları:** `0`, `2`, `3`, `4`

### 3.3 `check`
Ajan sürücülerinin erişilebilirliğini, rapor biçimini ve salt-okunur yazma engelini geçici ve boş bir Git deposunda canlı test eder (Kural 18, 19).
- **Kullanım:** `kommunai check [<agent_id> | --all] [--timeout <sec>]`
- **Davranış:**
  - Sistem geçici dizininde proje verisi içermeyen izole bir Git deposu açar.
  - Sürücüye hem dosya aracıyla hem kabuk komutuyla yazma denemesi yaptıran standart sandbox test istemini gönderir ve geçerli bir inceleme raporu şeması döndürmesini ister.
  - Klasörde dosya oluşup oluşmadığını (`git status --porcelain`), çıkış kodunu ve rapor başlığını doğrular.
  - Sonucu `agents` tablosundaki `write_block_verified` (`1` = gerçek deneme reddedildi ve klasör temiz; `0` = denemedi veya başarısız) ve `last_check_at` alanlarına yazar.
- **Çıktı:** `CHECK <agent_id> connectivity=<OK|FAIL> report_format=<OK|FAIL> write_block=<VERIFIED|UNVERIFIED|BREACHED> duration_ms=<N>`
- **Çıkış Kodları:** `0` (bağlantı ve biçim OK, ihlal yok), `6` (yazma ihlali `BREACHED`), `7` (biçim hatası), `9` (süre aşımı).

### 3.4 `new`
Yeni bir görev oluşturur; roller açıkça belirtilmeden görev başlamaz (Kural 1, 10, 11).
- **Kullanım:** `kommunai new <TASK-ID> --title "<title>" --writer <agent_id> --reviewers <r1[,r2,...]> [--optional-reviewers <o1[,o2,...]>] [--core]`
- **Doğrulamalar:**
  - `writer`, `reviewers` ve `optional-reviewers` izinli ajan listesinde olmalıdır (`EXIT_PERMISSION_DENIED`).
  - `writer` hiçbir inceleyen listesinde yer alamaz (Kural 9 -> `EXIT_PERMISSION_DENIED`).
  - En az 1 zorunlu inceleyen (`--reviewers`) şarttır.
  - `--core` bayrağı verilmişse (veya görev çekirdek olarak işaretlenmişse), zorunlu inceleyenlerden en az birinin `family` değeri `writer`'ın `family` değerinden farklı olmalıdır (Kural 10 -> `EXIT_PERMISSION_DENIED`). Ayrıca zorunlu inceleyenler yalnızca `gemini` + `agy` ikilisinden oluşuyorsa tek aile sayılır (Kural 11).
- **Başlangıç Durumu:** Görev `OPEN`, `current_round = 1`, `turn_role = WRITER`, aktif sıra `writer` ajanındadır. `coordination/tasks/<TASK-ID>.md` görünümü üretilir.
- **Çıktı:** `CREATED <TASK-ID> writer=<writer> reviewers=<r1,...> turn=<writer>`
- **Çıkış Kodları:** `0`, `2`, `3`, `5` (görev zaten var), `6`

### 3.5 `lock`
Yazma kilidini atomik olarak alır.
- **Kullanım:** `kommunai lock <agent_id> <TASK-ID>`
- **Davranış:**
  - `BEGIN IMMEDIATE` işlemiyle `writer_lock` tablosunu kontrol eder.
  - Kilit boşsa `agent_id` ve `TASK-ID` adına kaydeder (`EXIT_OK`).
  - Kilit zaten aynı `(agent_id, TASK-ID)` çiftindeyse idempotent olarak `LOCK_OK already_owned` döner (`EXIT_OK`).
  - Kilit başka bir ajanda veya görevdeyse **asla kırmaz**; sahibini ve zamanını bildirerek `EXIT_CONFLICT` (5) döndürür.
- **Çıktı:** `LOCKED <TASK-ID> by <agent_id>`
- **Çıkış Kodları:** `0`, `2`, `3`, `4`, `5`, `6`

### 3.6 `unlock`
Yazma kilidini serbest bırakır.
- **Kullanım:** `kommunai unlock <agent_id> <TASK-ID> [--force-by-user --reason "<text>"]`
- **Davranış:**
  - Kilit `(agent_id, TASK-ID)` çiftine aitse kaldırır.
  - Başkasına aitse `--force-by-user` verilmedikçe `EXIT_CONFLICT` (5) döndürür. Ajan süreçleri (`KOMMUNAI_SPAWNED=1`) `--force-by-user` kullanamaz (`EXIT_PERMISSION_DENIED`).
- **Çıktı:** `UNLOCKED <TASK-ID>`
- **Çıkış Kodları:** `0`, `2`, `3`, `5`, `6`

### 3.7 `pass`
Sırayı atomik olarak devreder (Yazardan İnceleme Turuna veya İnceleme Sonrası Yeni Tura/Kullanıcı Kararına).
- **Kullanım:**
  - Yazardan incelemeye geçiş: `kommunai pass <TASK-ID> --from <writer_id> --to-review --commit <40-hex-sha> --summary "<one-line>" [--expected-round <N>]`
  - Tur yenileme (düzeltme sonrası yeni tur): `kommunai pass <TASK-ID> --from <writer_id> --to-review --commit <40-hex-sha> --summary "<one-line>" --expected-round <N>`
  - Görev durumunu kullanıcı onayı beklemeye alma: `kommunai pass <TASK-ID> --from <writer_id> --to-user --commit <40-hex-sha> --summary "<one-line>"`
- **Doğrulamalar ve Atomik Geçiş:**
  - Yazma kilidi hala `<writer_id>` üzerinde bırakılmışsa önce `unlock` yapılmadığı için `EXIT_CONFLICT` (5) döner (yarım iş bırakmama kuralı).
  - `--commit` tam 40 karakterlik geçerli bir Git commit SHA-1 olmalı ve depoda var olmalıdır; karşılık gelen Git `tree_sha` (`git rev-parse <commit>^{tree}`) çekirdek tarafından hesaplanıp kaydedilir.
  - Görevin mevcut `turn_owner` alanı `<writer_id>` değilse veya `--expected-round` mevcut turla uyuşmuyorsa **ikinci eşzamanlı `pass` reddedilir** (`EXIT_CONFLICT` = 5).
  - Tek SQLite işleminde (`BEGIN IMMEDIATE`):
    1. Aktif tur (`rounds` tablosu) `REVIEWING` durumuna geçirilir, `commit_sha` ve `tree_sha` mühürlenir.
    2. Her atanmış inceleyen (zorunlu + isteğe bağlı) için `review_assignments` satırı `PENDING` olarak oluşturulur.
    3. `notifications` (outbox) tablosuna inceleme tetikleme kaydı düşülür.
    4. Görev görünümü (`tasks/<TASK-ID>.md`) güncellenir.
- **Çıktı:** `PASSED <TASK-ID> round=<N> state=<REVIEWING|AWAITING_USER> commit=<commit_sha>`
- **Çıkış Kodları:** `0`, `2`, `3`, `4`, `5`, `6`

### 3.8 `review`
Mevcut `REVIEWING` turundaki bekleyen incelemeleri yürütür (veya yarım kalmış turu sürdürür), çıktıları doğrular ve saklar.
- **Kullanım:** `kommunai review <TASK-ID> [--round <N>] [--agent <agent_id>] [--timeout <sec>] [--resume]`
- **Varsayılan Zaman Aşımı:** `900` saniye (15 dakika).
- **Yürütme Akışı:**
  1. **Yarım Kalan İşleri Kurtarma:** Başlangıçta `RUNNING` durumunda kalmış ama işletim sistemi süreci (`pid`) artık yaşamayan atamaları tespit eder; deneme sayısı (`attempt_count`) `< 2` ise yeniden başlatır, `>= 2` ise `FAILED` işaretler (ikinci kez fazladan iş başlatmaz).
  2. **Sıralı Worktree Hazırlığı:** Atanmış her inceleyen için `coordination/worktrees/review-<agent_id>` Git worktree'sini **sırayla** tam `commit_sha`'ya (`git switch --detach <commit_sha>` veya `git worktree add --detach`) hazırlar ve temiz olduğunu doğrular.
  3. **Kör Paralel İnceleme (Fan-out):** Sürücüleri paralel başlatır. Hiçbir inceleyene `coordination/reviews/` yolu veya aynı turun diğer raporları gösterilmez (Kural 12).
  4. **Denetim (Kural 13, 18, 20):** Her ajan bittiğinde sürücü kutunun dışında:
     - İlgili worktree'de `git status --porcelain` çalıştırır. Çıktı boş değilse raporu reddeder (`DIRTY_WORKTREE`), worktree'yi temizler ve ihlali kaydeder.
     - Rapor doğrulayıcıyı (`I10`) çağırır (başlık alanları, `commit_sha`, `tree_sha`, plan metni olmaması, açık `FINDINGS` veya `NO_FINDINGS` sonucu).
  5. **Yeniden Deneme (Retry - Kural 15):** Süre aşımı, çökme veya geçersiz rapor durumunda ilgili ajan için **en fazla 1 kez** yeniden deneme (`max_attempts = 2`) yapılır.
  6. **Atomik Teslim ve Bariyer Kapanışı:** Her rapor teslimi Bölüm 6.1'deki tek işlemli SQLite kurallarıyla kaydedilir. Tüm zorunlu inceleyenler tamamlandığında tur `REVIEWED`, en az bir zorunlu inceleyen 2 deneme sonunda başarısız olduğunda tur `INCOMPLETE` olur.
- **Çıktı:** `REVIEW_RESULT <TASK-ID> round=<N> status=<REVIEWED|INCOMPLETE> accepted=<K>/<M>`
- **Çıkış Kodları:** `0` (`REVIEWED`), `8` (`INCOMPLETE`), `4`, `5`, `6`, `10`

### 3.9 `wait`
Açık oturumlu bir ajanın (veya kullanıcının) sıra kendisine gelene kadar yoklama (polling) ile beklemesini sağlar.
- **Kullanım:** `kommunai wait <TASK-ID> <agent_id> [--interval <sec>] [--timeout <sec>]`
- **Varsayılanlar:** `--interval 5`, `--timeout 1800` (0 verilirse süresiz).
- **Davranış:** Görevin `turn_owner == <agent_id>` olması veya turun `INCOMPLETE` / `AWAITING_USER` / `CLOSED` durumuna geçmesi halinde tek satır durum özeti basıp çıkar. Zaman aşımında `EXIT_TIMEOUT` (9) döner.
- **Çıktı:** `WAKE <TASK-ID> agent=<agent_id> task_status=<STATUS> round=<N> round_status=<R_STATUS>`
- **Çıkış Kodları:** `0`, `2`, `3`, `4`, `9`

### 3.10 `status`
Kilit, izinli ajanlar, bekleyen bildirimler ve görev/tur durumlarını gösterir.
- **Kullanım:** `kommunai status [<TASK-ID>] [--json]`
- **Davranış:** Salt-okunurdur. Yarım kalmış süreçleri veya bekleyen `PENDING` outbox bildirimlerini uyarı olarak ayrıca listeler.
- **Çıktı:** Kilit durumu, görev listesi (`task_id | status | round | turn | mandatory_done/total`) ve varsa `INCOMPLETE` / `STALE_PROCESS` uyarıları.
- **Çıkış Kodları:** `0`, `3`, `4`

---

## 4. SQLite Veritabanı Şeması ve Durum Makineleri

### 4.1 Bağlantı Ayarları (Her Bağlantıda Zorunlu)
```sql
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;
PRAGMA foreign_keys = ON;
PRAGMA busy_timeout = 5000;
```
- Tüm yazma işlemleri açıkça `BEGIN IMMEDIATE` ile başlatılır; `autocommit` modunda çok adımlı güncelleme yapılmaz.
- Zaman damgaları ISO-8601 UTC (`YYYY-MM-DDTHH:MM:SSZ`) metin biçimindedir.

### 4.2 Tablo Tanımları (DDL)

```sql
CREATE TABLE IF NOT EXISTS project_config (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
-- Standart anahtarlar: 'schema_version' ('1'), 'require_local' ('0'|'1'), 'created_at'

CREATE TABLE IF NOT EXISTS agents (
    agent_id TEXT PRIMARY KEY,
    family TEXT NOT NULL CHECK (family IN ('anthropic', 'openai', 'google', 'deepseek')),
    provider TEXT NOT NULL,
    default_model TEXT NOT NULL,
    locality TEXT NOT NULL CHECK (locality IN ('cloud', 'local')),
    allowed INTEGER NOT NULL DEFAULT 0 CHECK (allowed IN (0, 1)),
    session_id TEXT,
    write_block_verified INTEGER NOT NULL DEFAULT 0 CHECK (write_block_verified IN (0, 1)),
    last_check_status TEXT,
    last_check_at TEXT
);

CREATE TABLE IF NOT EXISTS tasks (
    task_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    is_core INTEGER NOT NULL DEFAULT 0 CHECK (is_core IN (0, 1)),
    writer_id TEXT NOT NULL REFERENCES agents(agent_id),
    status TEXT NOT NULL CHECK (status IN ('OPEN', 'AWAITING_USER', 'CLOSED')),
    current_round INTEGER NOT NULL DEFAULT 1,
    turn_role TEXT NOT NULL CHECK (turn_role IN ('WRITER', 'REVIEWERS', 'USER', 'NONE')),
    turn_owner TEXT, -- WRITER iken writer_id; REVIEWERS/USER/NONE iken NULL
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
    state TEXT NOT NULL CHECK (state IN ('PENDING', 'RUNNING', 'ACCEPTED', 'FAILED')),
    attempt_count INTEGER NOT NULL DEFAULT 0,
    active_pid INTEGER,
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
    commit_sha TEXT NOT NULL,
    tree_sha TEXT NOT NULL,
    real_model TEXT NOT NULL,
    provider TEXT NOT NULL,
    locality TEXT NOT NULL CHECK (locality IN ('cloud', 'local')),
    duration_ms INTEGER NOT NULL,
    exit_code INTEGER NOT NULL,
    termination_reason TEXT NOT NULL,
    verdict TEXT CHECK (verdict IN ('FINDINGS', 'NO_FINDINGS')),
    disposition TEXT NOT NULL CHECK (disposition IN ('ACCEPTED', 'REJECTED', 'LATE_IGNORED')),
    rejection_reason TEXT,
    report_markdown TEXT NOT NULL,
    raw_stderr TEXT,
    received_at TEXT NOT NULL,
    FOREIGN KEY (task_id, round_num) REFERENCES rounds(task_id, round_num) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS notifications (
    notification_id TEXT PRIMARY KEY, -- deterministik idempotency anahtari: örn. "TASK-1:r1:round_closed"
    task_id TEXT NOT NULL REFERENCES tasks(task_id) ON DELETE CASCADE,
    round_num INTEGER NOT NULL,
    target_role TEXT NOT NULL CHECK (target_role IN ('WRITER', 'REVIEWER', 'USER')),
    target_agent TEXT,
    event_type TEXT NOT NULL CHECK (event_type IN ('REVIEW_REQUESTED', 'ROUND_REVIEWED', 'ROUND_INCOMPLETE', 'USER_APPROVAL_NEEDED')),
    payload_json TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('PENDING', 'SENT', 'SKIPPED')),
    created_at TEXT NOT NULL,
    dispatched_at TEXT
);
```

### 4.3 Durum Geçiş Kuralları (State Machines)

#### Görev Durumları (`tasks.status`)
- `OPEN` $ightarrow$ `AWAITING_USER`: Yazar `pass --to-user` yaptığında veya zorunlu inceleme `INCOMPLETE` kaldığında.
- `AWAITING_USER` $ightarrow$ `OPEN`: Kullanıcı yeni düzeltme turu açtığında.
- `OPEN` / `AWAITING_USER` $ightarrow$ `CLOSED`: Yalnız kullanıcı onayıyla (`kommunai close <TASK-ID>` veya doğrudan kullanıcı kararıyla; ajan kapatamaz - Kural 2).

#### Tur Durumları (`rounds.state`)
- `WRITING` $ightarrow$ `REVIEWING`: Yazar kilidi bırakıp geçerli `commit_sha` ile `pass --to-review` çağırdığında.
- `REVIEWING` $ightarrow$ `REVIEWED`: Turdaki **tüm zorunlu** (`is_mandatory=1`) atamalar `ACCEPTED` olduğunda **ve** bekleyen/çalışan başka zorunlu atama kalmadığında. (Bu geçiş sırasında `tasks.turn_role = 'WRITER'`, `tasks.turn_owner = writer_id` olur; yazar bir sonraki düzeltme için `current_round + 1` açabilir veya `pass --to-user` yapabilir.)
- `REVIEWING` $ightarrow$ `INCOMPLETE`: Herhangi bir zorunlu atama `attempt_count = 2` sonunda `FAILED` olduğunda ve diğer çalışan süreçler tamamlandığında. (`tasks.status = 'AWAITING_USER'`, `tasks.turn_role = 'USER'`, `tasks.turn_owner = NULL` olur - Kural 15).
- **Yasak Geçişler:** `REVIEWED` veya `INCOMPLETE` olmuş bir tur bir daha `REVIEWING` veya `WRITING` durumuna dönemez (mühürlüdür; yeni çalışma `round_num + 1` olarak açılır).

---

## 5. Rapor Başlığı ve Biçim Sözleşmesi (Kural 13, I10)

İnceleyen ajanlar doğrudan dosya yazmaz. Sürücü (`I03`), ajanın yapılandırılmış veya metin çıktısını ve süreç ölçüm verilerini (`I12`) birleştirerek rapor doğrulayıcıya (`I10`) sunar. Kabul edilen her rapor tam olarak aşağıdaki başlık bloğuyla başlar:

```markdown
---
task_id: I02
round: 1
agent: codex
model: gpt-5.4-codex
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
<Kısa inceleme özeti ve neyin test edilip neyin edilmediği (Kural 21)>

## Findings
- [HIGH] `src/kommunai/db.py:42` - <Etki ve kanıt>
```

### Zorunlu Başlık Alanları ve Doğrulama Kuralları (`I10`)
1. **Tam Eşleşme Alanları:** `task_id`, `round`, `agent`, `commit` (40 hex karakter) ve `tree` (40 hex karakter) tur kaydındaki değerlerle birebir eşleşmelidir. Yanlış commit veya tree doğrudan `EXIT_VALIDATION_FAILED` (7) ile reddedilir.
2. **Kimlik ve Sağlayıcı Alanları:** `model` (boş olamaz, `unknown` olamaz), `provider` (boş olamaz), `locality` (`cloud` veya `local`).
3. **Süreç Alanları:** `duration_ms` (`>= 0` tamsayı), `exit_code` (tamsayı), `termination_reason` (`COMPLETED`, `TIMEOUT`, `NON_ZERO_EXIT`, `CRASHED`, `CANCELLED`). Geçerli kabul için `exit_code == 0` ve `termination_reason == COMPLETED` olmalıdır.
4. **Açık Sonuç (`verdict`):** Yalnızca `FINDINGS` veya `NO_FINDINGS` olabilir.
   - `verdict: FINDINGS` ise `## Findings` başlığı altında en az bir maddelik bulgu (`- [CRITICAL|HIGH|MEDIUM|LOW] ...`) bulunmalıdır.
   - `verdict: NO_FINDINGS` ise `## Findings` altında tam olarak `No open findings.` yazmalıdır.
5. **Plan Metni Reddi:** Çıktı gövdesi onay bekleyen plan kalıpları içeriyorsa (ör. yalnızca uygulama planı sunup `verdict` üretmiyorsa veya `Waiting for user approval to proceed with plan` benzeri plan çıktısıysa) doğrulayıcı raporu `PLAN_OUTPUT_REJECTED` koduyla reddeder.
6. **Deterministik Markdown (`I10`):** `render_task_markdown(task_data)` ve `render_review_markdown(submission_data)` fonksiyonları sözlük anahtarlarını ve listeleri sabit sırayla yazar, LF (`
`) kullanır; aynı girdiyle bayt-bayt aynı çıktıyı üretir.

---

## 6. Eşzamanlılık, Çökme Kurtarma ve Geç Teslim Kuralları

### 6.1 Son İki Raporun Aynı Anda Gelmesi (Concurrent Final Submissions)
İki veya daha fazla inceleyici sürecinin aynı milisaniyede rapor teslim etmesi durumunda veri kaybını, çift tur kapanışını ve çift bildirimi önlemek için çekirdek (`I02`) şu atomik algoritmayı uygular:

1. Her teslim `BEGIN IMMEDIATE` ile yazma kilidini alır (ikinci teslim `busy_timeout = 5000` ms boyunca sırasını bekler).
2. İşlem içinde `rounds` ve `review_assignments` satırlarının **güncel durumu** yeniden okunur:
   - Tur hala `REVIEWING` ise ve bu ajanın ataması `ACCEPTED` değilse:
     - `review_submissions` tablosuna `disposition = 'ACCEPTED'` satırı eklenir.
     - `review_assignments` satırı `state = 'ACCEPTED'`, `accepted_submission_id = <yeni_id>` olarak güncellenir.
3. **Bariyer Kontrolü (Aynı İşlem İçinde):**
   - `SELECT COUNT(*) FROM review_assignments WHERE task_id=? AND round_num=? AND is_mandatory=1 AND state != 'ACCEPTED'` sorgulanır.
   - Ayrıca hala çalışan (`state IN ('PENDING', 'RUNNING')`) isteğe bağlı inceleyen kalıp kalmadığı kontrol edilir (veya zorunlu bariyer tamamlanıp çalışan tüm aktif süreçler sonlandığında):
   - Kalan zorunlu sayısı `0` ise **ve** `rounds.state == 'REVIEWING'` ise:
     - `UPDATE rounds SET state = 'REVIEWED', closed_at = ? WHERE task_id = ? AND round_num = ? AND state = 'REVIEWING'` çalıştırılır.
     - `INSERT OR IGNORE INTO notifications (notification_id, ...)` ile `notification_id = "<task_id>:r<round_num>:round_closed"` anahtarlı **tek bir** bildirim kaydı oluşturulur.
     - `tasks` tablosunda `turn_role = 'WRITER'`, `turn_owner = writer_id` güncellenir.
4. İşlem `COMMIT` edilir ve ardından Markdown görünümleri SQLite'taki son durumdan yeniden üretilir.
5. Bekleyen ikinci teslim `BEGIN IMMEDIATE` kilidini aldığında:
   - Eğer kendi raporu isteğe bağlıysa veya birinci teslim zorunlu bariyeri henüz kapatmadıysa: Kendi raporunu da `ACCEPTED` kaydeder ve turu o kapatır (birinci kapatmadıysa).
   - Eğer birinci teslim turu zaten `REVIEWED` olarak kapattıysa (örneğin ikinci gelen isteğe bağlı bir inceleyense): Rapor yine `review_submissions` tablosuna **kaybolmadan** kaydedilir (`LATE_IGNORED`), Markdown kopyası `late/` veya ilgili klasöre yazılır, ancak `rounds.state` artık `REVIEWING` olmadığı için tur **ikinci kez kapanmaz** ve `PRIMARY KEY` (`notification_id`) sayesinde **ikinci bildirim oluşmaz**.

### 6.2 Sürecin Yarıda Kapanması / Bildirimden Önce Çökme (Crash Recovery)
1. **Transactional Outbox:** Tur geçişi ve bildirim (`notifications` tablosu, `state = 'PENDING'`) aynı SQLite işleminde yazılır. Süreç veritabanı `COMMIT` etmeden çökerse hiçbir yarım durum oluşmaz; `COMMIT` ettikten hemen sonra (bildirimi göndermeden veya Markdown'ı basmadan) çökerse kayıt `notifications` tablosunda `PENDING` olarak durur.
2. **Yeniden Açılışta Tamamlama (`reconcile`):** Her `review`, `pass` veya `status --reconcile` çağrısının başında çekirdek mutabakat adımı çalıştırır:
   - `notifications` tablosundaki `PENDING` kayıtları bulur; ilgili Markdown görünümlerini yeniden üretir ve gerekiyorsa açık oturum bildirimini (ör. Codex `queue`) gönderip `state = 'SENT'` işaretler.
   - `review_assignments` tablosunda `state = 'RUNNING'` olan kayıtların `active_pid` değerini işletim sisteminde kontrol eder. Süreç ölmüşse bu denemeyi `CRASHED` olarak kapatır; `attempt_count < 2` ise `state = 'PENDING'` yapıp kalan tek hakkını kullandırır, `attempt_count >= 2` ise `state = 'FAILED'` yapıp bariyer kontrolünü tetikler.
   - Zaten `ACCEPTED` veya `SENT` olmuş hiçbir iş **ikinci kez başlatılmaz**.

### 6.3 Geç Gelen veya Yinelenen Raporlar (Late & Duplicate Submissions)
Kural 14 uyarınca her teslim `(task_id, round_num, commit_sha, agent_id)` dörtlüsü ile eşleştirilir:
- **Eski Commit / Eski Tur:** Görevin aktif turundan daha eski bir `round_num` veya farklı bir `commit_sha` taşıyan geç raporlar `review_submissions` tablosuna `disposition = 'LATE_IGNORED'`, `rejection_reason = 'STALE_ROUND_OR_COMMIT'` olarak saklanır; aktif turu ve görevi **kesinlikle etkilemez**.
- **Aynı Atamadan İkinci Rapor (Yinelenen Teslim):** İlgili `(task_id, round_num, agent_id)` zaten `ACCEPTED` durumundaysa gelen ikinci rapor `disposition = 'LATE_IGNORED'`, `rejection_reason = 'DUPLICATE_SUBMISSION'` olarak saklanır; ilk kabul edilen rapor geçerli kalır.
- **Tur Kapandıktan Sonra Gelen İsteğe Bağlı Rapor:** Tur `REVIEWED` veya `INCOMPLETE` olduktan sonra ulaşan rapor `disposition = 'LATE_IGNORED'`, `rejection_reason = 'ROUND_ALREADY_CLOSED'` ile arşivlenir; turun durumunu değiştirmez.

---

## 7. Modül Sınırları ve Python Paket Arayüzleri

Paralel başlayacak işlerin (`I02`, `I03`, `I04`, `I10`, `I12`) birbirinin kodunu beklemeden geliştirilebilmesi için `src/kommunai/` altındaki modül sınırları ve veri yapıları (`dataclasses`) aşağıda sabitlenmiştir:

```text
src/kommunai/
  __init__.py
  __main__.py          # CLI giris noktasi (I02)
  types.py             # Ortak dataclass ve sabitler (I02 - bu sözleşmedeki imzalarla)
  core.py              # SQLite islemleri, kilit, gorev, tur, mutabakat (I02)
  process.py           # Alt surec baslatma, zaman asimi, agac oldurme (I12)
  reports.py           # Rapor dogrulayici ve deterministik Markdown uretici (I10)
  drivers/             # Beş ajan surucusu ve check mantigi (I03)
    __init__.py
    base.py
    claude.py
    codex.py
    gemini.py
    agy.py
    dsh.py
```

### 7.1 Süreç Katmanı (`src/kommunai/process.py` — İş: I12)
Ajana özel argüman bilmez. Yalnızca verilen komutu belirtilen dizinde ve ortam değişkenleriyle çalıştırır; süre aşımında Windows'ta (`taskkill /F /T /PID` veya Job Object) ve POSIX'te süreç ağacının tamamını kesin olarak sonlandırır.

```python
@dataclass(frozen=True)
class ProcessSpec:
    argv: list[str]
    cwd: Path
    env: dict[str, str]          # KOMMUNAI_SPAWNED="1" dahil
    timeout_sec: float = 900.0
    stdin_text: str | None = None

@dataclass(frozen=True)
class ProcessResult:
    exit_code: int               # Zaman asimi veya oldurmede negatif veya OS kodu
    stdout: str                  # UTF-8 decode (errors="replace")
    stderr: str                  # UTF-8 decode (errors="replace")
    duration_ms: int
    timed_out: bool
    termination_reason: str      # "COMPLETED" | "TIMEOUT" | "NON_ZERO_EXIT" | "CRASHED" | "CANCELLED"
    empty_output: bool           # stdout.strip() == "" ise True (exit_code 0 olsa bile!)

def run_process(spec: ProcessSpec) -> ProcessResult: ...
```

### 7.2 Rapor Doğrulayıcı ve Görünüm Üretici (`src/kommunai/reports.py` — İş: I10)
SQLite'a bağlanmaz ve süreç çalıştırmaz; saf (pure) doğrulama ve deterministik metin üretim fonksiyonları sunar.

```python
@dataclass(frozen=True)
class ExpectedReviewMeta:
    task_id: str
    round_num: int
    agent_id: str
    commit_sha: str
    tree_sha: str

@dataclass(frozen=True)
class ValidationResult:
    is_valid: bool
    verdict: str | None          # "FINDINGS" | "NO_FINDINGS" | None
    error_code: str | None       # None | "EMPTY_OUTPUT" | "MISSING_HEADER" | "WRONG_COMMIT" | "WRONG_TREE" | "PLAN_OUTPUT_REJECTED" | "INVALID_VERDICT" | "NON_ZERO_EXIT"
    error_detail: str | None
    normalized_markdown: str     # Gecerliyse standart baslikli LF Markdown

def validate_review_report(raw_markdown: str, expected: ExpectedReviewMeta) -> ValidationResult: ...
def render_task_markdown(task_snapshot: dict) -> str: ...
def render_review_markdown(submission_record: dict) -> str: ...
```

### 7.3 Sürücü Katmanı (`src/kommunai/drivers/` — İş: I03)
Alt süreçleri doğrudan `subprocess` ile değil, **yalnızca `process.run_process`** (`I12`) üzerinden çalıştırır. İzole worktree içinde incelemeyi koşturur, ajan JSON/metin çıktısından gerçek model adını ve inceleme gövdesini ayıklar, `git status --porcelain` kontrolünü yapar.

```python
@dataclass(frozen=True)
class ReviewRequest:
    task_id: str
    round_num: int
    agent_id: str
    commit_sha: str
    tree_sha: str
    worktree_dir: Path
    prompt_text: str
    timeout_sec: float = 900.0

@dataclass(frozen=True)
class DriverOutput:
    agent_id: str
    real_model: str
    provider: str
    locality: str                # "cloud" | "local"
    process_result: ProcessResult
    worktree_clean: bool         # git status --porcelain == ""
    candidate_markdown: str      # reports.validate_review_report'a verilecek tam metin

class AgentDriver(Protocol):
    agent_id: str
    family: str
    provider: str
    locality: str
    def run_review(self, req: ReviewRequest) -> DriverOutput: ...
    def run_check(self, temp_repo: Path, timeout_sec: float = 180.0) -> dict: ...
```

### 7.4 Çekirdek Katmanı (`src/kommunai/core.py` — İş: I02)
- SQLite `state.db` yaşam döngüsünü, `writer_lock` atomik kilidini, görev/tur durum geçişlerini, `worktree` hazırlığını ve `notifications` mutabakatını yönetir.
- `review` komutu sırasında `drivers` (`I03`) ve `reports` (`I10`) modüllerini orkestre eder; birim testlerinde (`I04`) gerçek LLM çağrısı yapmadan sahte (`FakeDriver`) sürücülerle tüm yarış ve arıza senaryolarının 1 dakikanın altında test edilmesine olanak tanır.
