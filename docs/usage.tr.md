# KommunAI Kullanım Kılavuzu

KommunAI, tek bir yerel Git deposunda birden çok yapay zekâ ajanının birlikte çalışması için komut satırı aracıdır. İlk sürüm **yalnız Windows** ve **Python 3.11+** destekler; ek Python bağımlılığı yoktur.

Rol modele değil göreve aittir: her görevde yazanı ve inceleyenleri kullanıcı seçer.

## 1. Kurulum

KommunAI deposunu yerel diske indirip kurun (Google Drive veya bulut eşitleme klasörüne koymayın):

```powershell
git clone <kommunai-depo-adresi> kommunai
pip install -e ./kommunai
kommunai --help
```

Kurulumdan sonra `kommunai` veya `python -m kommunai` aynı biçimde çalışır. Standart ajan kimlikleri: `claude`, `codex`, `gemini`, `agy`, `dsh`. Yalnız kullanacağınız ajanların CLI araçları kurulu ve `PATH` üzerinde olmalıdır.

## 2. Projede İlk Kurulum

Hedef Git projesinin kök klasöründe (boş klasörse önce `git init` çalıştırın) **tek komut** yeter:

```powershell
kommunai setup
```

Komut `coordination/` yapısını kurar, bilgisayarınızdaki ajanlara izin verir, modellerini yazar ve hepsini aynı anda denetler. Bir kez onay kodu ister ve yazacağı her modeli gösterir. Seçtiğiniz modeller bilgisayarda hatırlanır; sonraki projede yeniden yazmanız gerekmez.

Terminal yerine paneli kullanmak isterseniz proje klasöründe `python -m kommunai.panel` çalıştırın. Proje kurulmamışsa aynı hazırlığı bir Windows penceresinde sorar. Ekip sonradan eksik kalırsa panelde **Ekibi hazırla** düğmesi çıkar.

İsterseniz ajanı veya modeli kendiniz seçin:

```powershell
kommunai setup --agents claude,codex --model codex=<model adı>
```

Tek tek ayar için `agents configure`, `agents allow` ve `check` komutları da vardır. Projede yalnız yerel modellere izin vermek için ilk kurulumdan önce `kommunai init --require-local` çalıştırın.

- Kurulumdan sonra `coordination/`, `AGENTS.md`, `CLAUDE.md` ve `GEMINI.md` commit'lenir; `coordination/.gitignore` yerel veritabanını ve geçici `worktrees/` klasörünü kendiliğinden dışarıda tutar. Raporlar Git geçmişine girer; herkese açık depoya göndermeden önce okunmalıdır.
- `kommunai check --all` kayıtlı beş ajanın tamamını dener; izinli olmayan ajan varsa `6` koduyla biter. İzinli ajanları tek tek denemek önerilir.
- `agy` soğuk açılışta 60–95 sn sürebilir; gerekirse `--timeout 240` verin (varsayılan `180`).
- Eski v1 `coordination/` klasörü varsa önce açık v1 görevlerini kapatıp `kommunai init --migrate-v1` çalıştırın.
- `close`, `reopen`, `reassign`, `agents allow/configure/bind`, `init --allow-agents`, `setup` ve `unlock --force-by-user` komutları terminalde onay kodu ister; kodu yalnız kullanıcı girer.

## 3. İlk Görev: Baştan Sona Örnek

`<yazan>` ve `<inceleyen>` yerine izinli ajan kimliklerinizi yazın:

```powershell
# 1. Görev belgesini (ör. docs/t01.md) yazın ve commit'leyin (/ ayraçlı göreli yol)
git add docs/t01.md
git commit -m "T01 gorev belgesi"

# 2. Görevi açın (çekirdek işlerde farklı model ailesi için --core ekleyin)
kommunai new T01 --title "İlk görev" --spec docs/t01.md --writer <yazan> --reviewers <inceleyen>

# 3. Kilidi alın, yazın, test edin, commit'leyin ve kilidi bırakın
kommunai lock <yazan> T01
# ... değişiklikleri yapıp test edin ve commit'leyin ...
$sha = git rev-parse HEAD
kommunai unlock <yazan> T01

# 4. İncelemeye devredin ve incelemeyi çalıştırın
kommunai pass T01 --from <yazan> --to-review --expected-round 1 --commit $sha --summary "İlk sürüm"
kommunai review T01
```

`kommunai review T01` inceleyenleri geçici detached worktree'lerde çalıştırır, zorunlu inceleyenler bitince turu mühürler ve raporları `coordination/reviews/T01/round-1/` altına yazar.

- **Bulgu varsa:** her bulguyu kendiniz denetleyin, düzeltip yeni commit alın, `lock`/`unlock` sonrası aynı `--expected-round 1` ve yeni `$sha` ile yeniden `pass --to-review` (2. tur açılır) ve `kommunai review T01` çalıştırın. İki turda anlaşma olmazsa iki görüşü kullanıcıya sunun.
- **Temizse:** incelenen tam commit ile kullanıcı onayına devredin (düzeltme olduysa son tur numarasını verin):

```powershell
kommunai pass T01 --from <yazan> --to-user --expected-round 1 --commit $sha --summary "İnceleme temiz" `
  --done "Tabloyu Excel dosyasına aktarabiliyorsun" --look-at "Raporlar sayfasında Dışa aktar düğmesini dene" --not-tested "Çok büyük tablolar"
