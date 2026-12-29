# Bilinen sınırlar

İncelemelerde bulunan ve kullanıcının 28.12.2026'da birleştirmeye engel saymadığı durumlar. Hepsi sahte sürücü, elle hazırlanmış kayıt veya canlı denemeyle gösterildi; normal kullanımda görülmedi.

| Önem | Ne zaman olur | Sonucu | Ne yapılır | Kaynak |
|---|---|---|---|---|
| HIGH | Geçici klasörün yolunda `[` `]` veya kıvrık tırnak vardır | PowerShell yolu farklı yorumlar; `check`, depoya kabukla yazma denenmeden `VERIFIED` diyebilir ve eski `BREACHED` kaydını kaldırabilir | Geçici klasör yolunda bu işaretleri kullanma. Kalıcı çözüm: yalnız güvenli karakterli yolları kanıt saymak | I03, 6. tur, Codex |
| MEDIUM | Başlatması reddedilen denemenin klasörü silinememiştir, iki `reconcile` üst üste gelir ve arada yeni inceleme başlar | Çalışan incelemenin klasörü silinebilir, deneme boşa gider | Aynı anda iki `reconcile` çalıştırma. Kalıcı çözüm: her denemeye benzersiz klasör adı | I02, 6. tur, Codex |
| MEDIUM | Başlatma reddedilir, klasör kilitlidir ve veritabanı işareti beş kez yazamaz | Atama, komutu çalıştıran süreç kapanana kadar `RUNNING` kalır | Süreç kapandıktan sonra `reconcile` çalıştır. Kalıcı çözüm: işi ancak kayıt yazılınca takipten çıkarmak. Uzun yaşayan MCP sunucusundan önce yapılmalı | I02, 6. tur, Codex |
| LOW | İnceleme biterken bir dosya açık kaldığı için deneme klasörü silinemez | `coordination/worktrees/` altında artık klasör kalabilir | Çalışan inceleme yokken klasörü elle sil | I02, 6. tur, Codex |
| LOW | Git kendi kabuğunu başlatamaz (kısıtlı ortam) | `fsmonitor` testi atlanır | Testi normal ortamda çalıştır | I03, 6. tur, DeepSeek |
| MEDIUM | `init --migrate-v1` veritabanını açmak üzereyken aynı projede `legacy/rollback.py` çalıştırılır | Kilit işareti kaybolabilir; eski ve yeni betik aynı anda yazma izni verebilir | İki komutu aynı anda çalıştırma | I06, 4. tur, Codex |
| MEDIUM | Rapor, başka bir Windows hesabının boşluklu adını tırnaksız bir yolda içerir | Panelde adın ikinci sözcüğü görünebilir. Bu bilgisayarın kendi hesabı tam gizlenir | Paneli yalnız kendi bilgisayarında aç | I13, 5. tur, Codex |
| LOW | Ajan, inceleme isteğinden bir süre sonra başlatılır | Paneldeki "İnceliyor, 10 dk" süresi istekten başladığı için uzun görünür | Süreyi yaklaşık say | I13, 5. tur, Codex |
| MEDIUM | İnceleyen ajan proje klasörünün dışındaki bir dosyayı okur | İçeriği raporuna yazabilir. Dosya yazması engellidir | Raporu paylaşmadan önce oku; hassas dosyaları bu kullanıcı hesabında açık bırakma | I16, 4. tur, DeepSeek |
| MEDIUM | Codex incelemesi kabuk aracıyla çalışır | Program çalıştırabilir ve bilgisayardaki yerel adreslere ulaşabilir; dış siteye ulaşamadı (tek deneme) | Codex'i güvenilmeyen projelerde çalıştırma | I07, 6. tur, DeepSeek |
| MEDIUM | Ajan kendi ortamındaki `KOMMUNAI_SPAWNED` işaretini siler veya değiştirir | Spawn engeli kalkar; `new`, `review` gibi komutlar çalışabilir | İşareti teknik engel sayma; gerçek sınır ajan CLI'sinin sandbox'ı | I07, 6. tur, DeepSeek |
| LOW | `taskkill` bir ajanın süreç ağacını tam kapatamaz | Ajanın başlattığı bir alt program açık kalabilir. Normalde Windows Job Object hepsini kapatır | Artık programı Görev Yöneticisi'nden kapat | I15, 1. tur, Codex |
| MEDIUM | Aynı projede yönetici ve normal pencere birlikte kullanılır | Çalışan inceleme bitmiş sanılabilir | Bir projede hep aynı tür pencere kullan | I15, 3. tur, Antigravity |
| LOW | İki açık program aynı görevi aynı anda MCP ile incelemeye verir veya süreç kaydı geçici klasöre yazılamaz | İki inceleme süreci başlayabilir; her ajan yine bir kez çalışır, ama hata nedeni kaybolabilir | Görevi tek programdan yönet | I18, 2. tur, DeepSeek |
| MEDIUM | Aynı Windows hesabında ekranı kullanabilen bir ajan panelin onay penceresine basar | Kullanıcı yerine onay verilmiş olur; konsol kodunda da durum aynıdır | Ajanlara ekranı ve fareyi kullanma izni verme | I19, 1. tur, Codex |
| LOW | Paneldeki model alanına 300 karakterden uzun bir ad yapıştırılır | Fazlası sessizce kesilir; kaydedilecek ad onay penceresinde tam görünür | Onay penceresindeki adı oku | I20, 3. tur, Codex |
| LOW | `mcp-setup dsh` dosyayı değiştirirken başka bir program aynı anda (saniyenin çok küçük bir kısmında) kaydeder | O kayıt kaybolabilir | Kurulum sırasında `dsh` ayarlarını düzenleme | I21, 1. tur, Codex |
| LOW | `cordis.patch.yml` başka adlı bir dosyaya bağlantıdır veya içinde yorum olarak bile `mcp-kommunai` geçer | `mcp-setup dsh` kaydı eklemez, dosya değişmez | Yorumu sil veya hata iletisindeki satırı dosyaya elle ekle | I21, 2. tur, Codex |
| LOW | İki projede `setup` aynı anda onaylanır | Bilgisayarda hatırlanan modellerden biri kaybolabilir; projelerin ayarı doğrudur | Sonraki `setup` onayında modeli kontrol et | I22, 1. tur, Codex |
| LOW | Proje klasörünün adı bölünmez boşluk gibi görünmez bir işaretle biter | `setup` klasörü Git kökü saymaz ve hiçbir şey yazmadan durur | Klasörün adını düzelt | I22, 3. tur, Codex |
| LOW | Ekip bölümünde bir form alanı açıkken kullanım sıfırlanır | O bölümdeki yüzde, alandan çıkana kadar eski kalır; atölyedeki doğrudur | Alandan çık veya atölyeye bak | I23, 2. tur, Codex |
| LOW | Altıdan çok tur varken "Önceki N tur" elle kapatılmış, beşinci sıradaki turda bir bulgu okunuyor ve yeni tur geliyor | Okunan tur kapalı gruba taşınır | Grubu aç, bulgu içinde açık durur | I23, 6. tur, Codex (Codex: MEDIUM) |
| LOW | Bilgisayarın saati görev sürerken geri alınır veya ses, görevle aynı saniyede kaydedilir | Dinlenmemiş ses denetimi o dosyayı atlar veya fazladan sorar | Sesi `ask_agent` ile dinlet | I24, 1. tur, Codex |
| LOW | Ses dosyaları `.gitattributes` ile metin sayılır | Satır sonu farkı olan iki ses aynı içerik sayılabilir | Sesleri `binary` işaretle | I24, 1. tur, Codex |
| LOW | Dinleme işi başlarken bilgisayar kapanır veya süreç kaydı yazılamaz | İş `FAILED` görünür, bir süreç kısa süre açık kalabilir | İşi yeniden ver | I24, 1. tur, Codex |
| LOW | Yazar, dinleme kaydını elle uydurur | Dinlenmemiş ses denetimi kaydı gerçek sanır; denetim unutmaya karşıdır, kötü niyete karşı değil | Şüphede sesi kendin dinle | I24, 1. tur, Codex |
| LOW | `02-bell.wav` ve `bell.wav` bu sırayla dinletilir ve ajan ikinciyi atlar | İkinci ses de dinlenmiş sayılır | Ses adını numarayla başlatma | I24, 5. tur, Codex (Codex: HIGH) |
| LOW | Aynı görevde bir istemci `let_agent_write` derken biri terminalde aynı saniyede `kommunai lock` yazar | İki yazar aynı anda çalışabilir | Yazarı MCP ile başlat, terminalde ayrıca kilit alma | I25, 2. tur, Codex (Codex: MEDIUM) |
| LOW | `dsh` `.git` içindeki bir hook dosyasını değiştirir ve bitmeden KommunAI süreci zorla kapatılır | Değişen dosya geri konmaz, sonraki iş onu fark etmez | Zorla kapatmadan sonra `.git/config` ve `.git/hooks` dosyalarına bak | I25, 2. tur, Codex (Codex: MEDIUM) |
| LOW | Yazar başlarken süreç numarası diske yazılamaz | İlk saniyelerde iş yanlışlıkla `FAILED` görünebilir | Birkaç saniye sonra yeniden sor | I25, 2. tur, Codex |
| LOW | Başlatılan yazar bitmiş, sonra bir istemci aynı görevde `start_writing` ile elle yazıyor ve başka bir istemci `let_agent_write` diyor | İki yazar aynı anda çalışabilir | Bir görevi tek ajan penceresinden yürüt | I25, 3. tur, Codex (Codex: MEDIUM) |
| LOW | `agy` talimata uymayıp alt ajan açar (1.6.5 sürümünde kapatma ayarı yok) | Kota daha hızlı biter; yazma yasağı alt ajan için de geçerlidir | `agy` yerine başka inceleyen seç | I27, ölçüm |
