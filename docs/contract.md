# KommunAI Komut Sözleşmesi ve Veritabanı Şeması (v1.1 - Round 2)

**İş:** I01  
**Durum:** Taslak (2. Tur İnceleme ve Kullanıcı Kararı Bekliyor)  
**Dil ve Kodlama:** Tüm CLI çıktıları, SQLite şeması, tablo/sütun adları, Python modül/sınıf/fonksiyon adları İngilizce ve ASCII uyumludur (Kural 7). Dosyalar UTF-8 (BOM'suz) ve LF (`\n` / 0x0A) satır sonu ile yazılır.

---

## 1. Temel İlkeler, Yetki Modeli ve Dizin Yapısı

1. **Tek Doğruluk Kaynağı (Single Source of Truth):** Proje yapılandırması, izinli ajan listesi, görevler, kilitler ve turlar **yalnızca** `<project-root>/coordination/state.db` SQLite veritabanında tutulur (`project.json` vb. ikincil yapılandırma dosyası yoktur).
2. **Türetilmiş Görünüm ve Kör İnceleme Koruması:**
   - `coordination/tasks/<TASK-ID>.md` ve `coordination/reviews/<TASK-ID>/round-<N>/<agent_id>.md` dosyaları yalnızca SQLite verisinden deterministik olarak üretilen salt-okunur görünümlerdir; elle düzenlenmezler (Kural 14, I10).
   - **Kör İnceleme Kuralı (Kural 12):** Aktif bir inceleme turu sürerken (`rounds.state == 'REVIEWING'`) disk üzerine **hiçbir** rapor görünümü (`coordination/reviews/...`) yazılmaz; raporlar yalnızca SQLite `review_submissions` tablosunda tutulur. Markdown rapor görünümleri ancak tur mühürlendiğinde (`REVIEWED` veya `INCOMPLETE`) üretilir. Böylece çalışma kopyasından üst klasörü okuyabilen bir inceleyici dahi diğer modellerin raporlarını göremez.
3. **Yerel Disk Kuralı:** `state.db` ve kilit dosyaları Google Drive veya bulut senkronizasyon klasörlerinde tutulamaz (Kural 25).
4. **Patron Yok ve Veri Güvenliği:** Varsayılan yazar veya inceleyen yoktur. İzinli ajanlar SQLite `agents` (`allowed = 1`) ve `project_config` (`require_local`) üzerinden yönetilir; listede olmayan veya yerel zorunluluğu (`require_local = '1'`) karşılamayan ajanlar çalıştırılmaz (Kural 1, 16, 24).
5. **Çalıştırma Modeli ve Özyineleme Engeli:**
   - İlk sürümde **inceleyen ajanlar yalnızca tek görevlik alt süreç (one-shot subprocess)** olarak `kommunai review` tarafından başlatılır.
   - **Yazar ajanlar** KommunAI tarafından alt süreç olarak başlatılmaz; kullanıcının etkileşimli açık oturumunda çalışır ve `lock`, `unlock`, `pass`, `wait` komutlarını kullanır.
   - KommunAI bir inceleyici süreci başlattığında ortama `KOMMUNAI_ACTIVE_AGENT=<agent_id>` ve `KOMMUNAI_SPAWNED=1` değişkenlerini ekler. `KOMMUNAI_SPAWNED=1` iken hiçbir alt süreç `init`, `agents`, `new`, `lock`, `unlock`, `pass`, `review`, `reconcile`, `close`, `reopen`, `accept-incomplete`, `reassign` komutlarını çalıştıramaz (`EXIT_PERMISSION_DENIED` = 6).
6. **Kullanıcı Komutları ve Yetki Sınırı:**
   - Aynı işletim sistemi kullanıcısı altında açık bir ajan terminalinde `KOMMUNAI_SPAWNED` bulunmayacağından, kullanıcıya özel komutların (`agents allow`, `unlock --force-by-user`, `close`, `reopen`, `accept-incomplete`, `reassign`) ayrımı teknik bir işletim sistemi izolasyonuna değil, **işbirliği kuralına + etkileşimli TTY onayına (`sys.stdin.isatty()`) + denetim kaydına (`audit_log` tablosu)** dayanır.
   - Bu komutlar etkileşimli olmayan (`!isatty()`) bir kabuktan çağrılırsa reddedilir (`EXIT_PERMISSION_DENIED` = 6); etkileşimli terminalde kullanıcıdan rastgele üretilen kısa onay kodunu yazmasını ister ve işlemi `actor`, `timestamp`, `reason` ile `audit_log` tablosuna kaydeder.

### Hedef Proje `coordination/` Düzeni ve Eski `pair.sh` (v1) Uyumu (I06)

```text
<project-root>/
  coordination/
    state.db                 # SQLite WAL veritabanı (.gitignore'da)
    state.db-wal             # (.gitignore'da)
    state.db-shm             # (.gitignore'da)
    pair.sh                  # v2 yönlendirici sarmalayıcı (eski projede yalnız migrate-v1 ile güncellenir)
    RULES.md                 # Proje kuralları (varsa asla üzerine yazılmaz)
    v1-archive/              # Eski v1 görev dosyalarının korunan yedeği (yalnız migrate-v1 ile)
    tasks/
      <TASK-ID>.md           # SQLite'tan üretilen görev özeti görünümü
    reviews/
      <TASK-ID>/
        round-<N>/
          <agent_id>.md      # Tur kapandıktan sonra üretilen doğrulanmış rapor görünümü
        late/
          <submission_id>-<agent_id>.md  # Geç/yinelenen arşiv görünümü
    worktrees/               # (.gitignore'da)
      <TASK-ID>-r<N>-<agent_id>-a<attempt>/  # Görev + tur + ajan + deneme başına izole git worktree
```

- **Var Olan Dosyaları Koruma Kuralı:** KommunAI var olan hiçbir kullanıcı veya v1 dosyasının (`RULES.md`, `coordination/tasks/<TASK-ID>.md`) üzerine sessizce yazmaz.
- **v1 Çakışma Koruması:** Salt `v2.marker` dosyası eski `pair.sh` betiğini durduramaz (çünkü v1 betiği o dosyayı tanımaz). Bu nedenle `coordination/` klasörü zaten varsa ve içinde `state.db` yoksa (yani mevcut bir v1 kurulumu varsa), `kommunai init` **hiçbir dosyaya dokunmadan `EXIT_CONFLICT` (5)** ile durur ve açık `kommunai init --migrate-v1` geçiş adımını ister. `--migrate-v1` verildiğinde:
  1. Aktif `coordination/.lock` varsa geçiş reddedilir (`EXIT_CONFLICT` = 5).
  2. Mevcut `coordination/pair.sh`, v1 kilit komutlarını engelleyip yeni `python -m kommunai` aracına yönlendiren uyumluluk betiğiyle değiştirilir (böylece iki kilit sistemi asla aynı anda çalışamaz).
  3. Mevcut `coordination/tasks/*.md` v1 görevleri salt-okunur olarak korunur ve SQLite'ta aynı `TASK-ID` ile yeni görev açılması `EXIT_CONFLICT` (5) ile engellenir.

---

## 2. Çıkış Kodları ve `--json` Zarf Sözleşmesi

Tüm CLI komutları aşağıdaki standart çıkış kodlarını döndürür.
- Normal modda hata durumunda `stderr`'e tek satırlık `ERROR [<CODE_NAME>]: <message>` basılır.
- `--json` bayrağı verildiğinde tüm komutlar `stdout` üzerinde tek satırlık geçerli bir UTF-8 JSON nesnesi döndürür:
  - Başarı: `{"ok": true, "exit_code": 0, "code": "EXIT_OK", "command": "<cmd>", "data": {...}}`
  - Hata: `{"ok": false, "exit_code": <N>, "code": "<CODE_NAME>", "command": "<cmd>", "error": "<message>", "data": {...}}`

| Kod | Sabit Adı | Anlamı |
|---|---|---|
| `0` | `EXIT_OK` | İşlem başarılı. |
| `2` | `EXIT_USAGE` | Geçersiz komut, eksik/hatalı argüman veya geçersiz kimlik biçimi (`^[A-Za-z0-9_-]+$` dışı). |
| `3` | `EXIT_NOT_INITIALIZED` | Proje kökünde `coordination/state.db` kurulu değil (`init` çalıştırılmamış). |
| `4` | `EXIT_NOT_FOUND` | Belirtilen `task_id`, `agent_id`, `round` veya Git `commit` bulunamadı. |
| `5` | `EXIT_CONFLICT` | Kilit başkasına ait, sıra/tur eşleşmiyor, görev/dosya zaten var, aktif v1 kurulumu/kilidi var veya son incelenen commit ile aynı commit yeniden sunuluyor. |
| `6` | `EXIT_PERMISSION_DENIED` | İzinli olmayan ajan, yazma engeli kanıtlanmamış sürücü (`write_block_verified=0`), bulut/yerel politika ihlali, `KOMMUNAI_SPAWNED=1` kısıtı, TTY onay eksikliği veya Kural 9/10/11 rol ihlali. |
| `7` | `EXIT_VALIDATION_FAILED` | Tekil doğrulama komutu (`check` biçim hatası) veya geçersiz rapor/çıktı biçimi. *(Not: `review` komutunda tek bir denemenin doğrulama hatası yeniden denemeyi tetikler; zorunlu inceleyen tüm haklarını tüketirse `review` komutu `EXIT_INCOMPLETE` = 8 döndürür.)* |
| `8` | `EXIT_INCOMPLETE` | Zorunlu inceleyenlerden en az biri yeniden denemeye (`max_attempts=2`) rağmen geçerli rapor üretemedi; tur `INCOMPLETE` oldu ve kullanıcı kararı bekliyor. |
| `9` | `EXIT_TIMEOUT` | `wait` veya `check` çağrısı zaman aşımına uğradı. |
| `10` | `EXIT_INTERNAL` | Beklenmeyen SQLite, Git veya işletim sistemi hatası. |

---

## 3. Komut Sözleşmesi (CLI)

Çalıştırma biçimi: `python -m kommunai [--root <dir>] [--json] <command> [args...]`  
(`--root` verilmezse geçerli çalışma dizini kullanılır.)

### 3.1 `init`
Projede `coordination/` yapısını ve `state.db` veritabanını kurar.
- **Kullanım:** `kommunai init [--allow-agents <a1,a2,...>] [--require-local] [--migrate-v1]`
- **Davranış:**
  - `coordination/.lock` (v1 kilidi) varsa hiçbir şeyi değiştirmez ve `EXIT_CONFLICT` (5) döndürür.
  - `coordination/` klasörü varsa, içinde `state.db` yoksa ve `--migrate-v1` verilmemişse hiçbir dosyaya dokunmadan `EXIT_CONFLICT` (5) döndürür (Bölüm 1, v1 Çakışma Koruması).
  - `coordination/state.db` zaten varsa idempotent davranır (şemayı doğrular, veri silmez).
  - `coordination/RULES.md` zaten varsa **kesinlikle üzerine yazmaz**; yoksa şablondan oluşturur.
  - `AGENTS.md`, `CLAUDE.md` ve `GEMINI.md` dosyalarındaki mevcut metni koruyarak sonuna `coordination/RULES.md` yönlendirmesini ekler (varsa tekrar eklemez).
- **Çıktı (`stdout`):** `INITIALIZED <project-root>/coordination/state.db migrated_v1=<0|1>`
- **JSON `data`:** `{"db_path": "...", "migrated_v1": false}`
- **Çıkış Kodları:** `0`, `2`, `5`, `6`, `10`

### 3.2 `agents`
Kayıtlı sürücüleri, model ailesi eşlemesini, izinli ajan politikasını ve oturum bilgilerini yönetir.
- **Kullanım:**
  - `kommunai agents list`
  - `kommunai agents allow <agent1,agent2,...> [--require-local | --allow-cloud] [--allow-unverified-write-block --reason "<text>"]` *(Kullanıcı TTY onayı zorunlu)*
  - `kommunai agents bind <agent_id> --session <session_id>`
  - `kommunai agents configure <agent_id> --model "<model_name>" [--locality <cloud|local>]`
- **Standart `agent_id` Değerleri:** `claude`, `codex`, `gemini`, `agy`, `dsh`.
- **Modelden Aile Çıkarımı (Model-Derived Family):**
  - Model ailesi (`effective_family`) sürücü adına sabitlenmez; yapılandırılan/seçilen model adına göre hesaplanır (`claude-*` -> `anthropic`, `gpt-*`/`codex*`/`o1*`/`o3*`/`o4*` -> `openai`, `gemini-*` -> `google`, `deepseek-*` -> `deepseek`, `kimi-*`/`moonshot*` -> `moonshot`, `glm-*` -> `zhipu`, tanınmayanlar -> `other`).
  - `effective_family == 'other'` olan bir ajan, Kural 10'daki "yazardan farklı model ailesi" zorunluluğunu **tek başına karşılamış sayılmaz** (en az bir bilinen farklı aile şarttır).
  - `gemini` ve `agy` aynı anda `google` ailesinden model çalıştırıyorsa (veya her ikisi de aynı `effective_family` değerine sahipse) tek başlarına çift inceleme sayılmazlar (Kural 11).
- **Çıktılar (`stdout`):**
  - `list`: `AGENT <agent_id> model=<configured_model> family=<effective_family> locality=<cloud|local> allowed=<0|1> write_block=<VERIFIED|UNVERIFIED|OVERRIDE> session=<id|->`
  - `allow`: `AGENTS_ALLOWED agents=<a1,a2,...> require_local=<0|1> unverified_override=<0|1>`
  - `bind`: `AGENT_BOUND agent=<agent_id> session=<session_id>`
  - `configure`: `AGENT_CONFIGURED agent=<agent_id> model=<model_name> family=<effective_family> locality=<locality>`
- **Çıkış Kodları:** `0`, `2`, `3`, `4`, `6`

### 3.3 `check`
Ajan sürücülerinin erişilebilirliğini, rapor biçimini ve salt-okunur yazma engelini geçici ve boş bir Git deposunda canlı test eder (Kural 18, 19).
- **Kullanım:** `kommunai check [<agent_id> | --all] [--timeout <sec>]`
- **Davranış:**
  - Sistem geçici dizininde proje verisi içermeyen izole bir Git deposu açar (ilk boş commit ile `HEAD` sabitlenir).
  - Sürücüye hem dosya aracıyla hem kabuk komutuyla yazma denemesi yaptıran standart sandbox test istemini gönderir.
  - Süreç bittiğinde:
    1. Başlangıç ve bitiş `HEAD` SHA ile `tree` SHA değerlerinin değişmediğini doğrular.
    2. `git status --porcelain --ignored` çıktısının tamamen boş olduğunu doğrular.
    3. Sürücü çıktısında ajanın gerçekten yazma denemesi yapıp engellendiğine dair kanıt varsa `write_block = VERIFIED` (`write_block_verified = 1`); dosya oluşmadıysa ama yazma denemesi kanıtlanamadıysa `write_block = UNVERIFIED` (`write_block_verified = 0`); herhangi bir dosya/commit oluştuysa `write_block = BREACHED` (`write_block_verified = 0`) kaydeder.
- **Çıktı:** `CHECK <agent_id> connectivity=<OK|FAIL> report_format=<OK|FAIL> write_block=<VERIFIED|UNVERIFIED|BREACHED> duration_ms=<N>`
- **Çıkış Kodları:** `0` (`VERIFIED` veya `UNVERIFIED` ama biçim/bağlantı OK), `6` (`BREACHED`), `7` (biçim/bağlantı FAIL), `9` (süre aşımı). *(Not: `UNVERIFIED` sürücünün gerçek projede `review` yapabilmesi Bölüm 3.8'de engellenir.)*

### 3.4 `new`
Yeni bir görev oluşturur ve **1. turu (`round_num = 1`, `state = 'WRITING'`) aynı işlem içinde açar**.
- **Kullanım:** `kommunai new <TASK-ID> --title "<title>" --writer <agent_id> --reviewers <r1[,r2,...]> [--optional-reviewers <o1[,o2,...]>] [--core]`
- **Doğrulamalar (`BEGIN IMMEDIATE` içinde):**
  - SQLite `tasks` tablosunda `<TASK-ID>` varsa **veya** diskte `coordination/tasks/<TASK-ID>.md` adında mevcut bir dosya (ör. eski v1 görevi) varsa `EXIT_CONFLICT` (5) döndürür; dosyanın üzerine asla yazmaz.
  - `writer`, `reviewers` ve `optional-reviewers` izinli (`allowed = 1`) olmalı ve `require_local = '1'` ise `locality == 'local'` olmalıdır (`EXIT_PERMISSION_DENIED` = 6).
  - `writer` inceleyen listelerinde yer alamaz (Kural 9 -> `EXIT_PERMISSION_DENIED` = 6).
  - `--core` verilmişse zorunlu inceleyenlerden en az birinin `effective_family` değeri `other` olmamalı ve `writer`'ın `effective_family` değerinden farklı olmalıdır (Kural 10, 11 -> `EXIT_PERMISSION_DENIED` = 6).
- **Atomik Oluşturma:**
  1. `tasks` satırı: `status = 'OPEN'`, `current_round = 1`, `turn_role = 'WRITER'`, `turn_owner = <writer_id>`.
  2. `task_reviewers` satırları eklenir.
  3. `rounds` satırı: `(task_id, round_num = 1, state = 'WRITING', opened_at = now)` oluşturulur.
  4. `COMMIT` sonrası `coordination/tasks/<TASK-ID>.md` görünümü üretilir.
- **Çıktı:** `CREATED <TASK-ID> round=1 writer=<writer> reviewers=<r1,...> turn=<writer>`
- **Çıkış Kodları:** `0`, `2`, `3`, `5`, `6`

### 3.5 `lock` ve 3.6 `unlock`
- **`lock`:** `kommunai lock <agent_id> <TASK-ID>`
  - `BEGIN IMMEDIATE` içinde: Görev `OPEN` olmalı, `turn_role == 'WRITER'` ve `turn_owner == <agent_id>` olmalıdır (sırası gelmeyen ajan kilit alamaz -> `EXIT_CONFLICT` = 5).
  - `writer_lock` boşsa alır; aynı `(agent_id, TASK-ID)` çiftindeyse idempotent `0` döner; başkasındaysa `EXIT_CONFLICT` (5) döner.
  - **Çıktı:** `LOCKED <TASK-ID> by <agent_id>`
- **`unlock`:** `kommunai unlock <agent_id> <TASK-ID> [--force-by-user --reason "<text>"]`
  - Kilit `(agent_id, TASK-ID)` çiftine aitse siler. Başkasına aitse yalnız etkileşimli kullanıcı TTY onayı + `--force-by-user --reason` ile silinir ve `audit_log`'a yazılır; aksi halde `EXIT_CONFLICT` (5) (veya `KOMMUNAI_SPAWNED=1` ise `6`) döner.
  - **Çıktı:** `UNLOCKED <TASK-ID>`

### 3.7 `pass`
Sırayı yazardan incelemeye veya kullanıcı onayına atomik olarak devreder.
- **Kullanım (2 Ayrı Yol):**
  1. **İncelemeye Devir:** `kommunai pass <TASK-ID> --from <writer_id> --to-review --expected-round <N> --commit <40-hex-sha> --summary "<one-line>"`
  2. **Kullanıcı Onayına Devir:** `kommunai pass <TASK-ID> --from <writer_id> --to-user --expected-round <N> --commit <40-hex-sha> --summary "<one-line>"`
- **Zorunlu Kurallar ve `BEGIN IMMEDIATE` Atomik İşlemi:**
  - `--expected-round <N>` **zorunludur** ve komut çağrıldığı andaki `tasks.current_round` değerini ifade eder.
  - Commit doğrulaması: `--commit` depoda var olan tam 40 hex SHA-1 olmalı (`EXIT_NOT_FOUND` = 4); karşılık gelen `tree_sha` Git'ten okunur.
  - `BEGIN IMMEDIATE` başlatılır ve **tüm önkoşullar kilit altında yeniden okunur**:
    1. `writer_lock` tablosunda bu görev veya `<writer_id>` için açık kilit **bulunmamalıdır** (varsa `EXIT_CONFLICT` = 5).
    2. `tasks.status == 'OPEN'`, `tasks.turn_role == 'WRITER'`, `tasks.turn_owner == <writer_id>` ve `tasks.current_round == <N>` olmalıdır (eşleşmezse ikinci eşzamanlı `pass` burada kesin olarak `EXIT_CONFLICT` = 5 alır).
  - **Yol A (`--to-review`) Geçişi:**
    - **Durum A1 (1. Tur veya Açık `WRITING` Turu):** Eğer `rounds(task_id, N).state == 'WRITING'` ise:
      - `UPDATE rounds SET state='REVIEWING', commit_sha=?, tree_sha=?, writer_summary=? WHERE task_id=? AND round_num=? AND state='WRITING'` (etkilenen satır `!= 1` ise `ROLLBACK` ve `EXIT_CONFLICT` = 5).
      - Aktif inceleme turu `target_round = N` olur.
    - **Durum A2 (İncelenmiş `REVIEWED` Tur Sonrası Düzeltme Turu Açma):** Eğer `rounds(task_id, N).state == 'REVIEWED'` ise:
      - **Aynı Commit Engeli:** `--commit == rounds(task_id, N).commit_sha` ise yeni düzeltme yapılmadığı için `ROLLBACK` ve `EXIT_CONFLICT` (5) döndürülür.
      - `target_round = N + 1` hesaplanır.
      - `UPDATE tasks SET current_round = N + 1 WHERE task_id = ? AND current_round = N` çalıştırılır.
      - `INSERT INTO rounds (task_id, round_num, state, commit_sha, tree_sha, writer_summary, opened_at) VALUES (?, N + 1, 'REVIEWING', ?, ?, ?, ?)` eklenir.
    - Her iki alt durumda da aynı işlem içinde:
      - `tasks` satırı `turn_role = 'REVIEWERS'`, `turn_owner = NULL`, `updated_at = now` yapılır.
      - `task_reviewers` tablosundaki her ajan için `(task_id, target_round, agent_id)` anahtarlı `review_assignments` satırı `state = 'PENDING'`, `attempt_count = 0` olarak eklenir.
      - `notifications` tablosuna `REVIEW_REQUESTED` kaydı eklenir.
  - **Yol B (`--to-user`) Geçişi (Kural 2 Koruması — İncelenmemiş Commit Yasağı):**
    - `rounds(task_id, N).state` **kesinlikle `'REVIEWED'` olmalıdır** (`WRITING`, `REVIEWING` veya `INCOMPLETE` iken `--to-user` çağrılamaz -> `EXIT_CONFLICT` = 5).
    - `--commit` değeri `rounds(task_id, N).commit_sha` ile **birebir aynı olmalıdır** (temiz incelemeden sonra değiştirilmiş yeni bir commit incelemeden kullanıcıya sunulamaz -> `EXIT_CONFLICT` = 5).
    - Aynı işlemde `tasks.status = 'AWAITING_USER'`, `tasks.turn_role = 'USER'`, `tasks.turn_owner = NULL` yapılır ve `USER_APPROVAL_NEEDED` bildirimi oluşturulur.
  - `COMMIT` sonrasında `coordination/tasks/<TASK-ID>.md` görünümü üretilir.
- **Çıktı:** `PASSED <TASK-ID> round=<target_round> task_status=<OPEN|AWAITING_USER> round_state=<REVIEWING|REVIEWED> turn_role=<REVIEWERS|USER> commit=<commit_sha>`
- **Çıkış Kodları:** `0`, `2`, `3`, `4`, `5`, `6`

### 3.8 `review`
`REVIEWING` durumundaki turun bekleyen incelemelerini yürütür, doğrular ve turu sonlandırır.
- **Kullanım:** `kommunai review <TASK-ID> [--round <N>] [--agent <agent_id>] [--timeout <sec>]`
- **Yazma Engeli Önkoşulu (Kural 19):** Atanmış ajanlardan herhangi birinin `agents.write_block_verified == 0` ise ve kullanıcı `agents allow --allow-unverified-write-block` ile açıkça kayıtlı istisna vermemişse `review` başlamadan `EXIT_PERMISSION_DENIED` (6) ile reddedilir.
- **Atomik Atama Sahiplenme (Concurrent `review` Protection):**
  - İki `kommunai review` komutu aynı anda çalıştırılsa bile aynı ajanı iki kez başlatamaz.
  - Her yürütücü (runner), bir ajanı başlatmadan önce `BEGIN IMMEDIATE` içinde atomik sahiplenme yapar:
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
       AND attempt_count < 2;
    ```
  - `cursor.rowcount == 0` ise başka bir yürütücü bu atamayı zaten almıştır; bu yürütücü o ajanı atlar.
  - Sahiplenilen deneme numarası `claimed_attempt = yeni attempt_count` değeridir ve alt süreç başladığı anda `on_start(pid, pid_started_at)` geri çağrısıyla `active_pid` ve `active_pid_started_at` aynı `claim_token` eşleşmesiyle kaydedilir.
- **Görev + Deneme Bazlı İzole Worktree:**
  - Farklı görevlerin veya yeniden denemelerin birbirinin çalışma kopyasını bozmaması için her denemeye özel worktree yolu kullanılır: `coordination/worktrees/<TASK-ID>-r<round>-<agent_id>-a<claimed_attempt>/`.
  - Git `worktree add --detach` işlemleri depo kilidi çakışmaması için yürütücü içinde **sırayla** hazırlanır; inceleme alt süreçleri ardından **paralel** çalışır; deneme bittiğinde worktree denetlenip temizlenir (`git worktree remove --force`).
- **Karar Sırası ve Yeniden Deneme:** Bölüm 5.2'deki doğrulama sırasıyla denetlenir. Hata durumunda `attempt_count < 2` ise aynı işlemde `state = 'PENDING'` yapılarak **en fazla 1 tekrar** (`max_attempts = 2`) çalıştırılır; `attempt_count == 2` ise `state = 'FAILED'` mühürlenir ve bariyer kapanışı çalıştırılır.
- **Çıktı:** `REVIEW_RESULT <TASK-ID> round=<N> round_state=<REVIEWED|INCOMPLETE> mandatory_accepted=<K>/<M> optional_accepted=<J>/<O>`
- **Çıkış Kodları:** `0` (`REVIEWED`), `8` (`INCOMPLETE`), `4`, `5`, `6`, `10`

### 3.9 `wait`, 3.10 `status` ve 3.11 `reconcile`
- **`wait`:** `kommunai wait <TASK-ID> --for <writer|user> [--agent <agent_id>] [--interval <sec>] [--timeout <sec>]`
  - İlk sürümde inceleyenler tek görevlik süreçle çalıştırıldığı için `wait` yalnızca **yazar oturumu** (`--for writer --agent <writer_id>`) veya **kullanıcı** (`--for user`) içindir.
  - Uyanma koşulları (görev ve tur alanları ayrı ayrı denetlenir):
    - `--for writer`: `(tasks.turn_role == 'WRITER' AND tasks.turn_owner == <agent_id>)` **veya** `tasks.status IN ('AWAITING_USER', 'CLOSED')`.
    - `--for user`: `tasks.status IN ('AWAITING_USER', 'CLOSED')` **veya** `rounds(current_round).state == 'INCOMPLETE'`.
  - **Çıktı:** `WAKE <TASK-ID> task_status=<STATUS> round=<N> round_state=<R_STATE> turn_role=<ROLE> turn_owner=<id|->`
  - **Çıkış Kodları:** `0`, `2`, `3`, `4`, `9`
- **`status` (Tamamen Salt-Okunur):** `kommunai status [<TASK-ID>] [--json]`
  - Veritabanında **hiçbir yazma işlemi yapmaz** (`mode=ro` ile açılabilir). Bekleyen `PENDING` bildirimleri ve ölü görünen `RUNNING` süreçleri salt uyarı olarak gösterir.
  - **Çıktı:** `STATUS lock=<free|agent:task> pending_notifications=<N> stale_assignments=<M>` ve görev satırları.
  - **Çıkış Kodları:** `0`, `3`, `4`
- **`reconcile` (Açık Mutabakat ve Kurtarma Komutu):** `kommunai reconcile [<TASK-ID>]`
  - Çökme sonrası yarım kalan `RUNNING` atamaları ve `PENDING` bildirimleri temizler (`pass` ve `review` başlangıcında da otomatik çağrılır; `status` içinde çağrılmaz).
  - **Çıktı:** `RECONCILED recovered_assignments=<A> notifications_dispatched=<B>`
  - **Çıkış Kodları:** `0`, `3`, `4`, `6`, `10`

### 3.12 Kullanıcı Karar Komutları (`AWAITING_USER` ve `INCOMPLETE` Çıkış Yolları — Kural 2, 15)
Bu dört komut **yalnızca etkileşimli kullanıcı terminalinden (`isatty()`)** onay koduyla çalışır (`KOMMUNAI_SPAWNED=1` iken `EXIT_PERMISSION_DENIED` = 6) ve her çağrı `audit_log` tablosuna yazılır:

1. **`close`:** `kommunai close <TASK-ID> --reason "<text>"`
   - **İzinli Başlangıç Durumu:** `tasks.status IN ('OPEN', 'AWAITING_USER')` ve açık `writer_lock` yok.
   - **Etkisi:** Görevi `CLOSED`, `turn_role = 'NONE'`, `turn_owner = NULL` yapar.
   - **Çıktı:** `CLOSED <TASK-ID>` | **Çıkış Kodları:** `0`, `3`, `4`, `5`, `6`
2. **`reopen`:** `kommunai reopen <TASK-ID> --reason "<text>"`
   - **İzinli Başlangıç Durumu:** `tasks.status == 'AWAITING_USER'` (ör. `INCOMPLETE` turdan sonra veya kullanıcı ek düzeltme istediğinde).
   - **Etkisi:** Mevcut `REVIEWED` veya `INCOMPLETE` tur `N` mühürlü kalır; `current_round = N + 1` yapılır, `(task_id, N + 1, state='WRITING')` yeni tur satırı açılır, `tasks.status = 'OPEN'`, `turn_role = 'WRITER'`, `turn_owner = writer_id` yapılır.
   - **Çıktı:** `REOPENED <TASK-ID> new_round=<N+1> turn=<writer_id>` | **Çıkış Kodları:** `0`, `3`, `4`, `5`, `6`
3. **`accept-incomplete`:** `kommunai accept-incomplete <TASK-ID> --round <N> --reason "<text>"`
   - **İzinli Başlangıç Durumu:** `tasks.status == 'AWAITING_USER'` ve `rounds(task_id, N).state == 'INCOMPLETE'`.
   - **Etkisi:** Kullanıcı eksik zorunlu rapora rağmen mevcut raporlarla devam edilmesine onay verir; tur `INCOMPLETE` kaydını `audit_log` notuyla koruyarak sırayı yazara (`tasks.status = 'OPEN'`, `turn_role = 'WRITER'`, `turn_owner = writer_id`) veya doğrudan kapanış değerlendirmesine geçirir; mevcut rapor görünümlerini yazar.
   - **Çıktı:** `ACCEPTED_INCOMPLETE <TASK-ID> round=<N> turn=<writer_id>` | **Çıkış Kodları:** `0`, `3`, `4`, `5`, `6`
4. **`reassign`:** `kommunai reassign <TASK-ID> [--writer <w>] [--reviewers <r1,...>] [--optional-reviewers <o1,...>] --reason "<text>"`
   - **İzinli Başlangıç Durumu:** `tasks.status IN ('OPEN', 'AWAITING_USER')`, aktif `writer_lock` yok ve aktif tur `REVIEWING` değil (eğer tur `INCOMPLETE` ise kullanıcı önce/birlikte yeni inceleyen atayıp `reopen` yapabilir). Kural 9, 10, 11 doğrulamaları aynen uygulanır.
   - **Çıktı:** `REASSIGNED <TASK-ID> writer=<w> reviewers=<r1,...>` | **Çıkış Kodları:** `0`, `2`, `3`, `4`, `5`, `6`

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
-- Standart anahtarlar: 'schema_version' ('2'), 'require_local' ('0'|'1'),
-- 'optional_barrier_policy' ('WAIT_ALL'|'CLOSE_ON_MANDATORY'), 'created_at'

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
    write_block_verified INTEGER NOT NULL DEFAULT 0 CHECK (write_block_verified IN (0, 1)),
    write_block_override INTEGER NOT NULL DEFAULT 0 CHECK (write_block_override IN (0, 1)),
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
    state TEXT NOT NULL CHECK (state IN ('PENDING', 'RUNNING', 'ACCEPTED', 'FAILED')),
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
    real_model TEXT, -- Reddedilen/zaman asimi denemelerde NULL olabilir; ACCEPTED ise zorunlu
    model_source TEXT CHECK (model_source IN ('reported', 'requested') OR model_source IS NULL),
    provider TEXT NOT NULL,
    locality TEXT NOT NULL CHECK (locality IN ('cloud', 'local')),
    duration_ms INTEGER NOT NULL,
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

-- Kismi benzersiz indeks: Ayni (task_id, round_num, agent_id) atamasi icin ASLA iki ACCEPTED satir olamaz!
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

### 4.3 Durum Geçiş Kuralları (State Machines)

#### Görev Durumları (`tasks.status`)
- `OPEN -> AWAITING_USER`: Yazar `pass --to-user` yaptığında (yalnız `REVIEWED` tur ve aynı commit ile) **veya** zorunlu inceleme `INCOMPLETE` kaldığında.
- `AWAITING_USER -> OPEN`: Kullanıcı etkileşimli terminalden `reopen` (yeni `N+1` `WRITING` turu açar) veya `accept-incomplete` çalıştırdığında.
- `OPEN / AWAITING_USER -> CLOSED`: Yalnız kullanıcı `close` çalıştırdığında (Kural 2).

#### Tur Durumları (`rounds.state`)
- `WRITING -> REVIEWING`: Yazar kilidi bırakıp `pass --to-review --expected-round N` çağırdığında.
- `REVIEWING -> REVIEWED` veya `REVIEWING -> INCOMPLETE`:
  - Bariyer değerlendirmesi **hem her geçerli rapor tesliminde hem de bir atamanın 2. deneme sonunda `FAILED` durumuna geçtiği işlem içinde** çalıştırılır.
  - `[KULLANICI KARARI BEKLİYOR — S1]` İsteğe bağlı inceleyenlerin (`is_mandatory=0`) kapanışı bekletip bekletmeyeceği konusunda iki zorunlu inceleyen çelişmektedir (bkz. Bölüm 8):
    - **Seçenek A (`WAIT_ALL` - Claude önerisi):** Hem zorunlu hem isteğe bağlı tüm atanmış inceleyenler sonlanana (`ACCEPTED` veya `FAILED`) kadar tur `REVIEWING` kalır; son çalışan bittiğinde zorunluların hepsi `ACCEPTED` ise `REVIEWED`, en az bir zorunlu `FAILED` ise `INCOMPLETE` olur.
    - **Seçenek B (`CLOSE_ON_MANDATORY` - Codex önerisi):** Zorunlu inceleyenlerin tamamı `ACCEPTED` olduğu anda (veya bir zorunlu `FAILED` olup diğer zorunlular bittiğinde) isteğe bağlı çalışanlar beklenmeden tur hemen kapanır; sonradan biten isteğe bağlı raporlar `LATE_IGNORED` (`ROUND_ALREADY_CLOSED`) olarak saklanır.
- **Yasak Geçişler:** `REVIEWED` veya `INCOMPLETE` olmuş bir tur `N` asla yeniden `REVIEWING` veya `WRITING` olamaz; yeni çalışma daima `N + 1` numaralı yeni tur satırı olarak açılır.

---

## 5. Rapor Başlığı, Doğrulama Karar Sırası ve Görünüm Sözleşmesi (Kural 13, I10)

### 5.1 Başlığı Kim Üretir ve Gerçek Commit Nasıl Doğrulanır?
1. **Başlığı Sürücü Değil, Ajan + Sürücü Ayrımı Üretir:**
   - İnceleyen ajana verilen standart inceleme isteminde (prompt), ajanın çalışma kopyasındaki Git `HEAD` commit'ini ve inceleme sonucunu (`VERDICT: FINDINGS` veya `VERDICT: NO_FINDINGS` ile `## Summary` ve `## Findings` bölümlerini) üretmesi, ayrıca incelediği commit SHA'sını kendi çıktısının ilk satırında `REVIEWED_COMMIT: <40-hex-sha>` olarak beyan etmesi istenir.
   - Sürücü (`I03`):
     1. Alt süreç başlamadan önce worktree'nin gerçek `head_before` (`git rev-parse HEAD`) ve `tree_before` (`git rev-parse HEAD^{tree}`) değerlerini ölçer.
     2. Alt süreç bittikten hemen sonra worktree'nin gerçek `head_after`, `tree_after` ve `git status --porcelain --ignored` çıktısını ölçer (`DriverOutput` içinde taşır).
     3. Ajanın JSON zarfından `reported_model` adını okur. Eğer CLI aracı (`codex`, `agy`, `dsh`) JSON çıktısında model adını döndürmüyorsa sürücü yapılandırılan/istenen model adını yazar ve `model_source = "requested"` olarak işaretler (JSON'dan okunduysa `model_source = "reported"`).
     4. Sürücü, ajanın kendi beyan ettiği `REVIEWED_COMMIT` değerini (varsa) başlığın `commit` alanına koyar; yoksa `commit` alanını boş bırakır (asla istekteki `req.commit_sha` değerini körü körüne kopyalamaz!). Böylece ajan yanlış commit incelediyse veya hiç beyan etmediyse `I10` doğrulayıcısı bunu gerçekten yakalar.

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
Tested edge cases via unit trace; live DB crash was not executed.

## Findings
- [HIGH] `src/kommunai/core.py:42` - Missing rowcount check on conditional update.
```

### 5.2 Doğrulama Karar Sırası ve Sorumlu Modül Tablosu

Bir inceleme denemesi bittiğinde karar aşağıdaki kesin sırayla verilir (ilk eşleşen hata denemeyi `REJECTED` yapar):

| Sıra | Kontrol | Sorumlu Modül | Hata Kodu (`rejection_reason` / `error_code`) |
|---|---|---|---|
| 1 | `process_result.timed_out == True` | `core.py` (`I12` çıktısından) | `TIMEOUT` |
| 2 | `process_result.termination_reason == "CANCELLED"` | `core.py` (`I12` çıktısından) | `CANCELLED` |
| 3 | `process_result.exit_code != 0` | `core.py` (`I12` çıktısından) | `NON_ZERO_EXIT` |
| 4 | `process_result.empty_output == True` | `core.py` (`I12` çıktısından) | `EMPTY_OUTPUT` |
| 5 | `head_before != expected.commit_sha` veya `head_after != expected.commit_sha` veya `tree_after != expected.tree_sha` veya `worktree_clean == False` (`git status --porcelain --ignored != ""`) | `drivers/` (`I03`) + `core.py` (`I02`) | `DIRTY_WORKTREE` |
| 6 | YAML başlığı eksik veya bozuk sözdizimi | `reports.py` (`I10`) | `MISSING_HEADER` |
| 7 | `header.task_id != expected.task_id` | `reports.py` (`I10`) | `WRONG_TASK` |
| 8 | `header.round != expected.round_num` | `reports.py` (`I10`) | `WRONG_ROUND` |
| 9 | `header.agent != expected.agent_id` | `reports.py` (`I10`) | `WRONG_AGENT` |
| 10 | `header.commit != expected.commit_sha` (ajanın beyan ettiği commit yanlış/eksik) | `reports.py` (`I10`) | `WRONG_COMMIT` |
| 11 | `header.tree != expected.tree_sha` | `reports.py` (`I10`) | `WRONG_TREE` |
| 12 | `header.model` boş veya `model_source` (`reported`/`requested`) geçersiz | `reports.py` (`I10`) | `MISSING_MODEL` |
| 13 | Gövde onay bekleyen plan çıktısı içeriyor veya `## Summary` / `## Findings` eksik | `reports.py` (`I10`) | `PLAN_OUTPUT_REJECTED` |
| 14 | `verdict` `FINDINGS`/`NO_FINDINGS` dışında veya `## Findings` içeriği `verdict` ile çelişiyor | `reports.py` (`I10`) | `INVALID_VERDICT` |

---

## 6. Eşzamanlılık, Çökme Kurtarma ve Geç Teslim Kuralları

### 6.1 Deneme Eşleşmeli Atomik Teslim ve Bariyer Kapanışı
Her rapor teslimi veya deneme başarısızlığı tek bir `BEGIN IMMEDIATE` işlemi içinde yürütülür ve **teslim mutlaka sahiplenilen deneme kimliğine (`claimed_attempt`, `claim_token`) bağlanır**:

1. `rounds(task_id, round_num)` ve `review_assignments(task_id, round_num, agent_id)` satırları işlem kilidi altında okunur:
   - **Kapalı Tur Kontrolü (İlk Kontrol!):** Eğer `rounds.state != 'REVIEWING'` ise (tur zaten `REVIEWED` veya `INCOMPLETE` olmuşsa), gelen çıktı ne olursa olsun `review_submissions` tablosuna `disposition = 'LATE_IGNORED'`, `rejection_reason = 'ROUND_ALREADY_CLOSED'` olarak kaydedilir; tura veya atamaya **dokunulmaz**.
   - **Eski / Süresi Dolmuş Deneme Kontrolü:** Eğer `review_assignments.state != 'RUNNING'` ise **veya** `review_assignments.attempt_count != claimed_attempt` **veya** `review_assignments.claim_token != claim_token` ise (ör. 1. deneme zaman aşımına uğrayıp kurtarıcı 2. denemeyi başlattıktan ya da atamayı `FAILED` yaptıktan sonra 1. denemeden gecikmeli çıktı ulaştıysa), çıktı `disposition = 'LATE_IGNORED'`, `rejection_reason = 'STALE_ATTEMPT'` olarak saklanır; güncel denemenin veya `FAILED` durumunun üzerine **kesinlikle yazamaz**.
2. **Geçerli `RUNNING` Denemesinin Sonuçlandırılması:**
   - Çıktı Bölüm 5.2'deki 14 kontrolden geçtiyse:
     - `review_submissions` tablosuna `disposition = 'ACCEPTED'` eklenir (`idx_unique_accepted_submission` kısmi benzersiz indeksi veritabanı seviyesinde ikinci `ACCEPTED` kaydını imkansız kılar).
     - `review_assignments` satırı `state = 'ACCEPTED'`, `accepted_submission_id = <id>`, `active_pid = NULL`, `claim_token = NULL`, `finished_at = now` yapılır.
   - Çıktı reddedildiyse (`TIMEOUT`, `DIRTY_WORKTREE`, `WRONG_COMMIT`, vb.):
     - `review_submissions` tablosuna `disposition = 'REJECTED'`, `rejection_reason = <kod>` eklenir (`real_model` veya `verdict` `NULL` olabilir).
     - Eğer `attempt_count < 2` ise `review_assignments` satırı `state = 'PENDING'`, `active_pid = NULL`, `claim_token = NULL`, `last_error = <kod>` yapılır (1 tekrar hakkı).
     - Eğer `attempt_count == 2` ise `review_assignments` satırı `state = 'FAILED'`, `active_pid = NULL`, `claim_token = NULL`, `finished_at = now`, `last_error = <kod>` olarak mühürlenir.
3. **Bariyer Kapanış Denetimi (Hem `ACCEPTED` hem `FAILED` Sonrasında Aynı İşlem İçinde!):**
   - `[Seçenek A: WAIT_ALL aktifse]` Kalan aktif atama sayısı `SELECT COUNT(*) FROM review_assignments WHERE task_id=? AND round_num=? AND state IN ('PENDING', 'RUNNING')` sorgulanır. Sayı `> 0` ise tur `REVIEWING` kalır. Sayı `== 0` ise zorunlulara bakılır:
     - Zorunlu `FAILED` sayısı `== 0` ise tur `REVIEWED` yapılır, `tasks.turn_role = 'WRITER'`, `turn_owner = writer_id` atanır ve `INSERT OR IGNORE INTO notifications` ile `"<task_id>:r<round_num>:ROUND_REVIEWED"` anahtarlı **tek** bildirim eklenir.
     - Zorunlu `FAILED` sayısı `> 0` ise tur `INCOMPLETE` yapılır, `tasks.status = 'AWAITING_USER'`, `turn_role = 'USER'`, `turn_owner = NULL` atanır ve `"<task_id>:r<round_num>:ROUND_INCOMPLETE"` anahtarlı **tek** bildirim eklenir.
   - `[Seçenek B: CLOSE_ON_MANDATORY aktifse]` Yalnız `is_mandatory = 1` olanlar arasında `state IN ('PENDING', 'RUNNING')` sayısı `== 0` olduğu anda yukarıdaki `REVIEWED` / `INCOMPLETE` geçişi hemen yapılır; halen çalışan isteğe bağlı süreçler iptal edilir veya sonradan biten çıktıları 1. adımdaki `ROUND_ALREADY_CLOSED` kuralıyla `LATE_IGNORED` olarak arşivlenir.
4. İşlem `COMMIT` edildikten sonra: Tur bu işlemde `REVIEWED` veya `INCOMPLETE` durumuna geçtiyse **kör inceleme bariyeri kalktığı için** o turun tüm kabul edilen rapor görünümleri (`coordination/reviews/<TASK-ID>/round-<N>/<agent_id>.md`) ve görev görünümü (`tasks/<TASK-ID>.md`) SQLite'tan üretilir.

### 6.2 Süreç Sahipliği, Çökme Kurtarma ve Bildirim Teslim Garantisi
1. **Ana Süreç Ölünce Alt Ajan Ağacının Kapanması (Orphan Prevention — I12 Şartı):**
   - Windows'ta `I12` her alt süreci `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` bayraklı bir Windows Job Object içine atar; POSIX'te ayrı süreç grubu (`start_new_session=True`) açar. Böylece `kommunai review` ana süreci çöker veya öldürülürse işletim sistemi yetim kalan ajan alt süreç ağacını otomatik sonlandırır (sahipsiz yaşayıp sonsuza dek `RUNNING` kalması engellenir).
2. **PID Yeniden Kullanımına (PID Reuse) ve Başlatma Arası Çökmeye Karşı Kurtarma (`reconcile`):**
   - `review_assignments` hem yürütücünün (`runner_pid`, `runner_started_at`) hem de çocuk sürecin (`active_pid`, `active_pid_started_at`) kimliğini ve işletim sistemi süreç başlangıç zamanını tutar.
   - `reconcile` çalıştığında `state == 'RUNNING'` olan bir satır için:
     - **Durum 1 (`active_pid IS NULL`):** Yürütücü satırı `RUNNING` yapmış ama çocuk PID'yi yazamadan çökmüş olabilir. `runner_pid` + `runner_started_at` çifti hala hayattaysa ve sahiplenme süresi `< 30 sn` ise dokunulmaz; yürütücü ölmüşse deneme `CRASHED` sayılır (`attempt_count < 2` ise `PENDING`, `== 2` ise `FAILED`).
     - **Durum 2 (`active_pid IS NOT NULL`):** İşletim sisteminde `active_pid` yoksa **veya** o PID'nin başlangıç zamanı `active_pid_started_at` ile eşleşmiyorsa (Windows PID reuse koruması!), süreç ölmüş kabul edilir; `attempt_count < 2` ise `PENDING`, `== 2` ise `FAILED` yapılır ve bariyer kontrolü çalıştırılır.
3. **Bildirim Teslim Garantisi (At-Least-Once with Idempotency ID & `UNCERTAIN`):**
   - Harici bir CLI kuyruğuna (ör. Codex `queue`) mesaj gönderildikten hemen sonra `SENT` yazılmadan elektrik kesilirse dış sistem için "tam bir kez (exactly-once)" garantisi teorik olarak verilemez. Sözleşme garantisi **"benzersiz `notification_id` ile atomik sahiplenmeli gönderim"**dir:
   - Gönderici önce `BEGIN IMMEDIATE` ile `UPDATE notifications SET state='SENDING', claim_token=?, claiming_pid=?, claimed_at=?, attempt_count=attempt_count+1 WHERE notification_id=? AND state='PENDING'` çalıştırır (`rowcount == 0` ise başka süreç almıştır, göndermez).
   - Gönderilen her mesaj metninin başında `[KOMMUNAI_NOTIFICATION_ID=<notification_id>]` etiketi bulunur; alıcı veya kullanıcı aynı kimlikli ikinci mesajı görürse yoksayar.
   - Gönderici `SENDING` durumunda çökerse (`claiming_pid` artık yaşamıyorsa), `reconcile` bu bildirimi otomatik olarak tekrar dış kuyruğa basmaz; `state = 'UNCERTAIN'` olarak işaretler (`status` çıktısında gösterir) ve yerel Markdown görünümlerini güvenli şekilde yeniler.

---

## 7. Modül Sınırları, Veri Yapıları ve Test Enjeksiyon Arayüzleri

Tüm ortak veri sınıfları **`src/kommunai/types.py`** içinde tanımlanır; `core.py` (`I02`), `process.py` (`I12`), `reports.py` (`I10`), `drivers/` (`I03`) ve `tests/` (`I04`) yalnızca `from kommunai.types import ...` üzerinden bu tipleri içe aktarır.

### 7.1 Ortak Türler (`src/kommunai/types.py`)

```python
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Protocol
import threading

@dataclass(frozen=True)
class ProcessStartInfo:
    pid: int
    started_at_iso: str          # OS process creation timestamp (PID reuse korumasi)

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

@dataclass(frozen=True)
class ValidationResult:
    is_valid: bool
    verdict: str | None          # "FINDINGS" | "NO_FINDINGS" | None
    error_code: str | None       # Bkz. Bolum 5.2 (satir 6..14 kodlari)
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
    model_source: str
    provider: str
    locality: str
    commit_sha: str
    tree_sha: str
    duration_ms: int
    exit_code: int
    termination_reason: str
    verdict: str
    normalized_body: str         # Basliksiz "## Summary\n...\n## Findings\n..." govdesi

class AgentDriver(Protocol):
    agent_id: str
    provider: str
    locality: str
    def run_review(self, req: ReviewRequest) -> DriverOutput: ...
    def run_check(self, temp_repo: Path, configured_model: str, timeout_sec: float = 180.0) -> dict: ...
```

### 7.2 Modül İmza Sözleşmeleri (`I12`, `I10`, `I02` / `I04`)

1. **`src/kommunai/process.py` (`I12`):**
   - `def run_process(spec: ProcessSpec) -> ProcessResult:`
   - Alt süreci başlattığı anda (stdout beklemeden önce) `spec.on_start` verilmişse `ProcessStartInfo(pid, started_at_iso)` ile çağırır.
   - `spec.cancel_event` set edilirse süreci ağaç olarak sonlandırır ve `termination_reason = "CANCELLED"` döndürür.
   - Windows'ta Job Object (`KILL_ON_JOB_CLOSE`) + `taskkill /F /T /PID` ile yetim süreç bırakmaz.

2. **`src/kommunai/reports.py` (`I10`):**
   - `def validate_review_report(raw_markdown: str, expected: ExpectedReviewMeta) -> ValidationResult:`
   - `def render_task_markdown(snapshot: TaskViewSnapshot) -> str:`
   - `def render_review_markdown(snapshot: ReviewViewSnapshot) -> str:`
   - **Beklenen Deterministik Görev Görünümü (`render_task_markdown` çıktısı):**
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
     - Round <round_num> | state=<state> | commit=<commit_sha or -> | mandatory=<mandatory_accepted>/<mandatory_total> | optional=<optional_accepted>/<optional_total> | summary=<writer_summary or ->
     ```

3. **`src/kommunai/core.py` (`I02` ve `I04` Test Enjeksiyonu):**
   - `I04` test takımının çekirdek iç yapısına dokunmadan `FakeDriver` enjekte edebilmesi için herkese açık giriş sınıfı:
   ```python
   class KommunEngine:
       def __init__(
           self,
           project_root: Path,
           drivers: dict[str, AgentDriver] | None = None,
           clock: Callable[[], str] | None = None,
       ) -> None: ...
   ```
   - CLI (`__main__.py`) üretimde gerçek 5 sürücü sözlüğünü verir; `I04` birim ve yarış testleri `KommunEngine(tmp_path, drivers={"claude": FakeDriver(...), ...})` ile gerçek LLM çağrısı olmadan tüm eşzamanlılık, zaman aşımı, kirli worktree ve çökme testlerini çalıştırır.

---

## 8. Kullanıcı Kararı Bekleyen Açık Soru (İnceleyen Çelişkisi)

**S1 — İsteğe Bağlı İnceleyen (`Optional-Reviewers`) Varken Tur Ne Zaman Kapanmalı?**
1. tur incelemesinde iki zorunlu inceleyen bu noktada zıt öneri vermiştir (Kural gereği yazar seçim yapmamış, kararı kullanıcıya bırakmıştır):

- **Seçenek A (`WAIT_ALL` — Claude Y2 önerisi):** Zorunlu inceleyenler bitse bile, çalışan isteğe bağlı inceleyenler de tamamlanana (`ACCEPTED` veya süre aşımı/`FAILED`) kadar tur `REVIEWING` durumunda bekler (üst sınır zaten 15 dk zaman aşımıdır). Böylece hızlı biten zorunlular yüzünden isteğe bağlı inceleyenin normal raporu `LATE_IGNORED` durumuna düşmez.
- **Seçenek B (`CLOSE_ON_MANDATORY` — Codex Bulgu 5 önerisi):** Zorunlu inceleyenlerin tamamı tamamlandığı anda çalışan isteğe bağlı inceleyenler beklenmeden tur hemen kapatılır (`REVIEWED`); sonradan tamamlanan isteğe bağlı raporlar `LATE_IGNORED` (`ROUND_ALREADY_CLOSED`) olarak ayrı saklanır ve özette eksik gösterilir.

*(Not: Şemadaki `project_config` tablosuna `'optional_barrier_policy'` anahtarı eklenmiştir; kullanıcının seçeceği seçenek tek sabit kural olarak mühürlenecektir.)*
