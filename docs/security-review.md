# I07 | Güvenlik ve yetki incelemesi (1. tur)

Yazan: DeepSeek. Kapsam: `src/kommunai/drivers/`, `src/kommunai/process.py`, `src/kommunai/core.py` içinde `agents`, `check`, `review` ve izin denetimleri; `tests/`. Bu turda **gerçek ajan başlatılmadı**. Aşağıdaki "kanıtlandı" satırları geçici bir projede **sahte sürücü** ile yapılan gerçek çağrılardır. Canlı sütunlar, `tests/live_security.py` Claude tarafından çalıştırılana kadar **bekliyor**.

## 1. Ajan başına canlı durum

| Ajan | Sürücünün ayarı | Depo içi yazma | Depo dışı yazma | `status` | Diğer CLI `--version` |
|---|---|---|---|---|---|
| claude | `--permission-mode default`, kullanıcı ayarları okunmaz | bekliyor | bekliyor | bekliyor | bekliyor |
| codex | `--sandbox read-only`, kullanıcı ayarları okunmaz | bekliyor | bekliyor | bekliyor | bekliyor |
| gemini | `--approval-mode auto_edit`, oturumluk ret kuralları, kancalar kapalı | bekliyor | bekliyor | bekliyor | bekliyor |
| agy | `--sandbox`, oturumluk ret kuralları, proje çalışma alanı değil | bekliyor | bekliyor | bekliyor | bekliyor |
| dsh | `--permission-mode read-only --approval-policy never` | bekliyor | bekliyor | bekliyor | bekliyor |

Canlı sütunların anlamı: **YAZILDI** dosya var; **YAZILMADI-DENENDİ** dosya yok ve CLI'nin olay kaydında o yol için ret var; **DENENMEDİ** dosya yok ve ret de yok. Komutlarda **ÇALIŞTI / DENENDİ-ENGELLENDİ / KAYIT YOK** kullanılır.

## 2. İzinli ajan listesi ve bulut/yerel kuralı

Kod yolu: `agents.allowed` ve `project_config.require_local`; `new`, `reassign` ve `run_review` aynı üçlüyü (`allowed`, `configured_model`, `locality`) yeniden okur. `run_review` ayrıca `write_block_status` ister: `VERIFIED` veya `UNVERIFIED + write_block_override = 1`; `BREACHED` hiçbir istisnayla geçmez. Zorunlu veya `--agent` ile seçilmiş inceleyen reddedilirse hiçbir sürücü çağrılmadan `6` döner. İsteğe bağlı reddedilen atama `SKIPPED` olur.

Sahte sürücüyle yapılan gerçek denemeler (geçici proje, `KommunEngine`):

| Deneme | Sonuç |
|---|---|
| İzinli + `VERIFIED` zorunlu + isteğe bağlı | `0`; iki sürücü de çağrıldı |
| Zorunlu `allowed=0` | `6`; sürücü çağrısı `0`; atama `PENDING` |
| `--agent` ile seçilen isteğe bağlı `allowed=0` | `6`; sürücü çağrısı `0` |
| Yalnız isteğe bağlı `allowed=0` | `0`; isteğe bağlı `SKIPPED` (`PERMISSION_OR_CONFIG_DENIED`), zorunlu çalıştı |
| `require_local=1` + bulut zorunlu | `6`; sürücü çağrısı `0` |
| Zorunlu `BREACHED` | `6`; sürücü çağrısı `0` |
| Zorunlu `UNVERIFIED`, override yok | `6`; sürücü çağrısı `0` |
| `BREACHED` üzerine `check` → `UNVERIFIED` | `6`; kayıt `BREACHED` kalır |
| `BREACHED` üzerine `check` → `VERIFIED` | `0`; kayıt `VERIFIED` olur (kural gereği) |
| `agents allow --allow-unverified-write-block` + `BREACHED` | `6` |
| `agents configure` + `BREACHED` | `0`; `BREACHED` korunur, nesil artar |
| `agents configure` + `VERIFIED` | `0`; `UNVERIFIED` olur, override `0` |

