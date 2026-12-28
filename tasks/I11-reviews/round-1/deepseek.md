---
task_id: I11
round: 1
agent: deepseek
model: deepseek-v4.1-flash:cloud
model_source: reported
provider: deepseek
locality: cloud
commit: cb8803305ba8466f4c099e6d21337c8447f529be
tree: 5c09c879b97f05f2746538cc8e5aceb853b32d74
duration_ms: bilinmiyor
exit_code: 0
termination_reason: COMPLETED
verdict: FINDINGS
---

## Summary

`cb8803305ba8466f4c099e6d21337c8447f529be` üzerinde I11 1. turu inceledim; yalnız kendi ürettiğim küçük SQLite/JSON örneklerini kullandım. `python -B -m unittest tests.test_metrics` sonucu 5/5 OK (0,602 s, çıkış kodu 0). Determinizm testi (aynı girdiden aynı metin/JSON) geçiyor; normal kabul edilmiş raporlarda bulunan/kaçan/yanlış alarm/süre ayrımı doğru. Ancak Sınır maddesinde ve birkaç gerçekçi girdide sayılar yanlış çıkıyor: anahtar, veritabanındaki başka bir pilot görevi hâlâ açıkken okunabiliyor; I10'un kabul ettiği bazı bulgu biçimleri I11'de tamamen yanlış alarm sayılıyor; ±3 penceresi kesişen iki hata tek bulguyla iki kez bulunmuş sayılıyor; ataması olmayan ve geç raporu olan görevlerde "eksik rapor" bilgisi yanlış/eksik.

## Findings

- [HIGH] src/kommunai/metrics.py:139 - Anahtarın açılmasını koruyan kontrol yalnız `--task` ile verilen görevlerin `tasks.status` değerine bakıyor; veritabanındaki öteki görevleri ve `rounds.state` değerini denetlemiyor. Plan iki pilot görevi öngörüyor: bir görev CLOSED, diğeri OPEN/REVIEWING iken `measure(db, key, {"X": 1})` anahtarı okudu (sentetik DB ile doğrulandı). `test_closed_before_key` iki görevi birlikte verdiği için bu durumu yakalamıyor; anahtardaki eşleşmeyen görev numaraları da sessizce atılıyor. Ayrıca `close` WRITING turunu kapatmadan görevi CLOSED yapabildiği için (sözleşme 3.12) CLOSED/WRITING görev de kontrolü geçiyor; anahtar, pilot turu kapanmadan okunuyor.
- [MEDIUM] src/kommunai/metrics.py:18 - Konum ayrıştırıcısı yalnız `dosya:tek_satır` biçimini (isteğe bağlı tek backtick ile) kabul ediyor. I10'un `validate_review_report` fonksiyonunun `is_valid=True` verdiği `- [HIGH] lib/a.py:10-12 - ...` ve `- [HIGH] `lib/a.py:10`: ...` raporları I11'de `found=[]`, `missed=[A]`, `false_alarms=1` üretiyor. Yani doğru dosya/satırı gösteren kabul edilmiş bir rapor tamamen yanlış puanlanıyor; satır aralığı ve backtick sonrası iki nokta yaygın biçimler.
- [MEDIUM] src/kommunai/metrics.py:52 - Aynı dosyada ±3 pencereleri kesişen iki hata (ör. A 10-12, B 14-16) varsa tek bir bulgu satırı (ör. 12) iki hatayı da `found` sayıyor; `missed` boş kalıyor. Bir bulgu birden çok hataya eşleniyor; bire bir veya en yakın eşleme yok. Yalnızca bir hatayı bulan inceleyen, diğerini de bulmuş sayılıyor ve "kaçan hata" sayısı olduğundan az çıkıyor.
- [MEDIUM] src/kommunai/metrics.py:105 - `_task` ajanları yalnız `review_assignments` satırlarından türetiyor. Hiç atama yoksa (görev `close` ile WRITING turu kapatılmadan CLOSED yapılabiliyor) çıktı `found=0 []` veriyor ve hiçbir `missing`/`unassessed` satırı basmıyor; oysa bütün hatalar değerlendirilmemiştir. "Eksik rapor ayrı gösterilir" maddesi bu girdide sağlanmıyor.
- [LOW] src/kommunai/metrics.py:93 - Geçerli bir geç rapor (`LATE_IGNORED`, `ROUND_ALREADY_CLOSED`, `verdict=FINDINGS`) `late` bloğunda bulunuyor ama ajan yine `missing=true` ve `unassessed=tüm hatalar` oluyor; metin "missing ... unassessed" ile "late ... found" satırlarını yan yana basıyor. Geç raporu eksik rapor sayan bir tüketici yanlış sayar; geç puan ile eksik rapor ayrımı net değil.

