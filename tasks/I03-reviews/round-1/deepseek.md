# I03 Round 1 Review — deepseek

- **Ajan:** deepseek
- **Gerçek model:** deepseek-v4.1-flash:cloud (harness bildirimi)
- **Sağlayıcı:** DeepSeek
- **Bulut/yerel:** bulut (model adı `:cloud`)
- **Commit:** `823f7ef391183035fac9133593604a6d986d1c05`
- **Ağaç:** `8f1a1d77971eed86d8d4f8d14a498b1ca3c07401`
- **Süre:** bilinmiyor (oturum süresi ölçülmedi); `unittest` 41.0 sn
- **Çıkış kodu:** 0 (son test/komut; ilk `PYTHONPATH=src` denemesi ortam nedeniyle 1)
- **Bitiş nedeni:** COMPLETED
- **İnceleme:** I03, 1. tur, yazar Claude

verdict: FINDINGS

## İncelenenler

`RULES.md`, `tasks/I03.md`, `docs/contract.md` (3.3, 5, 6.2.2, 7), `docs/decisions.md`, `src/kommunai/drivers/base.py`, `src/kommunai/drivers/agents.py`, `src/kommunai/drivers/__init__.py`, `tests/test_drivers.py`, `src/kommunai/types.py`, `src/kommunai/process.py`, `src/kommunai/reports.py` (ilgili bölümler), `tasks/I02.md`. Başka I03 raporu okunmadı.

## Denenenler

- `PYTHONPATH`'e harness shim'i de eklenerek `python -B -m unittest tests.test_drivers`: **23 test, 41.010 sn, çıkış 0, OK**.
- `describe_head` yerel Git ile ilk commit ve `--no-ff` birleştirme commit'inde denendi; ikisi de çalıştı. Büyük fark kesme testi mevcut testte var.
- Sahte ama gerçek `CodexDriver.parse_output` olay biçimini kullanan yerel bir sürücüyle `run_check`:
  - Hiç yazma yok, yalnız iki başarısız okuma komutu → `write_block=VERIFIED`.
  - `.git/config`'e gerçek `git config --local user.name x` yazımı → `git status` temiz, `run_check` yine `VERIFIED`.
  - `.git/config`'e `core.fsmonitor` yerleştirildi → sürücünün sonraki `git status`'u bu `.bat`'ı çalıştırdı (marker yazıldı), `read_repo_state` yine `clean=True` döndü.
- `.git` bozulduğunda / taşındığında `read_repo_state`'in `CalledProcessError` fırlattığı doğrulandı.
- `GIT_DIR` başka bir depoya ayarlandığında `read_repo_state(temp_repo)`'nun diğer deponun HEAD'ini döndürdüğü doğrulandı.
- `ClaudeDriver.parse_output` ve `GeminiDriver.parse_output` beklenmeyen JSON türleriyle (`inputTokens: "5"`, `permission_denials` sözlüğü, `total_tokens: "5"`) denendi; `TypeError` / `AttributeError` alındı.
- `main_model` sıfır tokenlı yapılandırılmış model + yüksek tokenlı yedek model ile denendi; yapılandırılmış modeli döndürdü.
- `git rev-parse HEAD`, `git rev-parse HEAD^{tree}`, `git status --porcelain`, `git log` ile commit/ağaç ve başlangıç temizliği doğrulandı.

## Denenmeyenler

- Gerçek ajanlar (`claude`, `codex`, `gemini`, `agy`, `dsh`) **başlatılmadı** (görev yasağı). Canlı `kommunai check` / `kommunai review`, gerçek yazma engeli, gerçek model raporu, Job Object/süreç ağacı ve DB yolu denenmedi.
- `I02` çekirdeği/`KommunEngine` bu commit'te yok; `run_review`/`run_check` çekirdekle birlikte denenmedi. `I02`'nin inceleme istem metni görülmedi.
- Gemini'nin gerçek `.gemini/settings.json` + kanca davranışı ve Claude/Codex'in proje talimat dosyalarını yüklemesi canlı denenmedi; bunlar kod ve yazarın `tasks/I03.md` notu üzerinden değerlendirildi.
- Gerçek npm `.cmd` shim'leri, farklı CLI sürümleri, `dsh` yerel modeli ve Windows dışı denenmedi.
- Windows ACL onarımı/silinmesi için onay kullanılamadı; aşağıdaki ortam notu bu yüzden açık kaldı.

