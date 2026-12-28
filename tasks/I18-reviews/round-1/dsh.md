# I18 · Tur 1 · dsh · deepseek-v4.1-flash · DeepSeek · bulut
Commit `4a78706bf5b7fe08a06f038c8782e4490c420545`  
Ağaç `f8c503dc90313a29d94f9c7d38f069f531083deb`  
Süre ~11 dk · Statik inceleme + `tests/test_mcp.py` 11/11 OK · Çıkış kodu 0 · Bitiş nedeni: tamamlandı
**Sonuç — FINDINGS (HIGH yok)**

- [MEDIUM] `src/kommunai/mcp.py:407-451`, `346-384` — İstemci yeniden başlarken breakaway inceleme süreci yaşıyorsa canlılık yalnız DB'deki `RUNNING` satırından okunur; satır sürecin claim tx'inde (core.py:2498-2513) ve `_reconcile_internal`'dan (core.py:2371) sonra yazılır. Henüz claim etmemiş canlı süreç için `wait_review` 15 sn sonra `NOT_RUNNING` der; aynı anda gelen `submit_for_review` `_is_running`'i yanlış görüp ikinci süreci başlatır (check-then-spawn atomik değil) ve o süreç aynı logu "wb" ile açıp (mcp.py:166-174) birincinin tanısını siler, `_last_error` yanlış neden döner. Core claim tx'i çift ajan koşusunu engeller; gerçek sonuç yanlış NOT_RUNNING ve kayıp tanı. I18'in "istemci inceleme sürerken kapanır" kabul ölçütünü doğrudan ilgilendirir; testte canlı-ama-kayıtsız runner durumu yok.
- [LOW] `src/kommunai/mcp.py:104-108`, `365-374` — `round` için ≥1 doğrulaması yok; `_open_review` `(round_num, round_num+1)` kabul ettiğinden `round=0` açık tur 1 ile eşleşir ve `submit_for_review` EXIT_OK döner. CLI `pass` aynı değeri EXIT_USAGE ile reddediyor (core.py:2050).
- [LOW] `src/kommunai/core.py:3633-3639` — Önceki rapor `<previous_report>` etiketleri arasına kaçışsız konuyor; rapor metninde `</previous_report>` geçerse (bu MCP kodunu inceleyen bir turda olası) kalan metin üst düzey yönerge gibi okunur. Sözleşme bu metni veri sayıyor; etiket kaçışlanmalı veya her çağrıda değişen bir sınır kullanılmalı.

Denenen: `tests/test_mcp.py` 11/11 OK; düz `unittest` bu sandbox'ta `tempfile` 0700 dizinlerinde WinError 5 ile setUpClass'ta düşüyor, bu yüzden testler çalışma alanına kuran geçici koşucuyla koşuldu. Round-0 bulguları 2-6 işlenmiş; 1 (Job/breakaway) yalnız kısmen doğrulanabilir.  
Denenmeyen: gerçek Claude/Codex oturumu ve `mcp-setup`'ın gerçek istemciye uygulanması.  
Not: sandbox ACL'i üç boş geçici dizini (`.tmptest`, `.probe4`, `p5 ...`) silmeye izin vermedi; depo dosyası değiştirilmedi, commit yok.