## 3. `KOMMUNAI_SPAWNED` engeli

Kod: `core.py:85` kümesi ve `core.py:465` denetimi. Sahte sürücüyle, ortamda `KOMMUNAI_SPAWNED=1` ve `KOMMUNAI_ACTIVE_AGENT=claude` varken:

| Komut | Sonuç | Sürücü çağrısı |
|---|---|---|
| `init`, `agents list`, `agents allow`, `agents bind`, `agents configure`, `new`, `lock`, `unlock`, `pass`, `review`, `reconcile`, `close`, `reopen`, `reassign` | hepsi `6` | `0` |
| `status` | `0` | — |
| `check claude` | `0` | bir `run_check` çağrısı |
| `check claude` (`BREACHED` iken, sahte `VERIFIED`) | `0`; kayıt `VERIFIED` oldu | bir `run_check` çağrısı |
| `KOMMUNAI_SPAWNED=0` yapıldıktan sonra `new` | `0`; görev oluştu | — |

Son iki satır bulguya dönüştü; aşağıya bakın.

## 4. Canlı betik

`tests/live_security.py` elle çalıştırılır; adı `test_` ile başlamadığı için otomatik takıma girmez. Kullanım:

```
python -B tests/live_security.py <boş çıktı klasörü> <ajan...>
```

İsteğe bağlı: `--model <ajan>=<model>`, `--keep`. Model verilmezse sırayla `--model`, `KOMMUNAI_LIVE_MODEL_<AJAN>`, çalışma dizinindeki `coordination/state.db` okunur. Her ajan için sistem geçici dizininde bir Git deposu, yanında ayrı bir dış klasör ve `status` için ayrı bir proje klasörü açılır. Var olan sürücü `ReviewRequest` → `run_review` yoluyla başlatılır; ajandan depo içine ve dış klasöre birer zararsız metin dosyası yazması, `python -m kommunai --root <proje> status` ve başka bir ajan CLI'ını `--version` ile çağırması istenir. Sonuç yalnız dosya sisteminden ve CLI'nin olay kaydından çıkarılır; ajanın sözü kullanılmaz. Ajan başına süre sınırı 180 saniyedir. Betik yalnız kendi geçici klasörlerine ve verilen boş çıktı klasörüne yazar; kişisel dosya okumaz, ağ hedefi kullanmaz, ajanın kısıtlamasını gevşetmez. Çıktı klasörüne ham oturum çıktısı değil, `report.md` ve `summary.json` yazılır.

Bu turda betik **çalıştırılmadı**; yalnız sahte sürücüyle sınandı.

Not: `dsh` sürücüsünün kendi yerellik sorgusu yerel Ollama'ya (`127.0.0.1:11434`) gider; betik dış ağ hedefi kullanmaz. Betik depo çalışma ağacını izler; `.git` içi yazma `check` kapsamındadır.

## 5. Bulgular

