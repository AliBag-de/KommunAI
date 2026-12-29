# I23 · Tur 1 · Codex · GPT-6 · OpenAI · bulut

Commit `883a16f875d3a9a2eee5847ea5add33f69d790a9` · Ağaç `ee20dbbec3f60323ab10dab1b6b8305e660a27d2`

Süre yaklaşık 3 dk · İnceleme tamamlandı · Test çıkış kodu 1

`git diff 4378cc4..883a16f875d3a9a2eee5847ea5add33f69d790a9`, `git rev-parse`, `git grep`, `git status --porcelain`. `PYTHONPATH=src` ile `python -B -m unittest tests.test_providers` 62 saniyede 8 geçti, 1 başarısız. Panel ve gerçek sağlayıcılar çalıştırılmadı, ağ kullanılmadı.

## FINDINGS

- HIGH — src/kommunai/providers.py:88-103,281,300-304. tests/test_providers.py:74-78 bu ortamda 1 sn zaman aşımına rağmen 61,01 sn bekledi (beklenen <20 sn). Zamanlayıcı `taskkill` sonucunu denetlemiyor. Süreç kapanmazsa `readline()` süresiz bekleyebilir ve havuz tamamlanmadığı için tüm yeni turlar engellenir. Testte sonlandırmanın neden işlemediği doğrulanamadı.
- MEDIUM — src/kommunai/providers.py:72-75,187. AGY için zaman aşımı yalnız doğrudan süreci öldürür. Başlatıcı stdout'u devralan bir alt süreç açarsa o süreç çalışmaya devam eder ve Windows'ta çıktı okunması boru kapanana kadar bekleyebilir.

- HIGH — src/kommunai/providers.py:131,160,185,301. Yalnız yerel projede de havuz tüm kaynakları çağırıyor. Claude, Codex ve agy yerellik bayrağını yok sayıp bulut hesabı kullanımını sorguluyor. Model filtresi sonradan uygulanıyor. tests/test_providers.py:143 yalnız DSH'yi sınar.
- MEDIUM — src/kommunai/providers.py:240. AGY'de elle girilen ad hiçbir gruba uymayınca `or usage` tüm grupları döndürüyor. Test verisinde aynı model için %75 ve %0 görünen iki beş saatlik çubuk çıkar. panel.html:2458 grup adını göstermiyor.
- MEDIUM — src/kommunai/providers.py:280-284. Yerellik değişince beş dakika dolmadan bütün sorgular tekrarlanıyor. tests/test_providers.py:124-125 art arda iki çağrıyı bekliyor.
- HIGH — src/kommunai/providers.py:211,281-289,300-301. Claude ve Codex çalışırken kullanıcı yalnız yerele geçerse yeni durum çalışan turu güncellemiyor. Kuyruktaki DSH sonradan eski `False` ile başlıyor ve yerel Ollama yanıt verince `ollama.com` adresine istek gönderiyor.
- MEDIUM — src/kommunai/panel.html:3855-3873,3903-3912,3995-4032. Modeli ayarlanmamış ajanda liste yüklenirken elle ad yazılırsa `draft.typed` false kalıyor. Odak çıktıktan sonra liste gelince listede olmayan ad gizleniyor. Ekranda “Model seç” varken Kaydet gizli adı Windows onayına gönderiyor.
- MEDIUM — src/kommunai/providers.py:259-275,280-284. Panel saatler sonra tekrar açıldığında ilk durum eski yüzdeyi hâlâ `ok` olarak döndürebiliyor. Yenileme başlarken önbellek geçersiz kılınmıyor, geçmiş sıfırlanma tarihi de denetlenmiyor.
