# Eski düzen ve geri dönüş

`pair-work-v1/` çalışan eski skill'in yedeğidir, değiştirilmez. `scripts/pair.sh` projeye bakar: `coordination/` var ama `state.db` yoksa projenin kendi eski betiğini çalıştırır, görev dosyalarına dokunmaz.

## Yeni düzene geçiş

1. Eski düzende açık görevleri kapat, yazma kilidini bırak.
2. Proje klasöründe: `sh <KommunAI>/scripts/pair.sh init --migrate-v1`

## Geri dönüş

1. Yeni düzende açık görevleri kapat, yazma kilidini bırak. Çalışan ajan kalmasın.
2. `python <KommunAI>/legacy/rollback.py <proje klasörü>`
3. Yarıda kesilirse aynı komutu yeniden çalıştır.
4. Denetle: `sh coordination/pair.sh status` komutu `LOCK: free` yazmalı.

Geçişte eski kilit bilerek dolu bırakılır (`kommunai-v2`), iki düzen aynı anda kilit veremez. Hiçbir şey silinmez. Yeni veritabanı, görev özetleri, yönlendirici ve kilit işareti `coordination/v2-backup-<zaman>/` altına taşınır, inceleme raporları `coordination/reviews/` içinde kalır. Baştan yeni düzenle kurulmuş projede geri dönülecek eski düzen olmadığı için betik durur.