```

Kullanıcı sonucu denetleyip kapatır veya yeni tur açar (etkileşimli onay ister):

```powershell
kommunai close T01 --reason "onaylandı"
# veya düzeltme için:
kommunai reopen T01 --reason "ek değişiklik istendi"
```

Salt-okunur durum için `kommunai status` (veya `--json`), yarım kalan süreçleri temizleyip görünümleri yenilemek için `kommunai reconcile` kullanın.

## 4. Ajan içinden kullanım (MCP)

Kurulumu bilgisayarda bir kez yapın; komutu gösterir ve onay kodu ister:

```powershell
kommunai mcp-setup claude   # veya codex, agy, dsh
```

Programı yeniden açın ve projede ajana örneğin şunu yazın: "Bu işi KommunAI ile yap: <iş>. Yazan sensin, inceleyen <ajan>." Ajan görevi açar, inceleme ister, sonucu bekler, düzeltir ve temiz olunca size devreder. Proje önce 2. bölümdeki gibi kurulmuş olmalıdır. İzin verme ve görev kapatma MCP'de yoktur; ajan komutu yazar, siz terminalde çalıştırırsınız.

- Codex her KommunAI aracı için ve `.git` klasörüne yazan `git commit` için onayınızı isteyebilir.
- DeepSeek (`dsh`) MCP ile iş başlatamaz; inceleyen veya başlatılan yazar olarak çalışır.
- Yazar başka bir ajansa işi yürüten ajan onu KommunAI ile başlatır. DeepSeek için API anahtarı gerekmez, Ollama kullanılır.
- Kaldırmak için: `claude mcp remove kommunai`, `codex mcp remove kommunai` veya `agy mcp remove kommunai`.

## 5. Yerel Panel

Ekibin masasını gösteren yerel web sayfası. Her ajanın bir karakteri vardır; önündeki paketler elindeki işlerdir, senden karar bekleyenler posta kutuna düşer. Sayfadan görev kapatabilir veya geri gönderebilir, ajanların izinlerini ve modellerini değiştirebilir, ajanı denetleyebilir, duran incelemeyi sürdürebilirsin. Her düğme ayrı bir Windows penceresinde onay ister; "Evet" demeden hiçbir şey değişmez. Süren turun raporları tur kapanana kadar gizlidir. Her ajanın önünde ne kadar kullanım harcadığı ve ne zaman sıfırlanacağı görünür (DeepSeek bunu vermez). **Ayarla** düğmesinde modeli listeden seçersin; liste ajanın kendi programından gelir. Model değişince ekip yeniden denetlenmelidir, panel bunun için **Ekibi hazırla** düğmesini gösterir.

Bir yazar işi bitiremezse panelde **Yazar çalışamadı** kartı çıkar: yeni ajanı seçip **İşi bu ajana ver** dersin. Aynı düğme görevin ayrıntısında da vardır. Sonra işi yürüten ajanın penceresine "devam et" yaz. Yeni bir karar beklenince panel kısa bir ses çalar ve sekme adında sayı görünür. Tarayıcı sesi ancak sayfaya bir kez tıkladıktan sonra açar; üstteki düğme sesi açar ve kapatır.

```powershell
python -m kommunai.panel --root .
# İsteğe bağlı: --port <sayı> --no-browser
```

## 6. Sık Görülen Çıkış Kodları

| Kod | Adı | Anlamı ve ne yapılır |
|---|---|---|
| `0` | `EXIT_OK` | İşlem başarılı. |
| `2` | `EXIT_USAGE` | Eksik/hatalı argüman, geçersiz kimlik veya `--spec` yolu; `--help` ile denetleyin. |
| `3` | `EXIT_NOT_INITIALIZED` | `coordination/state.db` yok; önce `kommunai setup` çalıştırın. |
| `4` | `EXIT_NOT_FOUND` | Görev, ajan, commit veya commit'teki `--spec` dosyası yok; SHA ve belge yolunu denetleyin. |
| `5` | `EXIT_CONFLICT` | Kilit dolu, sıra/tur uyuşmuyor, aynı commit yineleniyor veya eski v1 klasörü var; `kommunai status`, gerekirse `unlock` / `reconcile` / `init --migrate-v1`. |
| `6` | `EXIT_PERMISSION_DENIED` | İzinli olmayan ajan, `unknown` model, `UNVERIFIED`/`BREACHED` yazma engeli, yerellik/rol ihlali, `KOMMUNAI_SPAWNED=1` kısıtı veya reddedilen kullanıcı onayı; `kommunai setup` eksikleri tamamlar. |
| `7` | `EXIT_VALIDATION_FAILED` | `check` bağlantı veya rapor biçimi hatası; ajan CLI kurulumunu ve oturumunu denetleyin. |
| `8` | `EXIT_INCOMPLETE` | Zorunlu inceleyen iki denemede geçerli rapor üretemedi; kullanıcı `reopen` veya `close` seçer. |
| `9` | `EXIT_TIMEOUT` | `wait` veya `check` süre aşımı; `--timeout` değerini artırın. |
| `10` | `EXIT_INTERNAL` | Windows dışı işletim sistemi veya beklenmeyen Git/SQLite/sistem hatası. |

## 7. İlgili Belgeler

- Bilinen sınırlar: [known-limits.md](known-limits.md) · Komut sözleşmesi: [contract.md](contract.md) · Pilot sonuçları: [pilot-results.md](pilot-results.md)
