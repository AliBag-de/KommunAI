# I25 · 1. tur · Codex

GPT-6 · OpenAI · bulut · commit `2d19d1701bb83e0a6d1eb66baf44abb29174bce5` · ağaç `9f6f398d7ec6153c609d04806cb78741b8828f93`  
Süre yaklaşık 2 dakika · inceleme komutları çıkış kodu 0 · bitiş nedeni statik inceleme tamamlandı. Test çalıştırılmadı.

**Sonuç — Düzeltme gerekli.** Kaynak yolları `src/kommunai/` altındadır.

- **HIGH — writing.py:102,121,181 · core.py:1918.** Elle `start_writing` ile alınmış aynı görev ve ajan kilidini `lock_task` başarılı döndürür. `let_agent_write` ikinci yazarı başlatabilir, başlatma hatasında da ilk oturumun kilidini siler. Arka plan işi için atomik olarak yeni kilit isteyin ve yalnız o işin sahiplik kimliği eşleşirse bırakın.
- **HIGH — panel_actions.py:213,347 · core.py:5252.** Panel çalışmayı kontrol ettikten hemen sonra, ortak kilide girmeden önce yukarıdaki mevcut kilitle yazar başlayabilir. Veritabanı görüntüsü hiç değişmediği için `still_approved` geçer ve onay canlı yazarın kilidini kaldırır. Ortak kilit içinde çalışmayı tekrar kontrol edin. `tests/test_writing.py:175` yalnız kilit alma hatasını taklit ediyor.
- **HIGH — background.py:93 · writing.py:143 · abilities.py:342.** PID kaydı yazılamazsa süreç çalışmaya devam eder. `wait_answer` hemen, panel 30 saniye sonra işi başarısız sayar. Böylece canlı yazara rağmen devir veya ikinci başlatma mümkün olur. PID belirsizken `run_work` tarafından tutulan iş kilidini de doğrulayın ve süreç kaydını güvenceye alın.
- **HIGH — abilities.py:344 · writing.py:181.** Süreç zorla kapanırsa hata yalnız bellekte işaretlenir. SQLite kilidi kalır ve başka görev yazmaya başlayamaz. Diskteki `RUNNING` kaydı da eski işin `work` ile tekrar yürütülmesine izin verir. Ölüm doğrulanınca işi kalıcı kapatıp yalnız ona ait kilidi bırakın. `tests/test_writing.py:94` aynı görevi yeniden başlattığı için kalan kilidi yakalamıyor.
- **HIGH — writing.py:170,199 · mcp.py:405.** Örneğin `core.hooksPath=.git/custom-hooks` ise oradaki `pre-commit` değişikliği karşılaştırmaya girmez ve iş başarılı döner. Varsayılan hook değişikliği yakalansa bile MCP yeniden deneme önerir ve sonraki iş değişmiş dosyayı başlangıç kabul eder. Etkin hook yolunu önceden belirleyin, değişiklikte kullanıcı inceleyene kadar yeniden başlatmayı durdurun.
- **HIGH — writing.py:187–198 · drivers/base.py:330–340.** DeepSeek için `--dump-config` beklenirken izin geri alınırsa süreç eski izinle proje erişimi alır. Sürücü doğrulamasından sonra, süreç başlamadan hemen önce izin, model, sıra ve kilit sahipliğini yeniden doğrulayın.
- **MEDIUM — writing.py:207–210.** Önceden değişmiş bir dosya, yazar hiçbir şey yapmasa bile `changed` listesine girer. Koordinatör bunu işe ait sanıp commit edebilir. Başlangıçtaki dosya içeriklerini de karşılaştırın ve önceden kirli dosyaları ayrı bildirin.
