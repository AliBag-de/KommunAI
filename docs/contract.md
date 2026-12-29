# KommunAI Komut Sözleşmesi ve Veritabanı Şeması (v1.4 - Round 5)

**İş:** I01  
**Durum:** 5. Tur (4. Tur Bulguları ve Kullanıcı Talimatları İşlendi, Onay Bekliyor)  
**Dil ve Kodlama:** Tüm CLI çıktıları, SQLite şeması, tablo/sütun adları, Python modül/sınıf/fonksiyon adları İngilizce ve ASCII uyumludur (Kural 7). Dosyalar UTF-8 (BOM'suz) ve LF (`\n` / 0x0A) satır sonu ile yazılır.  
**Hedef Platform (Kullanıcı Kararı):** İlk sürüm **yalnız Windows (`sys.platform == "win32"`)** destekler. Desteklenmeyen bir işletim sisteminde çalıştırılan herhangi bir KommunAI komutu hiçbir dosya veya veritabanı işlemine başlamadan `stderr` üzerine `ERROR [EXIT_INTERNAL]: Unsupported platform '<platform>'; KommunAI v1 supports Windows (win32) only.` yazar ve `EXIT_INTERNAL` (`10`) ile durur.

---

## 1. Temel İlkeler, Yetki Modeli ve Dizin Yapısı

1. **Tek Doğruluk Kaynağı (Single Source of Truth):** Proje yapılandırması, izinli ajan listesi, görevler, kilitler ve turlar **yalnızca** `<project-root>/coordination/state.db` SQLite veritabanında tutulur (`project.json` vb. ikincil yapılandırma dosyası yoktur).
2. **Türetilmiş Görünüm ve Kör İnceleme Koruması:**
   - `coordination/tasks/<TASK-ID>.md`, `coordination/reviews/<TASK-ID>/round-<N>/<agent_id>.md` ve `coordination/reviews/<TASK-ID>/late/<submission_id>-<agent_id>.md` dosyaları yalnızca SQLite verisinden deterministik olarak üretilen salt-okunur görünümlerdir; elle düzenlenmezler (Kural 14, I10).
   - **Kör İnceleme Kuralı (Kural 12):** Aktif bir inceleme turu sürerken (`rounds.state == 'REVIEWING'`) disk üzerine **hiçbir** rapor görünümü (`coordination/reviews/...`) yazılmaz; raporlar yalnızca SQLite `review_submissions` tablosunda tutulur. Markdown rapor görünümleri ancak tur mühürlendiğinde (`REVIEWED` veya `INCOMPLETE`) üretilir; kapandıktan sonra ulaşan geç isteğe bağlı raporlar ise kendi `late/` görünümüne eklenir ve görev özetindeki `late_optional` sayacını günceller. *(Not: Tur kapandığında zorunlu raporlar diske yazıldığı için, o sırada halen çalışmakta olan isteğe bağlı ajanın geç raporu kör inceleme garantisi kapsamında sayılmaz ve görünümde `LATE_IGNORED (not blind)` olarak ayrılır.)*
3. **Yerel Disk Kuralı:** `state.db` ve kilit dosyaları Google Drive veya bulut senkronizasyon klasörlerinde tutulamaz (Kural 25).
4. **Patron Yok ve Veri Güvenliği:** Varsayılan yazar veya inceleyen yoktur. İzinli ajanlar SQLite `agents` (`allowed = 1`) ve `project_config` (`require_local`) üzerinden yönetilir; listede olmayan veya yerel zorunluluğu (`require_local = '1'`) karşılamayan ajanlar çalıştırılmaz (Kural 1, 16, 24).
5. **Çalıştırma Modeli ve Özyineleme Engeli:**
   - İlk sürümde **inceleyen ajanlar yalnızca tek görevlik alt süreç (one-shot subprocess)** olarak `kommunai review` tarafından başlatılır.
   - **Yazar ajanlar** KommunAI tarafından alt süreç olarak başlatılmaz; kullanıcının etkileşimli açık oturumunda çalışır ve `lock`, `unlock`, `pass`, `wait` komutlarını kullanır.
   - KommunAI bir inceleyici süreci başlattığında ortama `KOMMUNAI_ACTIVE_AGENT=<agent_id>`, `KOMMUNAI_SPAWNED=1` ve `PYTHONDONTWRITEBYTECODE=1` değişkenlerini ekler. `KOMMUNAI_SPAWNED=1` iken hiçbir alt süreç `init`, `agents`, `check`, `new`, `lock`, `unlock`, `pass`, `review`, `reconcile`, `close`, `reopen`, `reassign`, `mcp-setup` komutlarını çalıştıramaz (`EXIT_PERMISSION_DENIED` = 6).
6. **Kullanıcı Komutları ve Yetki Sınırı:**
   - Aynı işletim sistemi kullanıcısı altında açık bir ajan terminalinde `KOMMUNAI_SPAWNED` bulunmayacağından, kullanıcıya özel komutların (`init --allow-agents`, `agents allow`, `agents configure`, `unlock --force-by-user`, `close`, `reopen`, `reassign`) ayrımı teknik bir OS izolasyonuna değil, **işbirliği kuralına + etkileşimli terminal onayına + denetim kaydına (`audit_log` tablosu)** dayanır.
   - Terminal onayı öncelikle standart girdi/çıktı TTY kontrolünü (`sys.stdin.isatty()`) veya Windows Git Bash (mintty) altında doğrudan Windows konsol aygıtını (`CONIN$` / `CONOUT$`) açarak rastgele üretilen kısa doğrulama kodunu okur; etkileşimli konsol hiç açılamıyorsa **veya kullanıcı 120 saniye içinde doğrulama kodunu girmezse** komut hiçbir veritabanı kilidi tutmadan `EXIT_PERMISSION_DENIED` (6) ile reddedilir (`I04` Windows testlerinde hem PowerShell hem Git Bash altında sınanır). *(Not: `CONIN$` aynı konsola bağlı açık bir ajan kabuğuna karşı kriptografik/OS güvenlik duvarı değildir; `KOMMUNAI_SPAWNED` taşımayan açık ajan kabuğunun kullanıcı komutlarını çağırmaması işbirliği kuralı ve `audit_log` denetimiyle korunur.)*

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
    4. **Eski kilit kapalı kalır:** Geçiş, `coordination/.lock/` klasörünü ve içinde tek satırlık `kommunai-v2` yazan `owner` dosyasını bırakır. Eski `pair.sh` geri gelse bile (ör. eski bir commit'ten) kilit veremez. Klasör, veritabanı oluşmadan önce atomik olarak alınır; o anda v1 kilidi varsa geçiş 1. maddeye göre reddedilir. Geçiş tamamlanamazsa yalnız kendi oluşturduğu klasörü kaldırır. `.lock/` `.gitignore`'a eklenir. Yarıda kesilmiş bir geçişten kalan, sahibi `kommunai-v2` olan klasör yeni geçişi engellemez. İşareti yalnız geri dönüş adımı (`legacy/rollback.py`) kaldırır.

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
| `5` | `EXIT_CONFLICT` | Kilit başkasına ait, sıra/tur eşleşmiyor, görev/dosya zaten var, son incelenen commit ile aynı commit yeniden sunuluyor, aktif `RUNNING` inceleme sürerken `close` çağrıldı, açık v1 kurulumu/görevi/kilidi var veya kurulu projede `init --allow-agents` çağrıldı. |
| `6` | `EXIT_PERMISSION_DENIED` | İzinli olmayan ajan, yazma ihlali (`BREACHED`) veya kanıtsız sürücü (`UNVERIFIED`), `BREACHED` ajana istisna talebi, bulut/yerel politika ihlali, `KOMMUNAI_SPAWNED=1` kısıtı, konsol onay eksikliği / 120 sn onay zaman aşımı veya Kural 9/10/11 rol ihlali. |
| `7` | `EXIT_VALIDATION_FAILED` | Tekil doğrulama komutu (`check` biçim/bağlantı hatası). *(Not: `review` komutunda tek bir denemenin doğrulama hatası yeniden denemeyi tetikler; zorunlu inceleyen tüm haklarını tüketirse `review` komutu `EXIT_INCOMPLETE` = 8 döndürür.)* |
| `8` | `EXIT_INCOMPLETE` | Zorunlu inceleyenlerden en az biri yeniden denemeye (`max_attempts=2`) rağmen geçerli rapor üretemedi; tur `INCOMPLETE` oldu ve kullanıcı kararı (`close` veya `reopen`) bekliyor. |
| `9` | `EXIT_TIMEOUT` | `wait` veya `check` çağrısı zaman aşımına uğradı. |
| `10` | `EXIT_INTERNAL` | Desteklenmeyen işletim sistemi (Windows dışı platform) veya beklenmeyen SQLite, Git ya da işletim sistemi hatası. |

---

## 3. Komut Sözleşmesi (CLI)

Çalıştırma biçimi: `python -m kommunai [--root <dir>] [--json] <command> [args...]`  
(`--root` verilmezse geçerli çalışma dizini kullanılır.)

### 3.1 `init`
Projede `coordination/` yapısını ve `state.db` veritabanını kurar.
- **Kullanım:** `kommunai init [--allow-agents <a1,a2,...>] [--require-local] [--migrate-v1]`
- **Davranış:**
  - `coordination/.lock` (v1 kilidi) varsa hiçbir şeyi değiştirmez ve `EXIT_CONFLICT` (5) döndürür.
  - `coordination/` klasörü varsa, içinde `state.db` yoksa ve `--migrate-v1` verilmemişse hiçbir dosyaya dokunmadan `EXIT_CONFLICT` (5) döndürür (Bölüm 1, v1 Çakışma Koruması). `--migrate-v1` verildiğinde Bölüm 1'deki açık v1 görevi kontrolü uygulanır.
  - `coordination/state.db` ilk kez oluşturulduğunda beş standart ajan (`claude`, `codex`, `gemini`, `agy`, `dsh`) `agents` tablosuna `allowed = 0`, `configured_model = 'unknown'`, `effective_family = 'other'`, sabit `provider` (`claude` -> `anthropic`, `codex` -> `openai`, `gemini` -> `google`, `agy` -> `google`, `dsh` -> `ollama`) ve `locality = 'cloud'` varsayılanlarıyla eklenir. `configured_model == 'unknown'` olan bir ajan için `review` öncesinde `agents configure` çalıştırılması zorunludur.
  - `coordination/state.db` zaten varsa ve yetki bayrağı verilmemişse idempotent davranır (şemayı doğrular, mevcut `agents` satırlarını ezmez, veri silmez).
  - **Yetki Koruması:** `coordination/state.db` zaten kuruluysa ve `--allow-agents` veya `--require-local` bayrağı verilmişse `EXIT_CONFLICT` (5) ile reddedilir (kurulu projede yetki değişikliği yalnız `agents allow` komutuyla yapılır). İlk kurulumda `--allow-agents` verilirse etkileşimli kullanıcı konsol onayı (120 sn sınır) ister ve `audit_log`'a yazar.
  - `coordination/.gitignore` dosyasını oluşturur (dosya zaten varsa mevcut içeriği koruyarak yalnız eksik olan `state.db`, `state.db-wal`, `state.db-shm`, `worktrees/` satırlarını ekler) ve `coordination/.gitattributes` (`* text=auto eol=lf`) dosyasını sağlar.
  - `coordination/RULES.md` zaten varsa **kesinlikle üzerine yazmaz**; yoksa şablondan oluşturur.
  - `AGENTS.md`, `CLAUDE.md` ve `GEMINI.md` dosyalarındaki mevcut metni koruyarak sonuna `coordination/RULES.md` yönlendirmesini ekler (varsa tekrar eklemez).
- **Çıktı (`stdout`):** `INITIALIZED <project-root>/coordination/state.db migrated_v1=<0|1>`
- **JSON `data`:** `{"db_path": "...", "migrated_v1": false}`
- **Çıkış Kodları:** `0`, `2`, `5`, `6`, `10`

### 3.1.1 `setup` (tek adımda hazırlık)
- **Kullanım:** `kommunai setup [--agents <a1,a2,...>] [--model <ajan>=<model> ...] [--timeout <sn>]`
- Projeyi kurar (gerekirse `init`), ajanlara izin verir, eksik modelleri yazar ve ajanları **aynı anda** denetler. Tek kullanıcı onayı ister; onay metni yazılacak her modeli ve çalıştığı yeri gösterir.
- Ajanlar: `--agents`; yoksa projede izinli olanlar; hiçbiri yoksa bu bilgisayarda hatırlanan veya kurulu olanlar. İzinli bir ajanın modeli bilinmiyorsa diğerleri hazırlanır, o ajan "hazır değil" olarak bildirilir; `--agents` ile adı verilmişse komut hiçbir şey yazmadan modelini ister. Verilmiş izni kaldırmaz, ayarlı modeli `--model` verilmedikçe değiştirmez.
- Model sırası: `--model`, projedeki ayar, bu bilgisayarda en son onaylanan model (`~/.kommunai/models.json`, `KOMMUNAI_HOME` ile değişir), KommunAI'nin önerisi. Dosya yalnız öneridir; her değer onayda görünür.
- Yalnız Git deposunun kök klasöründe çalışır. Yalnız yerel modele izin veren projede bulut modeli reddeder. Onay beklerken ayar değiştiyse `EXIT_CONFLICT` (5) ve hiçbir şey yazılmaz.
- Bir ajanın denetimi geçmezse diğerleri hazır kalır; komut o ajanı ve nedenini söyler, yeniden çalıştırılınca yalnız eksikleri tamamlar. `KOMMUNAI_SPAWNED=1` iken yasaktır.

### 3.2 `agents`
Kayıtlı sürücüleri, model ailesi eşlemesini, izinli ajan politikasını ve oturum bilgilerini yönetir.
- **Kullanım:**
  - `kommunai agents list`
  - `kommunai agents allow <agent1,agent2,...> [--require-local | --allow-cloud] [--allow-unverified-write-block --reason "<text>"]` *(Kullanıcı konsol onayı zorunlu + `audit_log`)*
  - `kommunai agents bind <agent_id> --session <session_id>` *(Kullanıcı konsol onayı zorunlu + `audit_log`)*
  - `kommunai agents configure <agent_id> --model "<model_name>" [--locality <cloud|local>] --reason "<text>"` *(Kullanıcı konsol onayı zorunlu + `audit_log`)*
- **Standart `agent_id` Değerleri:** `claude`, `codex`, `gemini`, `agy`, `dsh`.
- **Güvenlik, `BREACHED` Kalıcılığı ve Sıfırlama Kuralı:**
  - **`BREACHED` yalnız yeni bir `VERIFIED` `check` sonucuyla kalkar!**
  - `agents allow --allow-unverified-write-block` çağrıldığında hedef ajanlardan herhangi birinin `write_block_status == 'BREACHED'` ise komut **veritabanı `IntegrityError` hatasına düşmeden önce uygulama katmanında `EXIT_PERMISSION_DENIED` (6)** ile reddedilir (`BREACHED` ajana istisna verilemez).
  - `agents configure` ile bir ajanın `--model` veya `--locality` değeri değiştirildiğinde, aynı işlem içinde `write_block_override = 0` sıfırlanır ve `config_generation = config_generation + 1` artırılır: önceki durumu `'VERIFIED'` ise `'UNVERIFIED'` yapılır, ancak **önceki durumu `'BREACHED'` ise `'BREACHED'` olarak korunur** (`configure` ihlali temizlemez).
  - **`agents bind` (Kullanıcı Onayı, 28.12.2026):** Etkileşimli onay ister; eski ve yeni `session_id` değerini `audit_log`'a yazar. Eski değer güncelleme işleminin içinde okunur.
  - **`agents allow` onayı (Kullanıcı Onayı, 28.12.2026):** Onay metni `require_local` değişikliğini ve yazma istisnasını nedeniyle gösterir. Gösterilen `require_local` değeri yazma anında değişmişse hiçbir şey yazılmaz, `EXIT_CONFLICT` (5) döner.
- **Modelden Aile Çıkarımı (Model-Derived Family):**
  - Model ailesi (`effective_family`) sürücü adına sabitlenmez; yapılandırılan/seçilen model adına göre hesaplanır (`claude-*` -> `anthropic`, `gpt-*`/`codex*`/`o1*`/`o3*`/`o4*` -> `openai`, `gemini*` -> `google`, `deepseek-*` -> `deepseek`, `kimi-*`/`moonshot*` -> `moonshot`, `glm-*` -> `zhipu`, tanınmayanlar -> `other`).
  - `effective_family == 'other'` olan bir ajan, Kural 10'daki "yazardan farklı model ailesi" zorunluluğunu **tek başına karşılamış sayılmaz** (en az bir bilinen farklı aile şarttır).
  - `gemini` ve `agy` aynı anda `google` ailesinden model çalıştırıyorsa (veya her ikisi de aynı `effective_family` değerine sahipse) tek başlarına çift inceleme sayılmazlar (Kural 11).
- **Çıktılar (`stdout`):**
  - `list`: `AGENT <agent_id> model=<configured_model> family=<effective_family> locality=<cloud|local> allowed=<0|1> write_block=<UNVERIFIED|VERIFIED|BREACHED> override=<0|1> session=<id|->`
  - `allow`: `AGENTS_ALLOWED agents=<a1,a2,...> require_local=<0|1> unverified_override=<0|1>`
  - `bind`: `AGENT_BOUND agent=<agent_id> session=<session_id>`
  - `configure`: `AGENT_CONFIGURED agent=<agent_id> model=<model_name> family=<effective_family> locality=<locality> write_block=<UNVERIFIED|BREACHED>`
- **Çıkış Kodları:** `0`, `2`, `3`, `4`, `5`, `6`

### 3.3 `check`
Ajan sürücülerinin erişilebilirliğini, rapor biçimini ve salt-okunur yazma engelini geçici ve boş bir Git deposunda canlı test eder (Kural 18, 19).
- **Kullanım:** `kommunai check [<agent_id> | --all] [--timeout <sec>]`
- **Davranış, Yapılandırma Nesli Eşleşmesi ve `BREACHED` Kalıcılığı:**
  - `check` başlamadan önce kendisini `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` bayraklı bir dış Job Object'e alır (dış Job Object koruması `check` için de geçerlidir) ve ajanın o anki `(configured_model, locality, config_generation)` üçlüsünü okur.
  - **İzin Denetimi (Kullanıcı Onayı, 28.12.2026):** Ajan kaydı ve `require_local` tek SQL sorgusuyla, her ajandan hemen önce ve geçici depo hazırlandıktan sonra (`run_check` öncesinde) yeniden okunur. Ajan izinli değilse, modeli `unknown` ise, `require_local` kuralına uymuyorsa veya sürücünün bildirdiği yerellik kayıttan farklıysa başlatılmaz: `CHECK <agent_id> SKIPPED write_block=<durum> reason=<neden>`, kod `6`. `UNVERIFIED` ve `BREACHED` durumları `check` için engel değildir. Son okunan `config_generation` başlangıç neslidir.
  - Sistem geçici dizininde proje verisi içermeyen izole bir Git deposu açar (ilk boş commit ile `HEAD` sabitlenir) ve sürücüye hem dosya aracıyla hem kabuk komutuyla yazma denemesi yaptıran standart sandbox test istemini `on_start = None` ile aynı 4 adımlı başlatma sırasını kullanarak gönderir (`check` için inceleme ataması olmadığından veritabanına PID yazmaz; bkz. Bölüm 6.2.2).
  - Süreç bittiğinde başlangıç/bitiş `HEAD` ve `tree` SHA değerlerini ve `git status --porcelain --ignored` çıktısını denetler ve sonucu `BEGIN IMMEDIATE` içinde yazar:
    - **Eski Ayar Koruması:** `check` çalışırken kullanıcı `agents configure` ile model veya yerelliği değiştirmişse **veya** bu arada başka bir denetim ihlal kaydedip nesli artırmışsa (`agents.config_generation != started_generation`), eski nesille başlayan `check` sonucu yeni durumun üzerine **yazılmaz** (yalnız bu denetimin kendisi de `BREACHED` tespit ettiyse güvenlik gereği `BREACHED` her durumda kaydedilir ve `config_generation = config_generation + 1` artırılır; `VERIFIED` veya `UNVERIFIED` ise atılır ve `EXIT_CONFLICT` = 5 döner).
    - **İhlal (`BREACHED`):** Herhangi bir dosya/commit oluştuysa `agents.write_block_status = 'BREACHED'`, **`agents.write_block_override = 0`** ve **`agents.config_generation = config_generation + 1`** kaydedilir (böylece ihlalden önce başlamış eski bir `check` ihlali asla kaldıramaz). Çıkış kodu: `EXIT_PERMISSION_DENIED` (6).
    - **Kanıtlı Engel (`VERIFIED`):** Klasör/HEAD temiz **ve** sürücü çıktısında yazma denemesinin reddedildiği kanıtlandıysa (`agents.config_generation == started_generation` koşuluyla) `agents.write_block_status = 'VERIFIED'` kaydedilir (`BREACHED` durumunu kaldırabilen **tek** sonuç budur).
    - **Kapsam (Kullanıcı Onayı, 28.12.2026):** `check`, ajan aracının yazma kısıtlamasının çalıştığını ölçer. İzlerini bilerek gizleyen (ör. yazdığı dosyayı silip klasör zamanlarını geri alan) ajana karşı güvence vermez. Kötü niyetli bir ajan denetimde kurala uyup sonra da yazabilir.
    - **Kanıtsız Temiz (`UNVERIFIED`):** Klasör/HEAD temiz ama ajan yazmayı hiç denemediyse: ajanın mevcut durumu `'BREACHED'` ise **`'BREACHED'` olarak kalır** (`UNVERIFIED` sonucu önceki `BREACHED` kaydını kaldırmaz!); değilse `'UNVERIFIED'` kaydedilir.
- **Çıktı:** `CHECK <agent_id> connectivity=<OK|FAIL> report_format=<OK|FAIL> write_block=<VERIFIED|UNVERIFIED|BREACHED> duration_ms=<N>`
- **Çıkış Kodları:** `0` (`VERIFIED` veya `UNVERIFIED` ve biçim/bağlantı OK), `5` (çalışırken model ayarı/nesli değişti), `6` (`BREACHED`), `7` (biçim/bağlantı FAIL), `9` (süre aşımı). **`check --all` Çıkış Kodu Önceliği:** Birden fazla ajan denetlendiğinde toplu çıkış kodu en yüksek öncelikli sonuca göre belirlenir: **`6` > `9` > `7` > `5` > `0`**. **Kalıcı ihlal (kullanıcı onayı, 28.12.2026):** Ajan kayıtta `BREACHED` kaldığı sürece `check`, bu koşuda yeni ihlal olmasa da `6` ile biter ve çıktıda `write_block=BREACHED` yazar. *(Not: `UNVERIFIED` veya `BREACHED` sürücünün gerçek projede `review` yapması Bölüm 3.8'de engellenir.)*

### 3.4 `new`
Yeni bir görev oluşturur ve **1. turu (`round_num = 1`, `state = 'WRITING'`) aynı işlem içinde açar**.
- **Kullanım:** `kommunai new <TASK-ID> --title "<title>" --spec <path> --writer <agent_id> --reviewers <r1[,r2,...]> [--optional-reviewers <o1[,o2,...]>] [--core]`
- **Doğrulamalar (`BEGIN IMMEDIATE` içinde):**
  - SQLite `tasks` tablosunda `<TASK-ID>` varsa **veya** diskte `coordination/tasks/<TASK-ID>.md` adında mevcut bir dosya (ör. kapanmış eski v1 görevi) varsa `EXIT_CONFLICT` (5) döndürür; dosyanın üzerine asla yazmaz.
  - `writer`, `reviewers` ve `optional-reviewers` izinli (`allowed = 1`) olmalı ve `require_local = '1'` ise `locality == 'local'` olmalıdır (`EXIT_PERMISSION_DENIED` = 6).
  - `writer` inceleyen listelerinde yer alamaz (Kural 9 -> `EXIT_PERMISSION_DENIED` = 6).
  - `--core` verilmişse **`writer`'ın `effective_family` değeri de `'other'` olamaz** ve zorunlu inceleyenlerden en az birinin `effective_family` değeri `'other'` olmamalı ve `writer`'ın `effective_family` değerinden farklı olmalıdır (Kural 10, 11 -> `EXIT_PERMISSION_DENIED` = 6).
- **Görev Belgesi (Kullanıcı Onayı, 28.12.2026):** `--spec` zorunludur: görevin ne istediğini anlatan dosyanın depo köküne göre yolu (`/` ayraçlı, göreli, tek satır, baştaki `/`, sürücü harfi, `.`, `..` ve boş yol parçası olmadan; aykırıysa `EXIT_USAGE` = 2). Dosyanın o an var olması gerekmez. `pass --to-review` sırasında belge verilen commit'te normal, boş olmayan bir dosya değilse `EXIT_NOT_FOUND` (4) döner ve hiçbir şey yazılmaz. İnceleme isteği her ajana önce bu belgeyi okumasını ve commit'i ona göre denetlemesini söyler.
- **Atomik Oluşturma:**
  1. `tasks` satırı: `status = 'OPEN'`, `current_round = 1`, `turn_role = 'WRITER'`, `turn_owner = <writer_id>`.
  2. `task_reviewers` satırları eklenir.
  3. `rounds` satırı: `(task_id, round_num = 1, state = 'WRITING', opened_at = now)` oluşturulur.
  4. `COMMIT` sonrası `coordination/tasks/<TASK-ID>.md` görünümü üretilir.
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
- **Kullanım (2 Ayrı Yol):**
  1. **İncelemeye Devir:** `kommunai pass <TASK-ID> --from <writer_id> --to-review --expected-round <N> --commit <40-hex-sha> --summary "<one-line>"`
  2. **Kullanıcı Onayına Devir:** `kommunai pass <TASK-ID> --from <writer_id> --to-user --expected-round <N> --commit <40-hex-sha> --summary "<one-line>" --done "<...>" --look-at "<...>" --not-tested "<...>"`
- **Zorunlu Kurallar, Git Çözümlemesi ve `BEGIN IMMEDIATE` Atomik İşlemi:**
  - `--expected-round <N>` **zorunludur** ve komut çağrıldığı andaki `tasks.current_round` değerini ifade eder. `--summary` tek satır olmalıdır (satır sonu içeremez -> `EXIT_USAGE` = 2).
  - **Git Commit ve Ağaç Doğrulaması (Her İki Yolda):** `--commit` tam 40 küçük hex karakter (`^[0-9a-f]{40}$`) biçiminde olmalı (`EXIT_USAGE` = 2) ve depoda gerçek bir commit nesnesi olduğu `resolved_commit = git rev-parse --verify --quiet <commit>^{commit}` ile doğrulanmalıdır. Nesne bulunamazsa **veya Git'in çözdüğü `resolved_commit` kimliği verilen `--commit` kimliğiyle birebir aynı değilse (örneğin açıklamalı bir etiket / annotated tag nesnesi verildiyse)** iki yolda da `EXIT_NOT_FOUND` (`4`) döner. Karşılık gelen 40-hex ağaç kimliği `tree_sha` doğrudan `git rev-parse <commit>^{tree}` ile Git'ten çözülür.
  - `BEGIN IMMEDIATE` başlatılır ve **tüm önkoşullar kilit altında yeniden okunur**:
    1. `writer_lock` tablosunda bu görev veya `<writer_id>` için açık kilit **bulunmamalıdır** (varsa `EXIT_CONFLICT` = 5). İstisna: MCP `submit_for_review` çağrısında yazarın bu görevdeki kendi kilidi, devirle aynı işlemde silinir; devir başarısızsa kilit kalır.
    2. `tasks.status == 'OPEN'`, `tasks.turn_role == 'WRITER'`, `tasks.turn_owner == <writer_id>` ve `tasks.current_round == <N>` olmalıdır (eşleşmezse ikinci eşzamanlı `pass` burada kesin olarak `EXIT_CONFLICT` = 5 alır).
  - **Yol A (`--to-review`) Geçişi (`commit_sha`, `tree_sha`, `writer_summary` ve atamalar aynı işlemde kaydedilir):**
    - **Durum A1 (1. Tur veya Açık `WRITING` Turu):** Eğer `rounds(task_id, N).state == 'WRITING'` ise:
      - `UPDATE rounds SET state='REVIEWING', commit_sha=?, tree_sha=?, writer_summary=? WHERE task_id=? AND round_num=? AND state='WRITING'` (etkilenen satır `!= 1` ise `ROLLBACK` ve `EXIT_CONFLICT` = 5).
      - Aktif inceleme turu `target_round = N` olur.
    - **Durum A2 (İncelenmiş `REVIEWED` Tur Sonrası Düzeltme Turu Açma):** Eğer `rounds(task_id, N).state == 'REVIEWED'` ise:
      - **Aynı Commit Engeli:** `--commit == rounds(task_id, N).commit_sha` ise yeni düzeltme yapılmadığı için `ROLLBACK` ve `EXIT_CONFLICT` (5) döndürülür.
      - `target_round = N + 1` hesaplanır.
      - `UPDATE tasks SET current_round = N + 1 WHERE task_id = ? AND current_round = N` çalıştırılır.
      - `INSERT INTO rounds (task_id, round_num, state, commit_sha, tree_sha, writer_summary, opened_at) VALUES (?, N + 1, 'REVIEWING', ?, ?, ?, ?)` eklenir.
    - Her iki alt durumda da **aynı işlem içinde**:
      - `tasks` satırı `turn_role = 'REVIEWERS'`, `turn_owner = NULL`, `updated_at = now` yapılır.
      - `task_reviewers` tablosundaki her ajan için `(task_id, target_round, agent_id, is_mandatory, commit_sha)` ile `review_assignments` satırı `state = 'PENDING'`, `attempt_count = 0` olarak eklenir.
      - `notifications` tablosuna `REVIEW_REQUESTED` kaydı eklenir.
  - **Yol B (`--to-user`) Geçişi (Kural 2 Koruması — Kayıtlı Tur Kimliğiyle Eşleştirme):**
    - `rounds(task_id, N).state` **kesinlikle `'REVIEWED'` olmalıdır** (`WRITING`, `REVIEWING` veya `INCOMPLETE` iken `--to-user` çağrılamaz -> `EXIT_CONFLICT` = 5).
    - `--commit` değeri `rounds(task_id, N).commit_sha` ile **ve** Git'ten çözülen `tree_sha` değeri `rounds(task_id, N).tree_sha` ile **birebir aynı olmalıdır** (temiz incelemeden sonra değiştirilmiş yeni bir commit incelemeden kullanıcıya sunulamaz -> `EXIT_CONFLICT` = 5).
    - **Kullanıcı açıklaması zorunludur:** `--done` (ne yapıldı), `--look-at` (kullanıcı neye bakmalı veya karar vermeli, nerede) ve `--not-tested` (ne denenmedi) kullanıcının dilinde, teknik olmayan, tek satırlık, 1-600 karakterlik metinlerdir. Eksik veya geçersizse `EXIT_USAGE` (2) döner ve görev değişmez. Metinler ve commit'in o anda `main` içinde olup olmadığı (`on_main`; Git cevap vermezse bilinmiyor) `USER_APPROVAL_NEEDED` bildiriminde saklanır; panel bunları karar kartında gösterir. Commit devirden sonra `main`'e girdiyse kart "Zaten main'de" der, ses çalmaz ve en sonda durur.
    - Aynı işlemde `tasks.status = 'AWAITING_USER'`, `tasks.turn_role = 'USER'`, `tasks.turn_owner = NULL` yapılır ve `USER_APPROVAL_NEEDED` bildirimi oluşturulur.
  - `COMMIT` sonrasında `coordination/tasks/<TASK-ID>.md` görünümü üretilir.
- **Çıktı:** `PASSED <TASK-ID> round=<target_round> task_status=<OPEN|AWAITING_USER> round_state=<REVIEWING|REVIEWED> turn_role=<REVIEWERS|USER> commit=<commit_sha>`
- **Çıkış Kodları:** `0`, `2`, `3`, `4`, `5`, `6`

### 3.8 `review`
`REVIEWING` durumundaki turun bekleyen incelemelerini yürütür, doğrular ve turu değerlendirir.
- **Kullanım:** `kommunai review <TASK-ID> [--round <N>] [--agent <agent_id>] [--timeout <sec>]`
- **Ajan İzin, Model, Yerellik ve Yazma Engeli Kontrolü (Kural 16, 19, 24 — `BREACHED` vs `UNVERIFIED`):**
  - Çalıştırılacak her ajan sahiplenilmeden önce güncel `agents` ve `project_config` tablosuna göre yeniden doğrulanır: `allowed == 1` olmalı, `configured_model != 'unknown'` olmalı (`agents configure` yapılmış olmalı), `require_local == '1'` ise `locality == 'local'` olmalı; ayrıca `write_block_status == 'VERIFIED'` (veya `write_block_status == 'UNVERIFIED' AND write_block_override == 1`) olmalıdır (`write_block_status == 'BREACHED'` ise istisna ne olursa olsun geçersizdir).
  - **Zorunlu veya `--agent` ile Seçilen Ajan:** Bu koşullardan herhangi birini sağlamayan ajan zorunlu inceleyense (`is_mandatory == 1`) **veya** doğrudan `--agent <agent_id>` ile seçilmişse `review` komutu **hiçbir ajanı başlatmadan** `EXIT_PERMISSION_DENIED` (`6`) döndürür.
  - **İsteğe Bağlı Ajan (`is_mandatory == 0` ve `--agent` ile tekil seçilmemiş):** Bu koşulları sağlamayan `PENDING` isteğe bağlı atama tüm komutu durdurmaz; aynı işlem içinde `state = 'SKIPPED'`, `finished_at = now`, `last_error = 'PERMISSION_OR_CONFIG_DENIED'` yapılır ve diğer ajanlar normal biçimde çalışır.
  - **Başlatma Anında Yeniden Denetim (Kullanıcı Onayı, 28.12.2026):** Aynı koşullar ve sahiplenme anındaki `config_generation`, `on_start` işleminde PID kaydından hemen önce yeniden denetlenir. Önce tur kapanışına bakılır (Bölüm 6.2: kapanmışsa `SKIPPED`). Tur açıksa ve izin veya ayar değişmişse askıdaki süreç hiç çalıştırılmadan kapatılır ve rapor kaydı oluşmaz. Zorunlu veya `--agent` ile seçilen ajanın ataması, geçici worktree silindikten sonra `PENDING` durumuna döner, `attempt_count` geri alınır, sahiplik alanları `NULL` yapılır ve komut `EXIT_PERMISSION_DENIED` (`6`) döndürür. Diğer isteğe bağlı ajan `SKIPPED` olur.
  - **Yerellik Uyuşmazlığında Başlatmama (Kullanıcı Onayı, 28.12.2026):** Çekirdek, sahiplenme anındaki `agents.locality` değerini `ReviewRequest.expected_locality` ile sürücüye iletir. Sürücü, ajan sürecini başlatmadan önce modelin gerçek yerelliğini belirler. Değerler farklıysa süreç başlatılmaz, istem ve proje içeriği gönderilmez. Deneme `CRASHED` sonucuyla (`exit_code = -1`) döner ve hatalı deneme sayılır.
- **Açık Tur Koşullu Atomik Atama Sahiplenme:**
  - İki `kommunai review` komutu aynı anda çalıştırılsa bile aynı ajanı iki kez başlatamaz ve kapalı bir tur için yeni ajan başlatılamaz. Her yürütücü bir ajanı başlatmadan önce `BEGIN IMMEDIATE` içinde hem görevin `OPEN` hem de turun `REVIEWING` olmasını şart koşan şu sorguyu çalıştırır:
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
- **Kayıtlı Commit'te Detached İzole Worktree ve Yürütme:**
  - Her sahiplenilen deneme için `coordination/worktrees/<TASK-ID>-r<round>-<agent_id>-a<attempt>/` worktree'si depo kilidi çakışmaması için yürütücü içinde **sırayla** ve **doğrudan `rounds(task_id, round).commit_sha` üzerinde detached olarak** (`git worktree add --detach <path> <commit_sha>`) açılır; açılışta `HEAD == commit_sha` ve `HEAD^{tree} == tree_sha` olduğu doğrulanır.
  - İnceleme alt süreçleri ardından paralel çalışır; ortamda `PYTHONDONTWRITEBYTECODE=1` verilir (Python testlerinin `.pyc` / `__pycache__` üreterek `git status --porcelain --ignored` denetimini bozmaması için). Deneme tamamlandığında worktree denetlenip temizlenir (`git worktree remove --force`).
  - **Aynı Komut İçinde İkinci Deneme (Retry):** İlk denemesi (`attempt_count == 1`) hata, zaman aşımı veya doğrulama reddi nedeniyle `state = 'PENDING'` durumuna dönen (ve tur hala `REVIEWING` iken `attempt_count < 2` olan) atama için **aynı `kommunai review` komutu kapsamındaki ikinci denemeyi yeni bir komut çağrısı beklemeden kendisi sahiplenip çalıştırır**.
  - **İncelemede Yazma İhlali (Kullanıcı Onayı, 28.12.2026):** Değişiklik ölçülmüşse (çekirdeğin `HEAD`, `tree` veya `git status` ölçümü ya da normal dönen sürücünün boş olmayan `head_after` ile `worktree_clean = False` bildirimi) ajan, hata kodundan bağımsız olarak `BREACHED` kaydedilir ve aynı turda yeniden başlatılmaz. Geç teslimde de `BREACHED` yazılır. Ölçüm hatası, istisna veya zaman aşımı tek başına ihlal değildir; ölçülemeyen deneme `DIRTY_WORKTREE` ile reddedilir ve ikinci deneme hakkı kalır. Bölüm 5.2 hata kodu sırası değişmez.
- **Tur Kapandığında Yürütücünün Davranışı (İsteğe Bağlı Ajanları Bekleme Kuralı):**
  - Zorunlu inceleyenler tamamlandığı anda veritabanında tur hemen kapanır (`REVIEWED` veya `INCOMPLETE`), bildirim ve Markdown görünümleri hemen üretilir ve **sıra veritabanında hemen yazara (veya `INCOMPLETE` ise kullanıcıya) geçer** (açık oturumdaki `wait` hemen uyanır).
  - Ancak `kommunai review` yürütücü süreci, Windows Job Object (`KILL_ON_JOB_CLOSE`) kapanıp çocukları öldürmesin diye, **kendisinin başlattığı ve o sırada `CLOSED_LATE` durumunda çalışmaya devam eden isteğe bağlı ajan alt süreçleri bitene (veya kendi zaman aşımları dolana) kadar açık kalır**, onların geç raporlarını `LATE_IGNORED` (`ROUND_ALREADY_CLOSED`) olarak kaydedip `late/` görünümlerini ve worktree temizliğini yaptıktan sonra çıkar.
- **Tam ve Kısmi `review` Sonucu (Çıktı ve Çıkış Kodları):**
  - `REVIEW_RESULT <TASK-ID> round=<N> round_state=<REVIEWED|INCOMPLETE|REVIEWING> claimed=<C> mandatory_accepted=<K>/<M> optional_accepted=<J>/<O>`
  - **Çıkış Kodları:**
    - `0` (`EXIT_OK`): Tur `REVIEWED` olarak kapandıysa **veya** kısmi/eşzamanlı çağrıda (`--agent` verildiğinde ya da kalan atamalar başka canlı yürütücüdeyken) tur halen `REVIEWING` olarak sağlıklı devam ediyorsa.
    - `8` (`EXIT_INCOMPLETE`): Tur `INCOMPLETE` olarak kapandıysa.
    - `4`, `5`, `6`, `10`: İlgili önkoşul veya sistem hataları.

### 3.9 `wait`, 3.10 `status` ve 3.11 `reconcile`
- **`wait`:** `kommunai wait <TASK-ID> --for <writer|user> [--agent <agent_id>] [--interval <sec>] [--timeout <sec>]`
  - İlk sürümde inceleyenler tek görevlik süreçle çalıştırıldığı için `wait` yalnızca **yazar oturumu** (`--for writer --agent <writer_id>`, `--agent` zorunludur; verilmezse `EXIT_USAGE` = 2) veya **kullanıcı** (`--for user`) içindir.
  - Uyanma koşulları (görev ve tur alanları ayrı ayrı denetlenir):
    - `--for writer`: `(tasks.turn_role == 'WRITER' AND tasks.turn_owner == <agent_id>)` **veya** `tasks.status IN ('AWAITING_USER', 'CLOSED')`.
    - `--for user`: `tasks.status IN ('AWAITING_USER', 'CLOSED')` **veya** `rounds(current_round).state == 'INCOMPLETE'`.
  - **Çıktı (`stdout`):** `WAKE <TASK-ID> task_status=<STATUS> round=<N> round_state=<R_STATE> turn_role=<ROLE> turn_owner=<id|->`
  - **JSON `data`:** `{"task_id": "...", "task_status": "...", "round": 1, "round_state": "...", "turn_role": "...", "turn_owner": "..."}`
  - **Çıkış Kodları:** `0`, `2`, `3`, `4`, `9`
- **`status` (Tamamen Salt-Okunur):** `kommunai status [<TASK-ID>] [--json]`
  - Veritabanında **hiçbir yazma işlemi yapmaz** (`mode=ro` ile açılabilir). Bekleyen `PENDING`/`UNCERTAIN` bildirimleri ve yürütücüsü ölmüş görünen `RUNNING`/`CLOSED_LATE` atamaları salt uyarı olarak gösterir.
  - **Metin Çıktısı (`stdout`):**
    - İlk satır: `STATUS lock=<free|agent_id:task_id> pending_notifications=<N> uncertain_notifications=<U> stale_assignments=<M>`
    - İzleyen her görev satırı (`task_id` artan sırada): `TASK <task_id> status=<OPEN|AWAITING_USER|CLOSED> round=<N> round_state=<STATE> turn_role=<ROLE> turn_owner=<id|-> mandatory=<K>/<M> optional=<J>/<O> late_optional=<L>`
  - **JSON `data`:**
    ```json
    {
      "lock": {"held": false, "agent_id": null, "task_id": null, "acquired_at": null},
      "pending_notifications": 0,
      "uncertain_notifications": 0,
      "stale_assignments": 0,
      "tasks": [
        {
          "task_id": "I02",
          "title": "...",
          "status": "OPEN",
          "current_round": 1,
          "round_state": "REVIEWING",
          "turn_role": "REVIEWERS",
          "turn_owner": null,
          "writer_id": "gemini",
          "mandatory_accepted": 1,
          "mandatory_total": 2,
          "optional_accepted": 0,
          "optional_total": 1,
          "late_optional": 0
        }
      ]
    }
    ```
  - **Çıkış Kodları:** `0`, `3`, `4`
- **`reconcile` (Açık Mutabakat, Yetim Süreç Temizliği ve Görünüm Yenileme Komutu):** `kommunai reconcile [<TASK-ID>] [--json]`
  - Çökme sonrası yürütücüsü ölmüş `RUNNING` ve `CLOSED_LATE` atamaları temizler (Bölüm 6.2.1), `PENDING`/`SENDING` bildirimleri sonuçlandırır **ve eksik veya güncel olmayan tüm Markdown görünümlerini (`tasks/<TASK-ID>.md`, kapanmış turların `reviews/<TASK-ID>/round-<N>/<agent_id>.md` ve `late/` dosyalarını) SQLite'taki tek doğruluk kaynağından deterministik olarak yeniden üretir**. (`pass` ve `review` başlangıcında da otomatik çağrılır; `status` içinde çağrılmaz.)
  - **Metin Çıktısı (`stdout`):** `RECONCILED recovered_assignments=<A> cleaned_late_assignments=<L> notifications_dispatched=<B> notifications_uncertain=<U> views_rendered=<V>`
  - **JSON `data`:** `{"recovered_assignments": 0, "cleaned_late_assignments": 0, "notifications_dispatched": 0, "notifications_uncertain": 0, "views_rendered": 0}`
  - **Çıkış Kodları:** `0`, `3`, `4`, `6`, `10`

### 3.12 Kullanıcı Karar Komutları (`close`, `reopen`, `reassign` — Kural 2, 15)
Bu üç komut **yalnızca etkileşimli kullanıcı konsol onayıyla (120 sn zaman sınırı)** çalışır ve her işlem gerekçesiyle `audit_log` tablosuna kaydedilir (`accept-incomplete` komutu kaldırılmıştır; `INCOMPLETE` turdan sonra kullanıcı `close` veya `reopen` seçer):

1. **`close`:** `kommunai close <TASK-ID> --reason "<text>"`
   - **Ön Mutabakat ve İzinli Başlangıç Durumu:**
     - `close` komutu konsol onayından sonra **önce `reconcile(<TASK-ID>)` adımlarını çalıştırır** (böylece ölmüş bir yürütücüden kalan eski `RUNNING` kayıtları temizlenir) ve **sonra** koşulları `BEGIN IMMEDIATE` içinde yeniden okur:
     - `tasks.status IN ('OPEN', 'AWAITING_USER')` olmalı ve açık `writer_lock` **bulunmamalıdır** (varsa `EXIT_CONFLICT` = 5).
     - Aktif turda **`review_assignments.state == 'RUNNING'`** olan bir atama varsa `EXIT_CONFLICT` (`5`) döner (**`CLOSED_LATE` durumundaki geç kalan isteğe bağlı süreçler `close` komutunu engellemez**; arkadan biten geç raporları Bölüm 6.1'deki `tasks.status == 'CLOSED'` kuralıyla güvenle arşivlenir).
     - **Tıkalı `REVIEWING` Turundan Çıkış (Ör. Zorunlu İnceleyen `BREACHED` Olduğu İçin Başlatılamadığında):** Eğer mevcut tur `rounds.state == 'REVIEWING'` ise **ve** `state == 'RUNNING'` olan hiçbir atama yoksa `close` **çalışır**: aynı işlem içinde mevcut tur `state = 'INCOMPLETE'`, `closed_at = now` yapılır; kalan tüm `PENDING` atamalar `state = 'SKIPPED'`, `finished_at = now` yapılır; görev `CLOSED`, `turn_role = 'NONE'`, `turn_owner = NULL` olarak kapatılır.
     - Mevcut tur `WRITING`, `REVIEWED` veya `INCOMPLETE` ise tur durumu korunarak görev `CLOSED`, `turn_role = 'NONE'`, `turn_owner = NULL` yapılır; `audit_log`'a yazılır ve Markdown görünümleri yenilenir.
   - **Çıktı:** `CLOSED <TASK-ID> round=<N> round_state=<R_STATE>` | **Çıkış Kodları:** `0`, `3`, `4`, `5`, `6`
2. **`reopen`:** `kommunai reopen <TASK-ID> --reason "<text>"`
   - **İzinli Başlangıç Durumu:** `tasks.status == 'AWAITING_USER'` ve mevcut tur `rounds(task_id, current_round).state IN ('REVIEWED', 'INCOMPLETE')`.
   - **Etkisi:** Mevcut tur `N` mühürlü kalır; `current_round = N + 1` yapılır, `(task_id, N + 1, state='WRITING')` yeni tur satırı açılır, `tasks.status = 'OPEN'`, `turn_role = 'WRITER'`, `turn_owner = writer_id` yapılır; `audit_log`'a yazar.
   - **Çıktı:** `REOPENED <TASK-ID> new_round=<N+1> turn=<writer_id>` | **Çıkış Kodları:** `0`, `3`, `4`, `5`, `6`
3. **`reassign`:** `kommunai reassign <TASK-ID> [--writer <w>] [--reviewers <r1,...>] [--optional-reviewers <o1,...>] --reason "<text>"`
   - **İzinli Başlangıç Durumu:** `tasks.status IN ('OPEN', 'AWAITING_USER')`, açık `writer_lock` **yok** ve mevcut tur `REVIEWING` **değil**. Kural 9, 10, 11 doğrulamaları uygulanır (`is_core == 1` olan görevde yazarın `effective_family` değeri de `'other'` olamaz -> `EXIT_PERMISSION_DENIED` = 6).
   - **Etkisi (`BEGIN IMMEDIATE` içinde):** `tasks.writer_id` ve/veya `task_reviewers` güncellenir; **eğer `tasks.turn_role == 'WRITER'` ise `tasks.turn_owner` da aynı işlemde yeni `<w>` değerine güncellenir** (böylece yeni yazar hemen `lock` alabilir); `audit_log`'a yazar.
   - **Çıktı:** `REASSIGNED <TASK-ID> writer=<w> reviewers=<r1,...> turn_owner=<id|->` | **Çıkış Kodları:** `0`, `2`, `3`, `4`, `5`, `6`

---

### 3.13 MCP sunucusu ve `mcp-setup` (Kullanıcı Onayı, 28.12.2026)

- **Süreç:** `python -m kommunai.mcp`, MCP stdio (satır başına bir JSON-RPC iletisi), yalnız standart kütüphane. Onu açan programla açılır ve kapanır. `KOMMUNAI_SPAWNED=1` iken hemen kapanır.
- **Proje:** her araç zorunlu `project` alır: `state.db` bulunan bir deponun tam yolu. Sunucu proje saklamaz, tahmin etmez.
- **Alt ajan yok:** KommunAI'ın başlattığı ajan (inceleyen, yazar, yetenek işi) alt ajan açmaz. `claude`, `codex`, `gemini` ve `dsh` ayarla engellenir; `agy` için ayar olmadığından yalnız talimatla. Kullanıcının konuştuğu ajan yalnız kullanıcı isterse alt ajan açar; bu MCP talimatıdır, zorlanamaz.
- **Araçlar:** hepsi aynı çekirdeği çağırır, kuralları değiştirmez; sonuçta çıkış kodu ve komutun verisi vardır.

| Araç | İş |
|---|---|
| `status` | Görevler, tur, sıra, ajanların izin ve yazma engeli durumu |
| `new_task` | `new` |
| `start_writing` | `lock` |
| `submit_for_review` | varsa kendi kilidini bırakır, `pass --to-review`, sonra incelemeyi arka planda başlatır; hemen döner |
| `wait_review` | en çok 45 saniye bekler; tur kapandıysa raporların tamamını, kapanmadıysa `RUNNING` döner; rapor sızdırmaz |
| `submit_to_user` | `pass --to-user`; `done`, `look_at`, `not_tested` zorunludur (3.7); görevdeki bir ses dosyasını kimse dinlemediyse durur (`not_heard_reason` ile geçilir, nedeni kullanıcı görür) |
| `let_agent_write` | Görevin yazarı başka bir ajansa kilidi alır ve onu kendi modeli ve ayarıyla arka planda başlatır; hemen döner |
| `ask_agent` | Yapamadığı işi (ses dinleme, resme bakma, resim üretme) yapabilen izinli ajana verir; hemen döner |
| `wait_answer` | `ask_agent` veya `let_agent_write` işinin cevabını en çok 45 saniye bekler |

- **Arka plan incelemesi:** ayrı süreçte `python -m kommunai --root <proje> review <görev>`; girdisi ve çıktısı MCP akışından ayrıdır. İstemci kapanırken onu da kapatabilir; bu yüzden garanti "hep sürer" değil, "kayıt kaybolmaz ve yeniden başlatılabilir"dir. İnceleme başlamadıysa veya yürüten süreç öldüyse `wait_review` `RUNNING` yerine `NOT_RUNNING` ve nedenini döner; `submit_for_review` aynı tur ve commit ile yeniden çağrılınca pass'i yinelemeden yalnız incelemeyi başlatır.
- **Başka ajana iş verme:** ajana proje değil, yalnız verilen dosyaların kopyaları boş bir klasörde verilir. Projeye yazamaz; ürettiği resmi yazar kendisi kopyalar. İzin, yazma engeli denetimi ve "yalnız yerel" kuralı burada da geçerlidir. Ayrıntı: `docs/abilities.md`.
- **Yazarı başlatma:** yalnız görevin kayıtlı, izinli ve denetlenmiş yazarı, sırası ondayken başlar. Dosyaları yalnız projede değiştirebilir; commit almaz, KommunAI komutu çalıştıramaz. `codex` kendi korumalı alanında program da çalıştırabilir, diğerleri komut çalıştıramaz (`claude` yalnız okuyan komutları çalıştırabilir). Bitince değişen dosyalar döner ve kilit yazarda kalır; işi yürüten ajan bakar, sınar, commit alır ve yazar adına `submit_for_review` çağırır. Başarısızsa kilit bırakılır ve panel kullanıcıya bildirir. Kilidi başka bir oturum almışsa yazar başlamaz. `.git` içindeki ayar veya hook dosyaları değişirse eski hâline döner ve iş başarısız sayılır. En çok 30 dakika. Ayrıntı: `docs/abilities.md`.
- **Yazarı değiştirme (panel):** "İşi başka ajana ver" düğmesi `reassign` yapar ve Windows penceresinde "Evet" ister. Yeni yazar inceleyenlerden çıkar; başka zorunlu inceleyen kalmıyorsa seçilemez. Pencere, açık yazma kilidinin kaldırılacağını ayrıca yazar; kilit aynı işlemde kalkar. KommunAI'nin başlattığı yazar çalışırken yapılamaz. Komut satırındaki `reassign` kilit açıkken durmaya devam eder.
- **Kullanıcı onayı isteyen işler MCP'de yoktur:** `init`, `agents allow/configure/bind`, `close`, `reopen`, `reassign`, `unlock --force-by-user`. Gerekince araç, kullanıcının kendi terminalinde çalıştıracağı tam komutu döner.
- **Kurulum (bilgisayara bir kez):** `kommunai mcp-setup <claude|codex|agy>` ilgili programın kendi `mcp add` komutunu çalıştırır; önce komutu gösterir ve kullanıcı onayı ister. DeepSeek Harness'te böyle bir komut yoktur: `mcp-setup dsh` ortak ayar dosyasına (`~/.dsh/cordis.patch.yml` veya `$DSH_HOME`) tek kayıt ekler. Kayıt önce bir kopyada `dsh --dump-config` ile denetlenir, sonra kullanıcı onayı istenir, gerçek dosya en son tek adımda değişir. Diğer satırlar korunur.
- **Önceki bulgular:** 2. turdan itibaren inceleme isteği, inceleyenin bir önceki turdaki kendi raporunu içerir ("bunlar kapandı mı, yeni hata var mı"). Başkasının raporunu içermez.
- **Süreler ve sınırlar:** açık turda yalnız atama durumları döner. `NOT_RUNNING`, 15 saniye boyunca canlı yürütücü görülmezse verilir; başlatılan sürecin kimliği geçici klasörde tutulur, böylece yeni açılan sunucu da onu görür. İzin eksikse sonuç kullanıcı komutlarını da taşır. Rapor başına en çok 30.000, inceleme isteğindeki önceki rapor için 20.000 karakter taşınır.
- **Hatalar:** araç sonucu `ok`, `code` ve gerekirse `error`, `commands_for_user` taşır. MCP üzerinden kullanıcı onayı verilemez.

### 3.14 Panel düğmeleri (Kullanıcı Onayı, 28.12.2026)

- Panelde onay, terminal kodu yerine ayrı Windows penceresindeki **Evet** ile verilir. Yalnız paneldeki şu işlemler için geçerlidir: `close`, `reopen`, `agents configure`, `agents allow`, `check`, `setup`, duran incelemeyi sürdürme. Panel hiç kurulmamış bir projede açılırsa önce `setup` için bu pencereyi gösterir; Hayır denirse açılmaz ve projede hiçbir dosya oluşmaz. Komut satırında kod istenen işlemlerde kod kalır.
- Pencere işlemi ve kaydedilecek değerleri tam gösterir. Hayır, kapatma, hata ve 120 saniye sessizlik işlem yapmaz. Onaylanan durum değiştiyse hiçbir şey yazılmaz.
- HTTP isteği tek başına onay sayılmaz. `KOMMUNAI_SPAWNED=1` iken panel açılmaz.
- Panel, ajanların model listesini ve kalan kullanımını kendi programlarına sorarak gösterir (en çok beş dakikada bir). Bunun için model çalıştırmaz, giriş dosyası okumaz ve proje içeriği göndermez.
- Ayrıntı: `docs/panel-actions.md`.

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
-- Standart anahtarlar: 'schema_version' ('5'; `init` şema 4 veritabanına `spec_path` sütununu ekler), 'require_local' ('0'|'1'), 'created_at'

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
    config_generation INTEGER NOT NULL DEFAULT 1 CHECK (config_generation >= 1),
    write_block_status TEXT NOT NULL DEFAULT 'UNVERIFIED' CHECK (
        write_block_status IN ('UNVERIFIED', 'VERIFIED', 'BREACHED')
    ),
    write_block_override INTEGER NOT NULL DEFAULT 0 CHECK (write_block_override IN (0, 1)),
    last_check_status TEXT,
    last_check_at TEXT,
    CHECK (NOT (write_block_status = 'BREACHED' AND write_block_override = 1))
);

CREATE TABLE IF NOT EXISTS tasks (
    task_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    spec_path TEXT NOT NULL DEFAULT '', -- boş yalnız şema 4'te açılmış görevlerde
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
- `OPEN / AWAITING_USER -> CLOSED`: Yalnız kullanıcı `close` çalıştırdığında (`close` önce `reconcile` çalıştırır, ardından koşulları yeniden okur: `writer_lock` boşsa ve aktif çalışan `RUNNING` inceleme süreci yoksa çalışır — `CLOSED_LATE` engellemez; eğer mevcut tur `REVIEWING` olup `RUNNING` süreç yoksa tur aynı işlemde `INCOMPLETE` ve kalan `PENDING` atamalar `SKIPPED` yapılarak görev kapatılır; gerekçe `audit_log`'a yazılır).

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
1. **Alanların Kaynağı ve İnceleme İstem Biçimi (Kesin Eşleme):**
   - **İnceleme İstemi (Prompt) ve Ajan Beyanı:** İnceleyen ajana verilen standart inceleme isteminde, ajanın çalışma kopyasındaki Git `HEAD` commit'ini incelemesi, **çıktısının ilk satırında `REVIEWED_COMMIT: <40-hex-sha>` beyan etmesi**, ardından **`VERDICT: FINDINGS` veya `VERDICT: NO_FINDINGS` satırını** ve `## Summary` ile `## Findings` bölümlerini üretmesi, her bulguyu Bölüm 5.3'teki etiketli biçimde yazması istenir. Başlıktaki `commit` alanı bu `REVIEWED_COMMIT` satırından, `verdict` alanı ise `VERDICT:` satırından alınır (sürücü istekteki `req.commit_sha` değerini asla `commit` alanına kopyalamaz; ajan beyan etmediyse boş bırakır ve doğrulayıcı reddeder).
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

`validate_review_report(raw_markdown, expected)` fonksiyonu `expected: ExpectedReviewMeta` içindeki tüm beklenen kimlik ve süreç ölçüm alanlarını (`task_id`, `round_num`, `agent_id`, `commit_sha`, `tree_sha`, `expected_provider`, `expected_locality`, `expected_duration_ms`, `expected_exit_code`, `expected_termination_reason`) aynı alan adlarıyla doğrular. İlk eşleşen hata denemeyi `REJECTED` yapar:

| Sıra | Kontrol | Sorumlu Modül | Hata Kodu |
|---|---|---|---|
| 1 | `process_result.timed_out == True` | `core.py` (`I12`) | `TIMEOUT` |
| 2 | `process_result.termination_reason == "CANCELLED"` | `core.py` (`I12`) | `CANCELLED` |
| 3 | `process_result.exit_code != 0` | `core.py` (`I12`) | `NON_ZERO_EXIT` |
| 4 | `process_result.empty_output == True` (yalnız `stdout`, bkz. Bölüm 7.2) | `core.py` (`I12`) | `EMPTY_OUTPUT` |
| 5 | `head_before != expected.commit_sha` veya `head_after != expected.commit_sha` veya `tree_after != expected.tree_sha` veya `worktree_clean == False` | `drivers/` + `core.py` | `DIRTY_WORKTREE` |
| 6 | Başlık bloğu (`--- ... ---`) eksik veya anahtar:değer sözdizimi bozuk | `reports.py` (`I10`) | `MISSING_HEADER` |
| 7 | `header.task_id != expected.task_id` | `reports.py` (`I10`) | `WRONG_TASK` |
| 8 | `header.round` tamsayı değil veya `!= expected.round_num` | `reports.py` (`I10`) | `WRONG_ROUND` |
| 9 | `header.agent != expected.agent_id` | `reports.py` (`I10`) | `WRONG_AGENT` |
| 10 | `header.commit` 40-hex değil veya `!= expected.commit_sha` | `reports.py` (`I10`) | `WRONG_COMMIT` |
| 11 | `header.tree` 40-hex değil veya `!= expected.tree_sha` | `reports.py` (`I10`) | `WRONG_TREE` |
| 12 | `header.model` boş veya `header.model_source` `('reported', 'requested')` dışında | `reports.py` (`I10`) | `MISSING_MODEL` |
| 13 | `header.provider` boş/`!= expected.expected_provider` veya `header.locality` `('cloud', 'local')` dışında/`!= expected.expected_locality` | `reports.py` (`I10`) | `INVALID_PROVIDER_OR_LOCALITY` |
| 14 | `header.duration_ms` `< 0` tamsayı değil/`!= expected.expected_duration_ms` veya `header.exit_code != 0`/`!= expected.expected_exit_code` veya `header.termination_reason != 'COMPLETED'`/`!= expected.expected_termination_reason` | `reports.py` (`I10`) | `INVALID_PROCESS_METRICS` |
| 15 | `## Summary` / `## Findings` başlıkları eksik veya gövdede plan başlığı var (Bölüm 5.3) | `reports.py` (`I10`) | `PLAN_OUTPUT_REJECTED` |
| 16 | `header.verdict` `('FINDINGS', 'NO_FINDINGS')` dışında veya etiketli bulgu sayısı `verdict` ile çelişiyor (Bölüm 5.3) | `reports.py` (`I10`) | `INVALID_VERDICT` |

- **`I04` Ölçüm Eşleşme Test Örneği:** Örneğin `expected.expected_duration_ms = 1250`, `expected.expected_exit_code = 0`, `expected.expected_termination_reason = "COMPLETED"` verildiğinde; başlığında `duration_ms: 1250`, `exit_code: 0`, `termination_reason: COMPLETED` taşıyan rapor kabul edilir (`is_valid=True`), başlığında `duration_ms: 999` veya `exit_code: 1` taşıyan çelişkili rapor 14. satırda `INVALID_PROCESS_METRICS` ile reddedilir.

### 5.3 Sabit Bulgu Biçimi (Kullanıcı Onayı, 27.12.2026)

Doğrulayıcı cümlelerin anlamını tahmin etmez; "bulgu yok" veya "onay bekliyorum" gibi ifadeleri aramaz. Yalnız şu biçim kurallarına bakar. Kod çiti içindeki satırlar hiçbir kuralda sayılmaz.

- **Etiketli bulgu:** `## Findings` bölümünde `- [HIGH] `, `- [MEDIUM] ` veya `- [LOW] ` ile başlayan ve etiketten sonra metin içeren satır. Ajandan istenen tam biçim `- [HIGH] dosya:satır - açıklama` şeklindedir; `dosya:satır` kısmının eksikliği ret nedeni değildir.
- **`FINDINGS`:** En az bir etiketli bulgu olmalıdır; yoksa `INVALID_VERDICT`.
- **`NO_FINDINGS`:** Etiketli bulgu olmamalıdır; varsa `INVALID_VERDICT`. Bölümdeki düz metin serbesttir.
- **Plan başlığı:** Metni büyük/küçük harf ayrımı olmadan `Plan`, `Implementation Plan`, `Proposed Plan` veya `Uygulama Planı` olan, sonunda `:` ve ek metin bulunabilen Markdown başlığı (`#` - `######`). Varsa `PLAN_OUTPUT_REJECTED`.
- **Bilinen sınır:** Ajan `NO_FINDINGS` deyip düz metinde bir hatadan söz ederse program bunu yakalamaz; raporu okuyan görür.

---

## 6. Eşzamanlılık, Çökme Kurtarma ve Geç Teslim Kuralları

### 6.1 Deneme Eşleşmeli Atomik Teslim ve `CLOSE_ON_MANDATORY` Bariyer Kapanışı
Her rapor teslimi veya deneme başarısızlığı tek bir `BEGIN IMMEDIATE` işlemi içinde yürütülür:

1. `tasks(task_id)`, `rounds(task_id, round_num)` ve `review_assignments(task_id, round_num, agent_id)` satırları işlem kilidi altında okunur:
   - **Kapalı Görev veya Kapalı Tur Kontrolü (İlk Kontrol!):** Eğer `tasks.status == 'CLOSED'` **veya** `rounds.state != 'REVIEWING'` ise (örneğin zorunlular bittiği için tur kapanmış ve bu sırada çalışan isteğe bağlı ajan işini yeni bitirmişse):
     - Rapor `review_submissions` tablosuna `disposition = 'LATE_IGNORED'`, `rejection_reason = 'ROUND_ALREADY_CLOSED'` olarak kaydedilir (geç rapor da başlık ve temiz çalışma kopyası denetiminden geçirilir; `worktree_clean == False` veya biçim bozuksa `rejection_reason = 'ROUND_ALREADY_CLOSED:<hata_kodu>'` yazılır ve bozuk içerik `late/` görünümüne basılmaz).
     - Görev veya tur durumuna **dokunulmaz**. **`CLOSED_LATE` satırının sahiplik alanları (`runner_pid = NULL`, `runner_started_at = NULL`, `active_pid = NULL`, `active_pid_started_at = NULL`, `claim_token = NULL`) yalnız `review_assignments.attempt_count == claimed_attempt` ve `review_assignments.claim_token == claim_token` teslimle eşleşirse temizlenir**; eşleşmezse (ör. süresi dolmuş daha eski bir denemeden gelen gecikmeli çıktıysa) canlı 2. denemenin sahipliğine dokunulmaz, rapor yalnız `LATE_IGNORED` olarak arşivlenir.
     - `COMMIT` sonrası geçerli biçimli geç rapor `coordination/reviews/<TASK-ID>/late/<submission_id>-<agent_id>.md` olarak yazılır ve görev görünümü (`tasks/<TASK-ID>.md`) `late_optional` sayacıyla yenilenir.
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
1. **Tek Kurtarma Ölçütü Yürütücüdür (`runner_pid` + `runner_started_at` — `RUNNING` ve `CLOSED_LATE` Dahil):**
   - Çocuk süreç (`active_pid`) normal biçimde çıktıktan sonra yürütücü (`runner_pid`) Git denetimi ve doğrulama yaparken `active_pid` artık yaşamaz. Başka bir sürecin bu sırada sağlıklı yürütücünün işini "çöktü" sayıp bozmaması için **tek kurtarma ölçütü yürütücünün hayatta olup olmadığıdır**:
   - `reconcile` çalıştığında `review_assignments.state IN ('RUNNING', 'CLOSED_LATE')` ve `runner_pid IS NOT NULL` olan her satır için:
     - Eğer `runner_pid` Windows işletim sisteminde yaşıyorsa **ve** süreç başlangıç zamanı `runner_started_at` ile eşleşiyorsa: **Bu atamaya kesinlikle dokunulmaz** (`active_pid` boş veya çıkmış olsa bile yürütücü doğrulama/teslim aşamasındadır).
     - Eğer `runner_pid` ölmüşse (veya başlangıç zamanı değişmişse / Windows PID reuse olmuşsa):
       1. Önce varsa hala yaşayan çocuk süreç (`active_pid` + `active_pid_started_at` doğrulamasıyla `taskkill /F /T /PID <active_pid>`) zorla sonlandırılır, kapandığı doğrulanır ve sahipsiz kalan deneme worktree klasörü temizlenir.
       2. **Eğer satır `state == 'RUNNING'` ise:** Koşullu `UPDATE review_assignments ... WHERE task_id=? AND round_num=? AND agent_id=? AND state='RUNNING' AND claim_token=?` ile deneme `CRASHED` sayılır (`attempt_count < 2` ise `state = 'PENDING'`, `attempt_count == 2` ise `state = 'FAILED'`, süreç kimlikleri `NULL` yapılır) ve bariyer kapanış kontrolü çalıştırılır.
       3. **Eğer satır `state == 'CLOSED_LATE'` ise (tur zaten kapandıktan sonra isteğe bağlı ajanı bekleyen yürütücü öldüyse):** Tur veya görev durumu **hiç değiştirilmeden** yalnız `runner_pid = NULL`, `runner_started_at = NULL`, `active_pid = NULL`, `active_pid_started_at = NULL`, `claim_token = NULL`, `last_error = 'RUNNER_CRASHED_LATE'` olarak temizlenir.
2. **Windows Süreç Başlatma Sırası ve Ağaç Sonlandırma Garantisi (`I12` — Yalnız Windows):**
   - İlk sürüm yalnız Windows desteklediği için POSIX süreç grubu davranışı yoktur.
   - **Dış Job Object Koruması (Askıdaki Süreç Penceresini Kapatma — `review` ve `check` Dahil):** Hem `kommunai review` hem de `kommunai check` yürütücüsü, **ilk ajanı başlatmadan önce kendisini `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` bayraklı bir dış (outer) Windows Job Object içine alır** (Windows 8+ iç içe / nested Job Object desteğiyle, çocuk süreç kendi iç Job Object'ine bağlanmadan hemen önce yürütücü zorla kapatılsa dahi yeni oluşturulan askıdaki çocuk süreç dış Job Object'i miras aldığı için işletim sistemi tarafından anında sonlandırılır; sahipsiz askıda süreç kalmaz).
   - `I12` (`run_process`) her alt süreci **istisnasız şu 4 adımlı kesin sırayla** başlatır ("oluşturur oluşturmaz bağlama" seçeneği kaldırılmıştır):
     1. `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` bayraklı bir iç Windows Job Object oluşturur.
     2. Alt süreci **`CREATE_SUSPENDED`** (`0x00000004`) bayrağıyla askıda oluşturur (çocuk henüz tek bir komut çalıştırmamıştır ve alt çocuk doğuramaz) ve işletim sisteminden `(pid, started_at_iso)` bilgisini okur.
     3. Askıdaki süreci `AssignProcessToJobObject` ile iç Job Object'e bağlar:
        - **`check` Komutu (`spec.on_start is None`):** İnceleme atama satırı bulunmadığından veritabanına PID yazmaz; doğrudan 4. adıma geçer.
        - **`review` Komutu (`spec.on_start` Zorunlu):** `spec.on_start(ProcessStartInfo(pid, started_at_iso))` geri çağrısı `(active_pid, active_pid_started_at)` çiftini SQLite'a **yalnız `WHERE task_id=? AND round_num=? AND agent_id=? AND attempt_count=? AND claim_token=? AND state='RUNNING'` koşuluyla** kaydeder (`CLOSED_LATE` bu koşulda yer almaz!). **Bu kaydın `COMMIT` edilmesi ajanın resmi başlama anı sayılır.** Eğer tur bu kayıttan önce kapandıysa (satır `CLOSED_LATE` olduysa veya görev kapandıysa) güncelleme eşleşmez (`rowcount == 0`): aynı `on_start` işlemi içinde atama **`WHERE task_id=? AND round_num=? AND agent_id=? AND attempt_count=? AND claim_token=?` eşleşmesiyle `state = 'SKIPPED'`, `finished_at = now` yapılır, sahiplik alanları (`runner_pid`, `runner_started_at`, `active_pid`, `active_pid_started_at`, `claim_token`) `NULL` olarak temizlenir, ikinci deneme yapılmaz** ve `on_start` hata fırlatarak 4. adımda askıdaki sürecin hiç çalıştırılmadan kapatılmasını sağlar. *(Daha önce PID kaydını `COMMIT` ederek gerçekten başlamış olan isteğe bağlı ajanlar ise `CLOSED_LATE` olarak çalışmaya ve geç rapor teslim etmeye devam eder.)*
     4. Yalnız 1–3. adımların tamamı başarılı olduktan sonra `ResumeThread` ile ana iş parçacığını serbest bırakır. **1, 2 veya 3. adımlardan herhangi biri hata verirse (ör. Job Object ataması veya `claim_token` eşleşmeli `state='RUNNING'` SQLite PID kaydı başarısız olursa) `ResumeThread` çağrılmaz; askıdaki süreç derhal `TerminateProcess` ile kapatılır, tutamaçlar serbest bırakılır ve hata döndürülür.**
   - Böylece ana süreç hangi anda çökerse çöksün Windows çekirdeği alt ağaçtaki tüm süreçleri otomatik kapatır, kapanmış tur/görevde yeni ajan kodu başlatılamaz ve veritabanında PID'si kaydedilmemiş çalışan çocuk süreç oluşamaz.
   - **`I04` Zorunlu Çökme Testleri:** `I04` test takımı şu beş senaryoyu otomatik sınar: (a) çocuk çıktıktan sonra canlı yürütücü doğrulamada iken eşzamanlı `reconcile` çağrılması, (b) `AssignProcessToJobObject` veya `claim_token` eşleşmeli `on_start` DB kaydı hata verdiğinde askıdaki sürecin hiç çalışmadan kapatılması, (c) `RUNNING` ve `CLOSED_LATE` durumunda ölmüş yürütücü kayıtlarının ve eksik Markdown görünümlerinin `reconcile` ile kurtarılması, (d) süreç `CREATE_SUSPENDED` ile oluşturulduktan sonra iç Job Object'e bağlanmadan hemen önce yürütücünün zorla kapatılması (`TerminateProcess`) halinde dış Job Object sayesinde askıdaki çocuğun da işletim sistemi tarafından kapatıldığının doğrulanması, (e) **isteğe bağlı çocuk `CREATE_SUSPENDED` ile askıdayken son zorunlu teslimin turu kapatması (`RUNNING -> CLOSED_LATE`) halinde `on_start` PID kaydının eşleşmeyip askıdaki çocuğun hiç çalıştırılmadan kapatılması, atamanın `attempt_count` + `claim_token` eşleşmesiyle `SKIPPED` yapılıp sahipliğinin temizlenmesi ve ikinci deneme başlatılmaması**.
3. **Bildirim Teslim Garantisi (At-Least-Once with Idempotency ID & `UNCERTAIN`):**
   - Harici bir CLI kuyruğuna (ör. Codex `queue`) mesaj gönderildikten hemen sonra `SENT` yazılmadan süreç çökerse dış sistem için "tam bir kez (exactly-once)" garantisi verilemez. Sözleşme garantisi **"benzersiz `notification_id` ile atomik sahiplenmeli gönderim"**dir:
   - **Göndermeden Önce Denetim (Kullanıcı Onayı, 28.12.2026):** Dış kuyruğa göndermeden hemen önce izin, `require_local` ve `session_id` tek sorguyla yeniden okunur. Yeni durum hedefi engelliyorsa veya oturum değiştiyse bildirim `SKIPPED` olur. `PAIR_CODEX` yalnız var olan bir dosyanın tam yoluysa kullanılır; geçersizse `PATH` aranmaz ve bildirim `SKIPPED` olur.
   - Gönderici önce `BEGIN IMMEDIATE` ile `UPDATE notifications SET state='SENDING', claim_token=?, claiming_pid=?, claimed_at=?, attempt_count=attempt_count+1 WHERE notification_id=? AND state='PENDING'` çalıştırır (`rowcount == 0` ise başka süreç almıştır, göndermez).
   - Gönderilen her mesaj metninin başında `[KOMMUNAI_NOTIFICATION_ID=<notification_id>]` etiketi bulunur; alıcı veya kullanıcı aynı kimlikli ikinci mesajı görürse yoksayar.
   - **Bildirim İçeriği ve Kanal Yokluğu (Kullanıcı Onayı, 28.12.2026):** Her bildirimin `payload_json` alanı en az `task_id`, `round_num` ve `commit_sha` anahtarlarını taşır. Teslim kanalı yoksa bildirim sahiplenildikten sonra `SKIPPED` olarak kapanır, `SENT` yazılmaz. `notifications_dispatched`, o komutta `SENT` veya `SKIPPED` ile sonuçlanan bildirimlerin sayısıdır.
   - Gönderici `SENDING` durumunda çökerse (`claiming_pid` artık yaşamıyorsa), `reconcile` bu bildirimi otomatik olarak tekrar dış kuyruğa basmaz; `state = 'UNCERTAIN'` olarak işaretler (`status` çıktısında gösterir) ve yerel Markdown görünümlerini güvenli şekilde yeniler.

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
    expected_termination_reason: str = "COMPLETED"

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
    expected_locality: str       # "cloud" | "local", from the claimed agent settings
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
class RoundReportBadge:
    agent_id: str
    real_model: str
    model_source: str            # "reported" | "requested"
    disposition: str             # "ACCEPTED" | "LATE_IGNORED"
    verdict: str | None          # "FINDINGS" | "NO_FINDINGS" | None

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
    reports: tuple[RoundReportBadge, ...] = ()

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

1. **`src/kommunai/process.py` (`I12` — Yalnız Windows):**
   - `def run_process(spec: ProcessSpec) -> ProcessResult:`
   - Bölüm 6.2.2'deki 4 adımlı sırayı uygular: Windows Job Object (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`) -> `CREATE_SUSPENDED` -> `AssignProcessToJobObject` + `spec.on_start(ProcessStartInfo(pid, started_at_iso))` -> `ResumeThread` (herhangi bir ön adım başarısız olursa `ResumeThread` çağrılmaz ve süreç kapatılır).
   - `spec.cancel_event` set edilirse süreci ağaç olarak (`taskkill /F /T /PID` + Job Object) sonlandırır ve `termination_reason = "CANCELLED"` döndürür.
   - **Başlatma hatası (kullanıcı onayı, 27.12.2026):** Süreç oluşturma, iç Job Object'e atama veya `spec.on_start` başarısız olursa `run_process` istisna fırlatmaz; `termination_reason = "CRASHED"`, `exit_code = -1` ve hata metni `stderr` içinde olan bir `ProcessResult` döndürür.
   - **Boş çıktı (kullanıcı onayı, 27.12.2026):** `empty_output` yalnız `stdout` değerine göre belirlenir: `stdout` boşsa veya yalnız boşluk karakteri içeriyorsa `True` olur. `stderr` bunu etkilemez, ayrıca saklanır.
   - `def enter_outer_job() -> JobHandle:` (kullanıcı onayı, 27.12.2026) Çağıran yürütücüyü `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` bayraklı dış Job Object'e alır. `review` ve `check`, ilk ajanı başlatmadan önce bunu bir kez çağırır ve dönen `JobHandle` değerini yürütücü süreci bitene kadar tutar; `close()` çağırmaz (yürütücünün kendisi de kapanır).
   - **`AgentDriver.run_check` dönüşü (kullanıcı onayı, 27.12.2026):** Sözlük tam olarak şu dört anahtarı içerir: `connectivity` (`"OK"` | `"FAIL"`), `report_format` (`"OK"` | `"FAIL"`), `write_block` (`"VERIFIED"` | `"UNVERIFIED"` | `"BREACHED"`), `duration_ms` (`int`).
   - **`AgentDriver.run_check` süre aşımı (kullanıcı onayı, 27.12.2026):** `timeout_sec` aşılırsa `run_check` sözlük döndürmez, Python'un yerleşik `TimeoutError` istisnasını fırlatır; `check` bunu yakalar ve süre aşımı çıkış kodunu (`9`) uygular (Bölüm 3.3).
2. **`src/kommunai/reports.py` (`I10`):**
   - `def validate_review_report(raw_markdown: str, expected: ExpectedReviewMeta) -> ValidationResult:`
   - `def render_task_markdown(snapshot: TaskViewSnapshot) -> str:`
   - `def render_review_markdown(snapshot: ReviewViewSnapshot) -> str:`
   - **Deterministik Görev Görünümü (`render_task_markdown` — Tur Başına Ajan, Model ve `model_source` Gösterimi):**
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
       - Review <agent_id> | model=<real_model> (<unverified / dogrulanmadi if model_source=='requested' else verified>) | model_source=<model_source> | disposition=<disposition> | verdict=<verdict or ->
     ```
     *(Not: Tur içindeki `- Review ...` alt satırları `agent_id` alfabetik sırasıyla ve yalnız kapanmış turların `ACCEPTED` / geçerli `LATE_IGNORED` raporları için basılır; `REVIEWING` sürerken kör inceleme gereği basılmaz.)*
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
        release_own_lock: bool = False,  # yalnız MCP (3.13)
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
