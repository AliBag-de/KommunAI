# I04

Depo kökünde PowerShell veya Git Bash ile Python 3.13 üzerinde çalıştırın.

- `python -B -m unittest tests.test_tools` yalnız hazır türleri ve test araçlarını kullanır.
- `python -B -m tests.fast` tüm testleri gruplara ayırıp ayrı Python süreçlerinde paralel çalıştırır. Herhangi bir grup başarısızsa çıkış kodu 1 olur. Aşağıdaki modüller gereklidir.
- `python -B -m unittest discover -s tests -t .` çekirdek, CLI, rapor ve süreç modüllerini de gerektirir. Eksik modül başarısızlık sayılır. Canlı ajan çağrısı yoktur.
- Gerçek konsolu ayrı sınayın. Her iki kabukta `python -B -m tests.console confirm` ile gösterilen kodu girin. Sonra `python -B -m tests.console timeout` çalıştırıp hiçbir şey girmeyin. İkinci komut 120 saniye beklerken ayrı bir SQLite yazma kilidi alabilmeli ve CLI kod 6 ile dönmelidir. Her çağrı yeni bir geçici depo kullanır.

FakeDriver gerçek Git durumunu ölçer. Süre ve rapor içeriği sentetiktir. PID yarışlarında I12 üzerinden yerel bir Python alt süreci başlatır. Bu testlerin hiçbiri canlı sürücü yazma engelini kanıtlamaz.
