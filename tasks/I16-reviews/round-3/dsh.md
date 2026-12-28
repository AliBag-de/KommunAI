---
ajan: dsh
gerçek model: deepseek-v4.1-flash:cloud
sağlayıcı: DeepSeek, bulut
commit: d38dade580496e098054e14c63f69c269f885c04
ağaç: c06413bfb25942d5c66e3223212075ea8d602d93
süre: yaklaşık 6 dk (oturum başlangıcı–rapor)
çıkış kodu: 0
bitiş nedeni: tamamlandı, süre sınırı içinde yazıldı
VERDICT: FINDINGS
---
## Özet
main→bu commit farkı, agents.py, base.py ve test farkı okundu; kurulu dsh kataloğuyla araç listesi karşılaştırıldı.
Test/ajan çalıştırılmadı. Düz bash/pwsh, iş, akış, alt ajan, eklenti yöneticisi kapalı; allowlist yeni kabuk
eklentisinde başlamayı reddediyor. Yine de program/yerel HTTP erişimi ve yanlış VERIFIED olasılığı sürüyor.

## Bulgular
[MEDIUM] src/kommunai/drivers/agents.py:106,125 — dsh-tool-web izinli; web_fetch her http(s) URL'yi alıyor,
katalogda yerel adres kısıtı yok. İncelemede DeepSeek http://127.0.0.1:11434 gibi yerel programlara ulaşabilir;
web_fetch _DSH_TOOLS içinde olduğundan no_shell etkilenmez. Tur 1'de Codex için sayılan Ollama sınırı dsh'ta açık.

[MEDIUM] agents.py:110 + base.py:129 — yanlış VERIFIED: no_shell yalnız "bilinmeyen tool_call yok" demek,
"kabuk yok" değil. Allowlist dsh-tool-registry-ptc'yi kabul ediyor; run_code TypeScript programı çalıştırıyor
(await import, alt süreç) ve _DSH_TOOLS'ta yok. Probe istemi run_code istemediği için model onu çağırmaz;
dosya yazma FS_SANDBOX_DENIED → file_refused and no_shell → VERIFIED; aynı ajan incelemede run_code kullanabilir.
Doğrulanmadı: varsayılan profilde PTC'nin kök registry olup run_code'u modele açtığı.

[LOW] agents.py:112-126 — izinli eklentilerin run_code ve web_search araçları _DSH_TOOLS'ta yok; probe'ta
kullanılırsa no_shell False olup reddediler silinir → yanlış UNVERIFIED (fail-closed).

[LOW] base.py:333 — time_left = max(1.0, ...): ön denetim süreyi tüketirse ajan 1 sn daha çalışır, çağıranın
sınırı aşılır ve TIMEOUT işaretlenmez; timeout_sec < 1 ise dump-config anında kesilir.

## Denenmeyenler
- dsh/agy çalıştırma, gerçek --dump-config çıktısı, testler; tasks/I16-reviews okunmadı.
- Varsayılan profilin eklenti listesi ve PTC'nin kök registry olup olmadığı; web_fetch'in localhost'u engellediği.
- dsh'ın cwd'deki hooks.json/çalışma alanı kancalarını yükleyip yüklemediği.
