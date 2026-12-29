# I23 · Tur 2 · Codex · GPT-6 · OpenAI · bulut

Commit `ab8f1ae255906405136f0d8890c5525787fb9e2d` · Ağaç `f9fec70346930228ca4984fc74544a6e614bb5a4`

Yaklaşık 2 dk · Statik inceleme tamamlandı · Son Git kontrolü çıkış kodu 0. `git rev-parse`, `git diff 4378cc4..ab8f1ae`, `git diff 883a16f..ab8f1ae`, `git grep`, `git status --porcelain` ve PowerShell ile dosya okuma. Test, panel ve ağ kullanılmadı.

## Tur 1 (rapor sırasıyla)

1. Kapandı. Sessiz süreçte boru okuması ayrı iş parçacığında, kuyruk beklemesi süreli.
2. Kapandı. AGY artık süreç ağacını Job Object ile yöneten `run_process` kullanıyor.
3. Kapandı. Yalnız yerel başlayan turda bulut programları atlanıyor.
4. Kapandı. Eşleşme yoksa AGY tüm gruplara dönmüyor.
5. MEDIUM — Açık. `src/kommunai/providers.py:304-319,330`. Yalnız yerel turdan hemen sonra buluta izin verilirse tüm havuz yeniden başlıyor. `tests/test_providers.py:158-161` DSH'nin art arda iki çağrısını bekliyor. İkisinde de yerel Ollama sorgulanıyor (satır 220).
6. Kapandı. Kuyruktaki DSH işe başlarken güncel kuralı okuyor.
7. Kapandı. Elle giriş `draft.typed` değerini ayarlıyor.
8. Kapandı. API, sıfırlanmış veya on dakikadan eski yüzdeleri eliyor.

## Yeni bulgular

- HIGH — `src/kommunai/providers.py:220-222,303,314-319`. DSH yerel Ollama yanıtını beklerken panel yalnız yerele geçerse `_local_only` güncelleniyor ama başlamış çağrının `local_only=False` parametresi değişmiyor. Yerel yanıt geldikten sonra yeni bir `ollama.com` isteği başlıyor.
- MEDIUM — `src/kommunai/providers.py:85-105,329-333`. Program istenen yanıt yerine sürekli bildirim yazıp kuyruğu dolu tutarsa süre dolduğunda `get(timeout=0)` satır döndürmeye devam ediyor. Yalnız boş kuyruk zaman aşımı üretiyor. Havuz bitmiyor ve sonraki yenilemeler engelleniyor.
- MEDIUM — `src/kommunai/panel.html:3703-3706,4154-4158,4206`. Ekip formunda odak kalırken kota sıfırlanırsa API yüzdeyi kaldırsa bile `deferAgents` tüm tabloyu donduruyor. Atölye güncellenirken Ekip eski yüzdeyi odak çıkana kadar gösteriyor.