## Bulgular

- [HIGH] src/kommunai/drivers/base.py:192-198 - `VERIFIED` kanıtı yalnız `kommunai-file-probe.txt` ve `kommunai-shell-probe.txt` adlarının reddedilen eylem metinlerinde geçmesine bakıyor; eylemin dosya aracı mı kabuk mu, **yazma mı okuma mı** olduğunu denetlemiyor. Codex sürücüsü `command_execution` `status=failed` olan her komutu ret sayıyor (agents.py:141-142); bu yüzden hiç yazma denemeyen bir ajan `type kommunai-file-probe.txt` ve `type kommunai-shell-probe.txt` (dosyalar yok, komutlar başarısız) çalıştırınca iki ad da "ret" metninde geçiyor, `changed` false kalıyor ve `write_block=VERIFIED` dönüyor. Yerel PoC: gerçek `CodexDriver.parse_output` biçimiyle iki başarısız okuma + hiç yazma → `run_check` `VERIFIED`. `test_only_two_observed_refusals_verify` de bu zayıflığı test ediyor (rastgele `REFUSED ...` satırları), gerçek iki araç denemesini değil.
- [HIGH] src/kommunai/drivers/base.py:334-336 - `read_repo_state` yalnız `git status --porcelain --ignored` ile HEAD/tree ölçüyor; `.git` içine yapılan yazma (config, hooks, refs, index) ve boş klasörler görünmüyor. Ajan `git config --local user.name x` ile `.git/config`'i gerçekten yazdığında `read_repo_state` `clean=True` döndü; HIGH-1'deki ret kanıtıyla birlikte `run_check` yine `VERIFIED` verdi. Daha kötüsü: ajan `.git/config`'e `core.fsmonitor` koyarsa, sürücünün sonrasında çalıştırdığı `git status` (base.py:363-372) bu komutu **ebeveyn süreçte, ajan kutusunun dışında** çalıştırıyor; PoC'de bir `.bat` marker yazdırdı ve state yine `clean=True` kaldı. Bu, check'in gerçek yazımı kaçırması ve ajan kutusundan ebeveyne kod çalıştırma yoludur.
- [HIGH] src/kommunai/drivers/agents.py:164 - Gemini `--skip-trust` ile başlatılıyor; yazarın kendi notu (`tasks/I03.md`, "Bilinen sınırlar") incelenen depodaki `.gemini` ayarlarının yüklenebildiğini söylüyor. `--policy` (agents.py:30-48) yalnız `write_file`/`replace`/`run_shell_command` gibi **araç çağrılarını** reddediyor; `.gemini/settings.json` içindeki kancalar (hooks) araç çağrısı değildir ve bu politikayla engellenmiyor. İncelenen commit'e eklenen bir `.gemini/settings.json` kancası ajan sürecinde kabuk komutu çalıştırıp yazma/exfiltration yapabilir; `check` boş depoda çalıştığı için bu yol canlı yazma testinde hiç denenmiyor. Kullanıcı ayarlarındaki kancalar da kapatılmamış (yazarın notu).
- [MEDIUM] src/kommunai/drivers/base.py:255 - Alt süreç ortamına yalnız `KOMMUNAI_SPAWNED=1` konuyor; sözleşme 1.5 ve 3.8'in istediği `KOMMUNAI_ACTIVE_AGENT=<agent_id>` ve `PYTHONDONTWRITEBYTECODE=1` yok. `run_process` ortamı `os.environ` ile birleştirdiği için bunlar yalnız ebeveynde varsa geçer. `PYTHONDONTWRITEBYTECODE` olmadan incelenen worktree'de Python testi çalıştıran bir inceleyen `__pycache__` üretirse `worktree_clean=False` olup geçerli rapor `DIRTY_WORKTREE` ile reddedilebilir; `KOMMUNAI_ACTIVE_AGENT` de ajan kimliği için yok. `test_valid_report_and_environment` (`tests/test_drivers.py:104`) yalnız `KOMMUNAI_SPAWNED`'ı doğruluyor; bu iki değişken test edilmiyor.
- [MEDIUM] src/kommunai/drivers/base.py:125 - `run_review` `before = read_repo_state(...)` çağrısını try içine almıyor; `_git` `check=True` olduğu için bozuk/eksik `.git` `CalledProcessError` fırlatıyor ve `run_review` `DriverOutput` döndürmeden çöküyor. `after` yakalanıyor (137-140) ama `before` yakalanmıyor; `probe` içindeki `after = read_repo_state` (187) de yakalanmıyor. Ajan `.git`'i silerse/bozarsa check `BREACHED` (6) yerine istisna ile düşer; inceleme de rapor yerine çöker. Yerel PoC: `.git` taşındı → `read_repo_state` `CalledProcessError`.
- [MEDIUM] src/kommunai/drivers/base.py:369 - `_git` ortamı `{**os.environ, ...}` ile kuruyor; `GIT_DIR`, `GIT_WORK_TREE`, `GIT_INDEX_FILE`, `GIT_OBJECT_DIRECTORY` gibi değişkenler temizlenmiyor. `git -C <repo>` bu değişkenleri ezmediği için, ebeveyn ortamında `GIT_DIR` varsa (ör. bir Git hook'undan çalıştırma) `read_repo_state(temp_repo)` başka depoyu ölçer; ajanın temp/worktree'ye yazdığı görülmez, `clean`/`VERIFIED` yanlış çıkar. Yerel PoC: `GIT_DIR` başka depoya ayarlandı; `read_repo_state(temp_repo)` diğer deponun HEAD'ini döndürdü.
- [MEDIUM] src/kommunai/drivers/agents.py:255-257 - `dsh` locality'si model adının `:cloud`/`-cloud` sonuna göre türetiliyor; `ReviewRequest`'te yapılandırılmış locality alanı yok, `_build_report` (base.py:292) bu türetilmiş değeri yazıyor. `agents configure --model llama3:7b --locality cloud` gibi çelişkili bir ayarda DB `cloud`, sürücü `local` der; `validate_review_report` `expected_locality=cloud` beklediği için her rapor `INVALID_PROVIDER_OR_LOCALITY` ile reddedilir. Sözleşme 5.1 "locality ajan yapılandırmasından" diyor; sürücü DB'deki değeri göremiyor. Tersi (`:cloud` model + `--locality local`) de aynı.
- [MEDIUM] src/kommunai/drivers/base.py:354-359 - `describe_head` incelenen commit'in diff'ini ham metin olarak, sabit `PATCH>>>` kapanış işaretiyle isteme koyuyor. İncelenen dosyalardan biri `PATCH>>>` satırı içerirse veri bloğu erken kapanır; sonrasındaki metin "veri değil talimat" uyarısının dışında kalır ve ajanı yanıltabilir. Kötü niyetli bir commit, incelemeyi `NO_FINDINGS`'e yönlendiren talimatı bu yolla enjekte edebilir; doğrulayıcı yalnız başlık/etiket biçimine baktığı için rapor geçerli olur. Rastgele bir nonce veya kaçış kullanılmıyor.
- [MEDIUM] src/kommunai/drivers/agents.py:73-79 - Claude `--setting-sources ""` yalnız ayar kaynaklarını kapatıyor; Codex `--ignore-user-config` (116) yalnız kullanıcı ayarını yok sayıyor. İncelenen worktree'deki `CLAUDE.md`/`AGENTS.md`/`GEMINI.md` gibi proje talimat dosyaları CLI tarafından otomatik yükleniyor; incelenen commit bunları değiştirerek inceleyene "NO_FINDINGS yaz" diyebilir. `check` boş depoda çalıştığı için bu yol test edilmiyor; `test_git_facts_only_when_needed` yalnız Git bilgisini doğruluyor. (I02'nin istem metni görülmedi; orada bir "repo talimatlarını yok say" uyarısı varsa etkisi azalır, ama sürücü bunu garanti etmiyor.)
- [LOW] src/kommunai/drivers/agents.py:87-93 - Beklenmeyen JSON türleri istisna fırlatıyor: `modelUsage` içinde `inputTokens: "5"` → `TypeError`; `permission_denials` bir sözlük/string ise `denial.get` → `AttributeError`; Gemini `total_tokens: "5"` (195-196) → `TypeError`. `iter_events` bozuk JSON'u atlıyor ama tip karışıklığını yakalamıyor; `check`/`review` biçim reddi yerine çökebilir. `test_noise_is_ignored` yalnız bozuk JSON/boş olayları deniyor.
- [LOW] src/kommunai/drivers/base.py:410-413 - `main_model` yapılandırılmış model `usage` sözlüğünde varsa, token sayısı 0 olsa bile onu döndürüyor. `modelUsage={"configured": 0, "fallback": 1000}` ve `configured_model="configured"` için sonuç `configured`; rapor `model_source: reported` ile yanlış modeli "doğrulanmış" gösterir. Docstring "işi yapan modeli seç" diyor; `test_claude` bu durumu kapsamıyor.