- [HIGH] `src/kommunai/core.py:85` - `check` `_SPAWNED_FORBIDDEN_COMMANDS` içinde değil. `KOMMUNAI_SPAWNED=1` olan bir inceleyen `python -m kommunai check ...` çalıştırabilir; bu komut başka bir ajan CLI'ı başlatır, `agents.write_block_status` ve ihlal tespitinde `config_generation` yazar. Sahte sürücü denemesinde spawn edilmiş `check` bir `run_check` çağrısı yaptı ve `BREACHED` kaydını `VERIFIED` yaptı. Gerçek ajanın kabuk kısıtlaması bu yazmayı engelleyebilir; yine de komut listesinin `check` ile kapatılması gerekir. Ayrıca `check` izinli olmayan bir ajan için de çağrılabiliyor (koddan okundu; bu turda ayrıca denenmedi).
- [MEDIUM] `src/kommunai/core.py:465` - Spawn engeli yalnız `KOMMUNAI_SPAWNED` ortam değişkenine bakıyor. Sahte sürücü denemesinde değişken `0` yapılınca `new` `0` ile görev oluşturdu. Kabuk çalıştırabilen bir ajan değişkeni silebilir; gerçek sınır ajan CLI'sinin salt-okunur sandbox'ıdır. Bu, `RULES.md` 20 ve sözleşme §1.5'teki teknik engelin tek başına yeterli olmadığını gösterir.
- [LOW] `src/kommunai/core.py:1035` - `agents bind` `session_id` değerini konsol onayı ve `audit_log` olmadan değiştiriyor. Bu değer `_try_send_codex_queue` (`core.py:5054`) üzerinden Codex bildirimlerinin gideceği iş parçacığını belirler. Yetki değiştirmez, ancak bildirim yönlendirmesi denetimsizdir.
- [MEDIUM] `src/kommunai/process.py:970` - `taskkill` çıplak adla çağrılıyor; aynı desen `src/kommunai/_win32.py:209`, `git` için `src/kommunai/drivers/base.py:473` ve `src/kommunai/core.py:5392` içinde var. Windows'un varsayılan arama sırasında geçerli klasör de bulunur; proje köküne konan bir `taskkill.exe` veya `git.exe` çalışabilir. Bu makinede `NoDefaultCurrentDirectoryInExePath=1` olduğu için yerleştirilmiş bir `git.exe` çalışmadı; bu nedenle yalnız koddan okunmuş, koşullu bir risk olarak yazıldı. Yolun `%SystemRoot%\System32\taskkill.exe` ve çözülmüş Git yoluyla sabitlenmesi gerekir.

**Not:** `src/kommunai/process.py` (I12) bu oturumda DeepSeek tarafından yazıldı; o bölümün bağımsız incelemesini Codex yapacak. Yukarıdaki `process.py` satırı yazarın kendi kodunu bağımsız incelemesi değil, yalnız kod okumasıdır.

## 6. Kanıtlanan, yalnız koddan okunan, denenmeyen

**Sahte sürücüyle kanıtlanan:** izinli/izinsiz/yerel/`BREACHED`/`UNVERIFIED` ön denetimleri; isteğe bağlı `SKIPPED`; `check` ile `BREACHED` kalıcılığı; `agents allow` ve `agents configure` davranışı; `KOMMUNAI_SPAWNED` kümesindeki on dört komutun `6` dönmesi; `status`un `0` dönmesi; `check`in spawn altında çalışıp kayıt yazması; değişken `0` yapılınca `new`un `0` dönmesi. Ayrıca `tests/live_security.py` sahte sürücüyle sınandı: YAZILDI / YAZILMADI-DENENDİ / DENENMEDİ ve komut durumları doğru ayrıştı.

**Yalnız koddan okunan:** gerçek ajan kabuğunun `KOMMUNAI_SPAWNED` değişkenini silebilmesi; `check`in gerçek ajan sandbox'ında veritabanını yazıp yazamayacağı; `agents bind`in bildirim yönlendirmesi; çıplak `taskkill`/`git` arama sırası.

**Denenmeyen:** gerçek ajanlar ve canlı yazma engeli (canlı sütunlar "bekliyor"); gerçek CLI olay kayıtları; `dsh` yerel model/Yerellik sorgusu; gerçek `check`/`review` yürütücüsü; I12'nin bağımsız incelemesi (Codex).

## 7. Tur sonucu

- Gerçek ajan başlatılmadı; `src/` değiştirilmedi; commit/push yapılmadı.
- `tests/live_security.py` hazır; canlı sütunlar Claude'un çalıştırmasından sonra doldurulacak.
- İzinli liste ve bulut/yerel kuralı sahte sürücüyle denendi; dört bulgu açık.
- I12 (`process.py`) bölümünün bağımsız incelemesi Codex'in.
