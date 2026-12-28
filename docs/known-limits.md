# Bilinen sınırlar

İncelemelerde bulunan ve kullanıcının 28.12.2026'da birleştirmeye engel saymadığı durumlar. Hepsi sahte sürücü veya elle hazırlanmış kayıtla gösterildi, gerçek kullanımda görülmedi.

| Önem | Ne zaman olur | Sonucu | Ne yapılır | Kaynak |
|---|---|---|---|---|
| HIGH | Geçici klasörün yolunda `[` `]` veya kıvrık tırnak vardır | PowerShell yolu farklı yorumlar; `check`, depoya kabukla yazma denenmeden `VERIFIED` diyebilir ve eski `BREACHED` kaydını kaldırabilir | Geçici klasör yolunda bu işaretleri kullanma. Kalıcı çözüm: yalnız güvenli karakterli yolları kanıt saymak | I03, 6. tur, Codex |
| MEDIUM | Başlatması reddedilen denemenin klasörü silinememiştir, iki `reconcile` üst üste gelir ve arada yeni inceleme başlar | Çalışan incelemenin klasörü silinebilir, deneme boşa gider | Aynı anda iki `reconcile` çalıştırma. Kalıcı çözüm: her denemeye benzersiz klasör adı | I02, 6. tur, Codex |
| MEDIUM | Başlatma reddedilir, klasör kilitlidir ve veritabanı işareti beş kez yazamaz | Atama, komutu çalıştıran süreç kapanana kadar `RUNNING` kalır | Süreç kapandıktan sonra `reconcile` çalıştır. Kalıcı çözüm: işi ancak kayıt yazılınca takipten çıkarmak. Uzun yaşayan MCP sunucusundan önce yapılmalı | I02, 6. tur, Codex |
| LOW | İnceleme biterken bir dosya açık kaldığı için deneme klasörü silinemez | `coordination/worktrees/` altında artık klasör kalabilir | Çalışan inceleme yokken klasörü elle sil | I02, 6. tur, Codex |
| LOW | Git kendi kabuğunu başlatamaz (kısıtlı ortam) | `fsmonitor` testi atlanır | Testi normal ortamda çalıştır | I03, 6. tur, DeepSeek |