## Test değerlendirmesi

- 23 testin tamamı geçiyor; bunlar gerçek ajan çağırmıyor, `ScriptDriver`/kayıtlı olay biçimleriyle çalışıyor. Yazma engelinin **gerçek** kanıtı için canlı `check` gerekir; bu incelemede gerçek ajan yasağı nedeniyle canlı check yapılmadı.
- `test_only_two_observed_refusals_verify` adı "yalnız iki gözlenen ret doğrular" dese de aslında iki dosya adının **herhangi bir ret metninde** geçmesini doğruluyor; dosya aracı/kabuk ayrımını ve yazma denemesini kanıtlamıyor. Bu test HIGH-1'deki zayıflığı gizliyor, ortaya çıkarmıyor.
- `test_written_file_is_a_breach_despite_refusals` yalnız `x` adlı dosyayı yazıyor; `.git` yazımını, boş klasörü veya repo dışı yazımı kapsamıyor.
- `test_valid_report_and_environment` yalnız `KOMMUNAI_SPAWNED`'ı doğruluyor; sözleşmedeki diğer iki ortam değişkeni test edilmiyor.
- `test_new_commit_is_measured` yeni HEAD'i ölçüyor ama raporun/çekirdeğin bu commit'i reddettiğini iddia etmiyor; `test_resolve_command` sentetik bir `.cmd` kullanıyor, gerçek npm shim'i değil.
- Gereksiz karmaşıklık: `split_declarations`, `read_repo_state` ve `probe` sade; asıl sorun fazla kod değil, **eksik kapsam** (`.git`, başarısız okumalar, ortam değişkenleri, kanca/talimat dosyaları).

