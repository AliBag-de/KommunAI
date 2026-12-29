# İş planı

Kararlar: `docs/decisions.md`. Kurallar: `RULES.md`.

## İşler

I09, I04'ün içindedir. Yazarları kullanıcı onayladı. İnceleyenler modellerin tercihlerine göre yerleştirildi; kullanıcı değiştirebilir.

| İş | Konu | Yazan | Zorunlu inceleyen | İsteğe bağlı | Beklediği |
|---|---|---|---|---|---|
| [I01](../tasks/I01.md) | Komut sözleşmesi ve veritabanı şeması | Gemini | Claude, Codex | Antigravity | - |
| [I02](../tasks/I02.md) | Python çekirdeği: görev, rol, kilit, sıra, tur | Gemini | Claude, Codex | DeepSeek | I01 |
| [I03](../tasks/I03.md) | Beş ajan sürücüsü ve check | Claude | DeepSeek, Codex | Gemini, Antigravity | I01, I10, I12 |
| [I04](../tasks/I04.md) | Test takımı, arıza denemeleri ve Windows uyumu (I09 dahil) | Codex | Antigravity, DeepSeek | Claude | I01 |
| [I05](../tasks/I05.md) | Pilot deposu ve bilinen hatalar | Gemini | Kullanıcı | - | I01 |
| [I06](../tasks/I06.md) | Eski pair.sh ile uyum ve geri dönüş | Claude | Codex, Gemini | DeepSeek | I02 |
| [I07](../tasks/I07.md) | Güvenlik ve yetki incelemesi | DeepSeek | Codex, Antigravity | Gemini | I03, I12 |
| [I08](../tasks/I08.md) | Skill metni, kurallar, kullanım belgesi | Antigravity | Claude | Codex | I02, I03, I06 |
| [I10](../tasks/I10.md) | Rapor doğrulayıcı ve Markdown görünümü | Antigravity | Codex, DeepSeek | Claude | I01 |
| [I11](../tasks/I11.md) | Pilot sonuçlarını ölçme ve karşılaştırma | Codex | DeepSeek | Gemini | I05, I10 |
| [I12](../tasks/I12.md) | Süreç denetimi: süre aşımı, iptal, çıkış kodu | DeepSeek | Claude, Codex | Antigravity | I01 |
| [I13](../tasks/I13.md) | Yalnız gösteren yerel panel | Antigravity | Codex, Claude | - | I02 |
| [I14](../tasks/I14.md) | Güvenlik düzeltmeleri: çekirdek | Gemini, sonra DeepSeek | Codex, Claude | - | I02, I07 |
| [I15](../tasks/I15.md) | Güvenlik düzeltmeleri: süreç yönetimi | DeepSeek | Codex, Antigravity | - | I12, I07 |
| [I16](../tasks/I16.md) | Güvenlik düzeltmeleri: ajan sürücüleri | Claude | Codex, DeepSeek | - | I03, I07 |
| [I17](../tasks/I17.md) | Görev belgesi zorunlu | DeepSeek | Codex, Claude | - | I02, I05 |
| [I18](../tasks/I18.md) | MCP sunucusu | Claude | Codex, DeepSeek | Antigravity | I02, I08, I17 |
| [I19](../tasks/I19.md) | Panel düğmeleri: arka taraf | Claude | Codex, DeepSeek | - | I13, I18 |
| [I20](../tasks/I20.md) | Panel düğmeleri: ekran | Antigravity | Codex, Claude | - | I13, I18, I19 |
| [I21](../tasks/I21.md) | `mcp-setup dsh` | Claude | Codex | - | I18 |
| [I22](../tasks/I22.md) | Tek adımda proje hazırlığı | Claude | Codex | - | I18, I19, I20 |
| [I23](../tasks/I23.md) | Panelde model listesi ve kullanım | Claude | Codex | - | I20, I22 |
| [I24](../tasks/I24.md) | İşi yapabilen ajana verme | Claude | Codex | - | I18, I22 |
| [I25](../tasks/I25.md) | Yazarı doğru ayarla başlatma, panelden devir, ses | Claude | Codex | - | I22, I24 |
| [I26](../tasks/I26.md) | Anlaşılır karar kartı | Claude | Codex | - | I25 |
| [I27](../tasks/I27.md) | Alt ajan açmama kuralı | Claude | Codex | - | I25 |

Gemini CLI 28.12.2026'da kullanıcı kararıyla şimdilik devre dışı. I14'ün kalanını DeepSeek yazıyor.

## Durum

29.12.2026: I01-I27 bitti ve `main`'de. Araç gerçek bir projede kullanılıyor. Planlı yeni iş yok; bilinen sınırlar `docs/known-limits.md` içinde. Aynı anda birden çok yazar bilerek yapılmadı.

## İlk sıra

1. **I01** tek başına. Kullanıcı sözleşmeyi onaylamadan diğerleri başlamaz.
2. Paralel: **I02, I04, I10, I12**
3. **I03, I06**
4. **I05, I07, I11**, sonra pilot (iki görev, ikincisinde yazar değişir)
5. **I08**, başka bir projede kurulum denemesi, kullanıcı onayıyla etkin skill

Bir işin ayrıntısı ve turları kendi iş dosyasındadır.

## Klasörler

| Yol | İçerik |
|---|---|
| `src/kommunai/`, `tests/` | Kod ve testler |
| `tasks/` | İş dosyaları |
| `docs/decisions.md` | Onaylanan kararlar ve ölçümler |
| `legacy/pair-work-v1/` | Çalışan eski skill'in yedeği. Değiştirilmez |
| `config/dsh-ollama.yml` | `dsh headless` için Ollama bulut modeli ayarı. Gizli bilgi içermez |
