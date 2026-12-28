# I13 | 3. tur | Kör inceleme

- Ajan: codex
- Gerçek model: GPT-6
- Sağlayıcı: OpenAI
- Çalışma ortamı: bulut
- Commit: e873e37d38aea669b2e284c0d3029f7aa83486b3
- Tree: 156ac8e5d2f6bbcb84ff67bf4c2b1a57d50392ec
- Süre: bilinmiyor
- Çıkış kodu: 0 (test komutu)
- Bitiş nedeni: İnceleme tamamlandı
- verdict: FINDINGS

## Bulgular

- [MEDIUM] src/kommunai/panel.py:213 - Ajan bir tanı iletisindeki mutlak kullanıcı yolunu kapalı turun özetine kopyalarsa API yolu aynen yayımlıyor. Sahte sürücünün geçerli raporuna eklediğim sentetik Windows profil yolu /api/state yanıtında doğrulandı. Olasılık orta, özellikle dosya hatalarını aktaran raporlarda.
- [MEDIUM] src/kommunai/panel.py:388 - Başka bir zorunlu inceleyen hâlâ çalışırken ilk teslim reddedilip yeniden denenirse assignments içindeki attempt_count=2 önceki başarısızlığı, iki ret sonrası FAILED ise nihai başarısızlığı açığa çıkarıyor. last_error gizlense de panel.html:1682-1690 bu ipuçlarını gösteriyor. Olasılık orta, birden fazla inceleyenin olduğu turlarda zaman aşımı veya geçersiz teslim yeterli.
- [LOW] src/kommunai/panel.py:758 - HEAD /api/state isteği tam durum okumasını yapıp 200 ve içerik uzunluğu döndürüyor. GET dışındaki tüm yöntemleri reddetme ölçütüne aykırı. Her HEAD isteğinde tekrarlanıyor, gövde dönmüyor ve yazma gözlenmedi.

## Doğrulama

Commit ve tree eşleşti. python -B -m unittest tests.test_panel ile 11/11 test geçti (18,206 saniye). Testler HEAD için 200 bekliyor. Geçici gerçek state.db ve sahte sürücülerle ek HTTP denemesinde açık BEGIN IMMEDIATE işlemi sırasında GET 200 döndü, henüz kalıcılaşmamış başlık görünmedi ve yazıcı işlemi geri alınabildi. Aynı denemede sentetik yolu, HEAD yanıtını ve açık turdaki ACCEPTED/RUNNING ayrımını doğruladım.

Salt okunur bağlantıyı, Host denetimini, CORS ve CSP başlıklarını, metnin DOM'a eklenmesini ve tur filtrelerini koddan inceledim. Açık turdaki yeniden deneme akışını core.py ve panel kodundan izledim. Bu akışı eşzamanlı iki inceleyenle çalıştırmadım. Canlı tarayıcıda farklı köken veya kod çalıştırma denemesi, uzun süreli yük testi ve gerçek ajan çalıştırması yapmadım.

İki MEDIUM bulgu birleştirmeyi engelliyor.