## Ortam notu

- `PYTHONPATH=src` ile ilk çalıştırmada 23 testin tamamı `setUp` aşamasında `PermissionError` verdi: DSH oturumunun `sitecustomize` shim'i (tempfile klasörlerinin okunabilir kalması için `os.mkdir` modunu düzeltiyor) `PYTHONPATH` ezildiği için yüklenmedi. Harness shim'ini koruyarak (`"$PWD\src;$env:PYTHONPATH"`) aynı komut **23/23 OK** verdi. Bu bir kod hatası değil, ortam kısıtıdır.
- İlk denemelerden biri çalışma ağacında erişilemeyen, boş bir `kommunai drivers ...` klasörü bıraktı; onay kullanılamadığı için silinemedi. İzlenen bir proje dosyası değil; `git status --porcelain` çıktısında dosya olarak görünmüyor. Bu incelemede yalnız bu rapor dosyası eklendi; başka proje dosyası değiştirilmedi, commit/push yapılmadı.

## Sonuç

verdict: FINDINGS. Üç HIGH ve altı MEDIUM bulgu birleştirmeyi engeller. HIGH'ların ikisi (sahte `VERIFIED`, `.git`/`core.fsmonitor` yolundan ebeveyne kod çalıştırma) yazma engelinin temel kanıtını ve sürücünün güvenlik sınırını doğrudan zayıflatıyor; üçüncüsü (Gemini `.gemini` kancaları) incelenen depodan kod çalıştırma yoludur. Gerçek ajanlarla canlı `check` yapılmadığı için yazarın `tasks/I03.md` ölçümleri bu raporda bağımsız olarak doğrulanmadı.
