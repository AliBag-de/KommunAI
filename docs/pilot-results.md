# Pilot sonucu

28.12.2026, tek Windows bilgisayar, KommunAI `364ce84`. Yazan: Claude.

İki hazır commit, dört ajan, üç bilerek konmuş hata. Hataları Gemini hazırladı; incelemeler bitip görevler kapanana kadar anahtar açılmadı. Pilotta kullanıcı onaylarını, kullanıcının izniyle Claude verdi; onay penceresi bu pilotta denenmedi.

| Görev | İnceleyen | Bulunan hata | Kaçan | Süre |
|---|---|---|---|---|
| 1 | Claude | 2/2 | 0 | 20 sn |
| 1 | DeepSeek | 2/2 | 0 | 66 sn |
| 1 | Antigravity | 0/2 | 2 | 113 sn |
| 2 | Codex | 1/1 | 0 | 31 sn |
| 2 | DeepSeek | 1/1 | 0 | 40 sn |
| 2 | Antigravity | 1/1 | 0 | 101 sn |

Altı raporun altısı ilk denemede kabul edildi. Birlikte üç hatanın üçü de bulundu.

## Elle düzeltilen ölçüm

`kommunai.metrics` yalnız satır yakınlığına bakar. Antigravity'ye 1. görevde bir hatayı "buldu" yazdı; raporundaki o satırlar yuvarlama ve satır sonu hakkındaydı. Tabloda 0/2 yazıyor.

Aracın "yanlış alarm" dediği beş bulgunun hepsi "yeni işlev için test yok" uyarısıdır ve doğrudur. Üç ajan 1. görevde ayrıca anahtarda olmayan bir kusur yazdı: tutar iki kez yuvarlandığı için bir sent sapabilir.

## Bulunan eksik: görev belgesi

İnceleme isteği görev belgesinin yerini söylemiyor. Görev başlığında da yazmıyordu. Üç ajan `docs/` altındaki belgeyi kendisi buldu; Antigravity 1. görevde "belge yok" dedi ve kuralları denetleyemedi.

Aynı commit temiz bir kopyada Antigravity ile dört kez daha denendi:

| Başlıkta belge adı | Bulunan hata | Süre |
|---|---|---|
| var | 2/2 ve 2/2 | 69 ve 73 sn |
| yok | 0/2 ve 0/2 | 131 ve 154 sn |

## Sınırlar

Örnek çok küçük: üç kolay hata, her ajan için bir veya iki görev. Bu tablo ajanları genel olarak sıralamaz. Düzeltme turu ve büyük değişiklikler denenmedi. Gemini CLI devre dışıydı.
