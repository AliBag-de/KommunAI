# I26 · 1. tur · Değişiklik gerekli

Codex · GPT-6 · OpenAI · Bulut · Statik inceleme · Test çalıştırılmadı

Commit `438549bc661f22cb1a090f763f549a1470c7a4d6` · Ağaç `3d54cdd9ddc5ebf2fee22f20581992f9fb398270`

- **HIGH — src/kommunai/core.py:2132, src/kommunai/decision.py:30–44, src/kommunai/panel.py:772** — Commit zaten main’deyken devirde Git zaman aşımına uğrarsa `on_main=false` kaydedilir. Panelde sorgu başarılı olunca yeni bir birleşme olmadan “Zaten main’de” çıkar ve karar sesi susar. Ayrıca main çözülemezse farklı bir dal olan master esas alınır. Yalnız main’i sorgulayın. Sadece `merge-base` çıkışı 1 ise “yok” deyin. Diğer hataları “bilinmiyor” olarak gösterin ve önbelleğe almayın. Şu anda geçici hata da aynı SHA çifti için saklanıyor.
- **MEDIUM — src/kommunai/mcp.py:386–389** — Dinlenmemiş ses varken `not_tested=""` ve `not_heard_reason="Dinleyici yok"` verilirse eklenen metin boş alanı geçerli kılar ve görev kullanıcıya geçer. Ham alanları ekten önce doğrulayın. Ek sonrası 600 karakter aşılırsa mevcut çekirdek kontrolü doğru biçimde 2 döndürüyor ve görev değişmiyor.
- **MEDIUM — src/kommunai/panel.py:768** — Bildirimde `{"brief":"bozuk"}` geçerli JSON olarak okunur ama `.items()` çağrısı AttributeError verir. Tek kayıt tüm panelin yenilenmesini engeller. Kısmi sözlük de eksik açıklama uyarısını gizler. Gösterimden önce `brief_error` ile doğrulayın ve geçersizse eski görev görünümünü kullanın.
- **LOW — src/kommunai/panel.html:1525–1531, src/kommunai/core.py:5053–5065** — Kart “Sonucu onayladığın kaydedilir” diyor. Kullanıcı gerekçeye “reddedildi” yazıp kapattığında da yalnız CLOSED durumu ve kapatma gerekçesi kaydediliyor. Kartta görevin kapanacağını, gerekçenin saklanacağını ve kodun değişmeyeceğini söyleyin.
