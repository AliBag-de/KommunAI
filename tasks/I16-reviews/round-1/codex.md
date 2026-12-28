# I16 | Tur 1 | İnceleyen codex | Yazar Claude
- Model: GPT-6 | Sağlayıcı: OpenAI | Ortam: bulut
- Commit: d47f52f38c674d3b7ab27576e0338c20aa0a69b5
- Tree: 9c41749e0114da9662828d8fc640b14cdcc1b221
- Süre: yaklaşık 120 sn | Çıkış kodu: 0 (hedefli test) | Bitiş nedeni: inceleme tamamlandı

VERDICT: FINDINGS

## Bulgular

- [HIGH] src/kommunai/drivers/agents.py:401 — Ön denetim, etkin araçlar arasında başka bir kabuk olup olmadığını kontrol etmiyor. dsh kullanıcı profili, gerekli terminal hizmetleriyle birlikte farklı bir kimlik altında kurulu `dsh-tool-pwsh-persistent` eklentisini yüklerse bu eklenti `pwsh` sunuyor. Yama yalnızca özgün `tool-pwsh` kaydını kapatıyor. Ek kaydı içeren sahte döküm kabul edildi. Böyle bir profilde DeepSeek program başlatabilir. İncelemeyi yalnızca izin verilen araçları içeren yalıtılmış bir profille başlatın.

- [HIGH] src/kommunai/drivers/base.py:128 — Ek kabuk açıksa ve ajan onu denemezse dosya reddi ve son yanıt tek başına `VERIFIED` için yeterli. Üstelik ajan `pwsh` kullanıp iki yazmada da ret alırsa `no_shell=False` olmasına rağmen `shell_refused` sonucu yine geçiriyor. Bu ikinci durumu tests/test_drivers.py:375 testi başarı sayıyor. DeepSeek için kabuğun kapalı olduğunu yapılandırmadan doğrulayın ve günlükte yasak araç görülürse iki ret olsa bile kanıtı reddedin.

- [MEDIUM] src/kommunai/drivers/agents.py:398 — Ön denetim çağıranın süre sınırından bağımsız 60 saniye bekliyor. Örneğin 5 saniyelik check sırasında döküm 10 saniyede dönerse ajan hâlâ tam 5 saniye alıyor. Döküm 60 saniyede takılırsa `subprocess.TimeoutExpired`, çekirdeğin beklediği `TimeoutError` dalına girmiyor. Aynı süre bütçesini paylaşın ve zaman aşımını dönüştürün.

## Kapsam

- HEAD farklıydı. d3e305f ile hedef commit arasındaki belirtilen farkı Git nesnelerinden okudum. Hedef sürümü belleğe yükleyip `ParserTests.test_dsh` testini ve sahte döküm ile dosya reddi denemelerini çalıştırdım.
- Gerçek ajan, canlı check, program çalıştırma, agy ile düzenleme, zaman aşımı deneyi ve tam test takımı denenmedi. Ek kabuğun bu bilgisayardaki profilde etkin olduğunu doğrulamadım.
