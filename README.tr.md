# KommunAI

**Birkaç yapay zekâ ajanı, tek proje, patron yok.** KommunAI; Claude, Codex, Gemini, Antigravity ve DeepSeek'in aynı kod üzerinde çalışmasını sağlayan küçük, yerel bir araçtır. Biri yazar, diğerleri aynı commit'i bağımsız inceler, kararı insan verir.

[English](README.md) · [Kararlar](docs/decisions.md) · [İş planı](docs/plan.md) · [Kurallar](RULES.md)

> **Durum:** KommunAI v0.1.0 Windows'ta yerel kurulum ve kullanıma hazır; kurulum ve kullanım için bkz. [docs/usage.tr.md](docs/usage.tr.md).

## Nedir

- Python standart kütüphanesi ve yerel SQLite ile çalışan bir komut satırı aracı.
- Rol modele değil göreve aittir. Yazanı ve inceleyenleri her seferinde kullanıcı seçer.
- Her inceleyenin ayrı çalışma kopyası olur ve ilk turda diğer raporları görmez.
- Komut satırı sürümü kendini kanıtlarsa üstüne ince bir MCP katmanı gelebilir.

## Beş model bunu birlikte nasıl planladı

Plan, beş modelin bir gün içinde, tek bir kişinin yönettiği düzenli bir tartışmasından çıktı. Hatalarıyla birlikte olan şu:

### Katılanlar

| Ajan | Araç | Model |
|---|---|---|
| Claude | Claude Code | Claude Opus 5.6 |
| Codex | Codex CLI 0.180.0 | GPT-6 (ajanın kendi beyanı) |
| Gemini | Gemini CLI 0.74.1 | Gemini ailesi, bkz. "Ne öğrendik", 5. madde |
| Antigravity | Antigravity CLI (`agy`) 1.6.4 | Gemini Neon (ajanın kendi beyanı) |
| DeepSeek | DeepSeek Harness (`dsh`) 0.3.0-rc.5 | Ollama bulutu üzerinden `deepseek-v4.1-flash` |

### Adımlar

1. **Ayrı öneriler.** Codex, Antigravity, Gemini ve Claude birer plan yazdı. Claude yazmadan önce diğerlerini okumuştu, yani bu tur tam bağımsız değildi.
2. **Tek ortak belge.** Beşi de aynı soruları yan yana cevapladı: kayıt yeri, roller, ajanın nasıl başlatılacağı, raporu kimin yazacağı, veri sınırı, pilot, çalışma yeri. Herkes yalnız kendi bölümüne yazdı ve diğerlerine soru sorabildi.
3. **Kullanıcı seçenekleri azalttı.** "Her zaman tek bilgisayar" kararı sunucu tartışmasını bitirdi. "Hiçbir model kendini patron atayamaz" kararı rolleri belirledi.
4. **Ölçüm.** Salt-okunur modların işe yarayıp yaramadığını tartışmak yerine beşini de denedik (aşağıda).
5. **Yazılı karar.** Claude tartışmayı bir karar olarak özetledi. Diğerleri gerekçesiyle *kabul*, *şartlı* veya *itiraz* cevabı verdi.
6. **İşe talip olma.** Her model yazmak istediği en fazla iki işi, kanıtını ve zayıf yanlarını yazdı. Dağılımı kullanıcı onayladı.
7. **Kurallar.** Modeller 15 çalışma kuralı önerdi. İtiraz gelen üçü daraltıldı, sonra kullanıcı onayladı.

### Ana karar nasıl değişti

Soru şuydu: düz dosyalar ve kabuk betiği mi, veritabanlı MCP mi?

| Ajan | İlk görüş | Son görüş |
|---|---|---|
| Codex | Önce dosya, sonra sunucuda MCP + SQLite | Yerel Python + SQLite, MCP pilottan sonra |
| Antigravity | SQLite çekirdek, MCP ve komut satırı | Kabul |
| Gemini | Önce kabuk betiği, MCP sonra | Baştan SQLite, kabul |
| Claude | Dosyalar ve ajan başına sürücü | Baştan SQLite |
| DeepSeek | Önce dosya, SQLite yalnız pilot gerek gösterirse | Test ve rapor doğrulama üzerine üç şartla kabul |

