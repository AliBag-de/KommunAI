# I18 · Tur 0 · codex · GPT-6 · OpenAI · bulut
Commit `3679d8430d2719b3672865b7ed9a7db24f8c9454`  
Ağaç `2b5809bc2ecc7129195a194e4aa34024055cb444`  
Süre yaklaşık 1 dk · İnceleme komutları 0 · Statik inceleme tamamlandı · Canlı ajan ve kapanış testi yapılmadı.
**Sonuç — FINDINGS**

- [HIGH] I18:29,37 — İstemci süreç ağacını sonlandırırsa veya devralınan Job Object kapanışta süreçleri öldürürse ayrı `review` da ölür. Kendi Job’u yalnız çocuklarını temizler (core.py:2371, process.py:323).
  Devam garantisi için yürütücüyü istemci ağacı ve Job’u dışında tek seferlik başlatın. Bu sağlanamıyorsa garantiyi yeniden başlatmayla sınırlayın. Job’dan ayrılmak tek başına ağaç sonlandırmasını önlemez.
- [HIGH] I18:29 — `pass` sonrası başlatma başarısızsa veya zorunlu izin reddedilirse (§3.8) atamalar PENDING kalır. PID henüz yazılmadığından ölü süreç denetimi sonuç vermez (core.py:2502,4492). Bekleme sonsuza dek RUNNING dönebilir.
  Başlatma hatasını iletin. REVIEWING içinde yalnız bekleyen işler kalmışsa süre sonunda «başlama doğrulanamadı» dönün. Aynı görev, tur ve commit için yalnız `review --round N` çağrısını yineleyin.
- [HIGH] I18:16,29 — Alt CLI stdout’u devralırsa sonuç satırı MCP akışına karışır (cli.py:271). Çocuğun stdin ve stdout’unu DEVNULL’a, stderr’ini ayrı tanıya yönlendirin. Sunucu stdout’una yalnız MCP iletileri yazın.
- [MEDIUM] I18:10,32 — Yalnız MCP katmanı değişirse önceki rapor ulaşmaz. İstemi ayrı CLI sürecinde core.py:3240,3593 kuruyor. Çıktı listesine core.py ekleyin.
  N>1 için aynı görev ve ajanın N−1 turundaki ACCEPTED raporunu varsa SQLite’tan alıp `prompt_text` içine veri olarak ekleyin (drivers/base.py:200). Kural 12 yalnız ilk turu kapsar. §1’deki açık tur görünüm yasağı korunur.
- [MEDIUM] I18:26 — 50 sn [Codex’in varsayılan 60 sn sınırına](https://developers.openai.com/codex/mcp/) sığar. Daha kısa yapılandırmada istemci RUNNING yanıtından önce vazgeçer. Beklemeyi 50 sn ile istemci sınırından yanıt payı düşülmüş sürenin küçüğüyle sınırlayın.
- [LOW] I18:38 — Codex kabuk sandbox’ı kullanıcı MCP sunucusunu kapsamaz. Başlatılan Codex inceleyeni zaten `--ignore-user-config` ile bu sunucuyu yüklemez (drivers/agents.py:201). Dolayısıyla bu deneme, giriş koruması bozukken de geçer. Sunucunun `KOMMUNAI_SPAWNED=1` ile araç sunmadan çıktığını ayrıca sınayın.
