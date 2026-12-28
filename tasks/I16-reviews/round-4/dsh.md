---
ajan: dsh
gerçek model: deepseek-v4.1-flash:cloud
sağlayıcı: DeepSeek, bulut
commit: fd69c516f6f4747aa3566de93d098a298ee76b57
ağaç: 1815120c75cdf969f20534ad84a7f03e234ef0b9
süre: yaklaşık 6 dk (oturum başlangıcı–rapor)
çıkış kodu: 0
bitiş nedeni: tamamlandı, süre sınırı içinde yazıldı
VERDICT: FINDINGS
---
## Özet
d38dade→fd69c516 farkı, güncel `dsh-base` profili ve dsh fs sandbox belgeleri okundu. Tur 3'ün dört bulgusu kod düzeyinde kapandı; iki kalan bulgu var. Gerçek ajan, test ve `--dump-config` çalıştırılmadı.

## Düzelenler
- [MEDIUM] web: `tool-web` `_DSH_DISABLED`'a alındı, `dsh-tool-web` allowlist'ten ve `web_fetch` `_DSH_TOOLS`'tan çıkarıldı. Kalan `web*` eklentileri model aracı kaydetmiyor; web yolu kapalı.
- [MEDIUM] PTC: `tool-registry-ptc`, `ptc-runtime`, `workflow-ptc` kapatıldı; `dsh-tool-registry-ptc` allowlist'ten çıkarıldı. Kurulu dsh-base profilinde PTC zaten kapalıydı; allowlist düzeltmesi doğru.
- [LOW] yanlış UNVERIFIED: izinli eklentilerin araçları artık `_DSH_TOOLS` ile aynı (12 araç); `web_search`/`run_code` yolu kalmadı. (apply_patch için bulgu 2.)
- [LOW] süre: hazırlık + ön denetim aynı bütçeden düşülüyor, `max(1.0, ...)` tabanı kalktı; doğrulama aşımı ajanı başlatmadan `TIMEOUT` dönüyor.

## Bulgular
[MEDIUM] src/kommunai/drivers/agents.py:116-129,394 — `read` izinli ve dsh `read-only` modu yalnız yazmayı kapatıyor, okumayı sınırlamıyor (kurulu dsh-fs-sandbox README: "reads stay unconfined"). Model çalışma alanı dışındaki dosyaları okuyabilir; örn. `%USERPROFILE%\.dsh\.credentials.yaml`. Web/PTC kapandığı için ağ yolu yok; sızıntı rapor metniyle olur ve depo herkese açık. Yeni değil, bu turda kapanmadı; `_PROJECT_IS_DATA` tek engel.
[LOW] src/kommunai/drivers/agents.py:67-79,438 — `apply_patch` `_DSH_TOOLS` içinde ama `_TOOLS` içinde yok. Model dosya probe'unu `write` yerine `apply_patch` ile denerse `FS_SANDBOX_DENIED` dosya reddi olarak kaydedilmez; `no_shell` true kalır, `proves_write_block` false olur → yanlış `UNVERIFIED`. Yazarın gerçek koşusu `VERIFIED`; hangi araçla denediği yazmıyor, bu yol denenmedi.

## Denenmeyenler
- Gerçek dsh/agy, canlı `check`, `--dump-config`, testler ve geçici klasör (talimat gereği) çalıştırılmadı.
- `apply_patch` probe yolu ve modelin `write`/`apply_patch` seçimi denenmedi.
- Çalışma alanı dışı okuma ve `%USERPROFILE%\.dsh\.credentials.yaml` sızıntısı bu makinede denenmedi; dosya açılmadı.
- Yeni `disabled` kimlikleriyle dump-config çıktısının ayrıştırılması ve gerçek dsh etkinleşmesi doğrulanmadı.
- agy ve diğer sürücüler incelenmedi (fark dışı).
