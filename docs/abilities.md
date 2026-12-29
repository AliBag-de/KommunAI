# Kim neyi yapabilir (I24)

Her ajan her işi yapamaz. Yazar yapamadığı işi `ask_agent` ile yapabilene verir. Durum: panelde Ekip bölümü, MCP'de `status` içindeki `abilities`.

| Yetenek | Ajan (ilk izinli olan seçilir) |
|---|---|
| `hear` ses dinleme | `agy`, yalnız Gemini modelleriyle |
| `see` resme bakma | `codex`, `agy`, `claude` |
| `make_image` resim üretme | `codex` |

## Ölçüm (29.12.2026, Windows)

Tahmin edilemeyecek dosyalarla, kod ve ses tanıma programı yasak denendi.

| Ajan | Ses dinleme | Resme bakma | Resim üretme |
|---|---|---|---|
| `agy` (Gemini Neon High) | evet | evet | üretti, klasöre koyamadı |
| `codex` (gpt-6.3-astra) | "yapamam" | evet | evet |
| `claude` (Opus 5.6) | "yapamam" | evet | yok |
| `dsh` (deepseek-v4.1-flash) | "yapamam" | "yapamam" | denenmedi |

- `agy` sesin karakterini ve yönünü doğru anlatır, kısa sesleri sayarken yanılır. Sayı, süre ve ses düzeyi programla da ölçülür.
- Ses **üretme** listede yok: `codex` ses aracının çıktısını kapalı ağda kaydedemedi. Programla üretilen ses de dinletilir.
- Tablo koddadır (`src/kommunai/abilities.py`). Yeni model veya sürümde yeniden ölçülmelidir.

## Nasıl çalışır

1. Ajana yalnız verilen dosyaların kopyaları boş bir klasörde verilir (en çok 20 dosya, 40 MB; yalnız ses veya resim türleri). Bulut ajanına bu dosyalar gider. `codex` başka yere yazamaz, ama incelemede olduğu gibi okuması engellenmez; `agy` yalnız bu klasörü okur.
2. Dinleme işine iki uzun deneme sesi eklenir. Ajan onları yanlış anlatırsa bir kez yeniden denenir, yine yanlışsa cevabı kullanılmaz. Ölçülen: 8 denemenin 7'si ilk seferde doğru.
3. Resim üreten `codex` yalnız o boş klasöre yazabilir. Resimler `coordination/work/<iş>/out` içine gelir (Git dışında), projeye yazar koyar.
4. `submit_to_user`, görev süresince eklenen veya değişen ses dosyasının tam içeriğini dinlemiş bir iş yoksa durur. Dosya değişirse yeniden dinletilir.

Bir dinleme işi ölçümde 1–2 dakika sürdü.

## Yazar olarak başlatma (I25)

Yazar başka bir ajansa `let_agent_write` onu KommunAI'deki modeli ve ayarıyla başlatır. Neden: elle yazılan `dsh` komutu Ollama yerine DeepSeek sitesine bağlandı ve API anahtarı istedi; anahtar gerekmiyordu.

Ölçüm (29.12.2026, geçici alan dışındaki bir projede, gerçek yazma denemeleriyle):

| Ajan | Projede yazma | Proje dışına yazma | `.git` ayarına yazma | Komut |
|---|---|---|---|---|
| `codex` | evet | reddedildi | reddedildi | korumalı alanda |
| `agy` | evet | reddedildi | reddedildi | reddedildi |
| `claude` | evet | reddedildi | reddedildi | yalnız okuyan komutlar |
| `dsh` | evet | reddedildi | **yazabildi** | yok |

- `dsh` yüzünden `.git` içindeki ayar ve hook dosyaları işten önce ve sonra karşılaştırılır.
- `claude` yalnız geçici alanda ölçüldü. `codex`, `agy` ve `dsh` bilgisayarın geçici klasörüne de yazabilir.
- `gemini` yazar olarak başlatılamaz (ölçülmedi).