## Denenenler

- İstenen dosyaları okudum: `RULES.md`, `tasks/I11.md`, `docs/contract.md` (5. bölüm ve tablolar), `src/kommunai/metrics.py`, `tests/test_metrics.py`, `src/kommunai/reports.py`.
- `PYTHONPATH`'e `src` ekleyerek (mevcut değeri koruyarak) `python -B -m unittest tests.test_metrics` çalıştırdım: 5/5 OK, çıkış kodu 0.
- Sentetik SQLite veritabanları ve JSON anahtarları ile şunları denedim: CLOSED/OPEN/AWAITING_USER/eksik görev; CLOSED ama round 1 WRITING; hiç `review_assignments` satırı olmayan görev; kabul edilmiş, reddedilmiş, yeniden deneme sonrası kabul edilmiş, geçerli geç, geçersiz geç (`ROUND_ALREADY_CLOSED:TIMEOUT`) ve `STALE_ATTEMPT` raporları; zorunlu/isteğe bağlı ve SKIPPED atamalar.
- Bulgu biçimlerini denedim: düz `lib/a.py:10`, backtick'li, backtick sonrası iki nokta, satır aralığı (`10-12`), `./` öneki, kalın yazım, aynı satırda iki konum, açıklama içinde konum, `###` alt başlığı, kod çiti içindeki bulgu.
- I10/I11 entegrasyonunu denedim: `validate_review_report` ile kabul edilen normalleştirilmiş raporu `metrics.measure`'a vererek aynı raporun I10'da geçerli, I11'de yanlış alarm olduğu durumları gösterdim.
- Anahtarın okunma sırasını inceledim: `test_closed_before_key`'in `Path.open` yamasını ve kendi sentetik veritabanımı kullandım; bir görev OPEN iken yalnız öteki görevi haritalayınca anahtarın okunduğunu gördüm.
- Aynı girdiden aynı çıktı: metin ve `--json` çıktısını iki kez karşılaştıran test geçti; ayrıca sıralama/`sort_keys` davranışını kod üzerinden denetledim.
- Hiçbir kod dosyasını değiştirmedim; commit/push yapmadım; gerçek ajan başlatmadım.

## Denenmeyenler

- Gerçek `KommunAI-pilot` deposu, gerçek cevap anahtarı ve gerçek pilot `state.db` açılmadı/listelenmedi (istek gereği); bu yüzden gerçek anahtarın dosya yolu biçimi ve gerçek ajan raporlarının bulgu biçimi denenmedi.
- `close` akışını motor (`KommunEngine`) üzerinden uçtan uca çalıştırmadım; CLOSED/WRITING durumunu sözleşme 3.12 ve `close_task` kodundan doğruladım, sentetik DB'de canlandırdım.
- Tam `python -B -m tests.fast` takımını çalıştırmadım; yalnız istenen `tests.test_metrics` çalıştırıldı. Python 3.14 bu makinede yok; denenmedi.
- Windows yol ayırıcısı (`\` / `/`), mutlak yollar, büyük/küçük harf farkı ve `./` öneki gibi dosya adı normalizasyonlarını gerçek anahtarla denemedim; yalnız `./` önekini sentetik olarak denedim (eşleşmedi).
- Canlı eşzamanlı yazma/WAL anlık görüntüsü, gerçek `review` komutu, süreç çökmesi ve ağ/ajan entegrasyonu denenmedi. Süre ölçülemedi: `bilinmiyor`.
