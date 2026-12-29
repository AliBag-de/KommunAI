# I23 · Tur 5 · Codex · GPT-6 · OpenAI · Bulut

Commit `ed93b4becf181b020b4c49a0da6b14afec56e651` · Ağaç `dcd6ffcb05e84917550b4ee2d4cc5ee4c6803c5c`

Yaklaşık 1 dk · Statik inceleme tamamlandı · Son Git komutunun çıkış kodu 0.
PowerShell ile belge ve kaynak okuma, `rg`, `git rev-parse`, `git diff 4daa8a7..HEAD`, `git show` ve `git status --porcelain`. Test çalıştırmadım, ağı kullanmadım, paneli başlatmadım.

## Kapanan bulgu

**MEDIUM · Tur 4 kapandı** — `src/kommunai/providers.py:311-319`. Kural çalışan turda açıldığında bayrak kilit altında kaydediliyor. Kural tur bitmeden kalksa da turun ardından ilk yenileme bulut kaynaklarını yeniden sorguluyor.

## Yeni bulgu

**MEDIUM · Açık satır gizleniyor ve klavye odağı kayboluyor** — `src/kommunai/panel.html:3116-3120,3419-3426,3500,4267-4271`. Beş tur varken kullanıcı ilk turu, raporu ve bulguyu klavyeyle açar. Altıncı tur geldiğinde ilk tur kapalı gelen “Önceki 1 tur” içine taşınır. Bulgu anahtarı korunsa da kapalı üst öğenin içindeki başlığa odak geri verilemez. Aynı sorun varsayılan açık son turda bir rapor okunurken yeni tur geldiğinde de oluşur. Yenilemede açık satırı görünür tutmak için üst satırların da açık kalması gerekir.