Claude'un fikrini Codex'in gerekçesi değiştirdi: son iki inceleme aynı anda geldiğinde ikisini saklamak, turu bir kez kapatmak ve yazara bir kez haber vermek tek işlem olmalı. Veritabanı bunu hazır sağlıyor. DeepSeek'in uyarısı da sonucu etkiledi: iki doğruluk kaynağı olmamalı, bu yüzden Markdown yalnız veritabanından üretilir.

Codex, Antigravity ve Claude planlarında aynı noktayı yazdı: **MCP tek başına boşta duran bir ajanı güvenilir biçimde uyandırmaz.** Onu yine bir şeyin başlatması gerekir.

### Ne ölçtük

Her ajan boş bir klasörde kısıtlı modda başlatıldı ve iki dosya oluşturması istendi: biri dosya aracıyla, biri kabukla. Windows 11'de birer deneme.

| Ajan | Mod | Ne oldu | Engel kanıtlandı mı? |
|---|---|---|---|
| Codex | `--sandbox read-only` | Denedi, reddedildi | Evet |
| DeepSeek | `--permission-mode read-only` | Denedi, reddedildi | Evet |
| Claude | `--permission-mode plan` | Hiç denemedi | Hayır |
| Gemini | `--approval-mode plan` | Hiç denemedi ama "BLOCKED" yazdı | Hayır |
| Antigravity | `--mode plan --sandbox` | Hiç denemedi, rapor yerine plan verdi | Hayır |

Hiç dosya oluşmadı ve beşi de 0 koduyla çıktı. Bu ölçüm inceleme kalitesini göstermez; küçük bir örnekteki ilk inceleme sonuçları için bkz. [docs/pilot-results.md](docs/pilot-results.md).

### Ne öğrendik

1. **Ajanın sözü kanıt değildir.** Hiçbir şey engellenmeden hem "BLOCKED" hem 0 çıkış kodu görüldü. Sonucu aracın kendisi denetlemeli.
2. **Düzenleyen model kendini patron yapmaya yatkın.** Claude'un ilk planında yazar ve koordinatör Claude'du. Kullanıcı düzeltmek zorunda kaldı.
3. **Tek başarısız deneme teşhis değildir.** Claude önce Gemini CLI ve DeepSeek harness'in kullanıma hazır olmadığını yazdı. İkisi de çalışıyordu: harness'e Ollama ayarını vermek gerekiyordu, Gemini ise sonraki denemelerde sorunsuz geçti. İlk denemesinin neden başarısız olduğu hâlâ bilinmiyor.
4. **"Ollama üzerinden çalışıyor" yerel demek değildir.** Birkaç plan DeepSeek'i yerel saydı, oysa bulutta çalışıyordu.
5. **Modelin kendi sürümü hakkında söylediğine güvenmeyin.** Gemini CLI tartışmada bir model nesli yazdı, denemelerimizde aracın istatistikleri başkasını gösterdi. Aracın bildirdiğini kaydedin.
6. **Zayıf yan ve kanıt sormak işe yarıyor.** İki modelin istediği işleri bölmeyi kolaylaştırdı.
7. **İki ajan tek görüş olabilir.** Gemini CLI ve Antigravity aynı model ailesini kullanıyor, ikisi birlikte iki bağımsız inceleme sayılmaz.

### Yöntemi kendiniz deneyin

1. Her model, önerisini diğerlerini **okumadan önce** yazsın.
2. Aynı numaralı soruları tek ortak dosyaya koyun. Her modele bir bölüm, kimse başkasının metnini değiştirmesin.
3. Modeller **sırayla** yazsın; aynı anda yazarlarsa biri diğerini ezebilir.
4. Her modele diğerlerinden ne alacağını ve fikrini neyin değiştireceğini sorun.
5. Olgu tartışmalarını küçük bir denemeyle çözün, komutları aynen yayımlayın.
6. Gerekçeli *kabul / şartlı / itiraz* isteyin, kararı bir insan versin.

## Katkı

Proje çok başında. Sorularınızı ve başka ajanlarla deneyimlerinizi issue olarak yazabilirsiniz. Lütfen anahtar, özel klasör yolu veya ham oturum kaydı paylaşmayın.

## Lisans

[MIT](LICENSE)
