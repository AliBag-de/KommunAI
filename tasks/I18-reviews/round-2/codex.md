# I18 · Tur 2 · codex · GPT-6 · OpenAI · bulut
Commit `331c53919ed414d7545a797b3c656e8db63f0dac`  
Ağaç `10fc343c06a2c51e06c0d59a6ad142df32949f71`  
Süre yaklaşık 2 dk · Çıkış kodu 0 (hedefli denemeler), 1 (unittest kurulumu) · Bitiş nedeni COMPLETED

**VERDICT: FINDINGS**

İlk turdaki dört örnek kapandı. Kilit devirle aynı işlemde bırakılıyor, eski süreç kaydı bekleme süresini atlatmıyor, izin hatasında komutlar dönüyor ve alt CLI `-T` kimliğini alıyor.

- [MEDIUM] src/kommunai/mcp.py:153-154,394-395,457 — SQLite ayrı görevler olarak `T` ve `t` kabul ediyor. Windows'ta aynı tur için PID ve günlük yolları çakışıyor. Bellek içi şema ve sahte dosya denemesinde yalnız `T` canlıyken `t` teslimi hiç süreç başlatmadan RUNNING döndü. Bekleme de diğer görevi canlı sayıyor. Dosya anahtarına görev kimliğini harf büyüklüğünü koruyarak katın.
- [MEDIUM] src/kommunai/mcp.py:203-206,365-370 — Popen başarılı olduktan sonra PID dosyasına yazma hatası da başlatma hatası sayılıyor. Sahte Popen ve PID yazımında PermissionError ile canlı sürece rağmen NOT_RUNNING aldım. Atama kaydedilmeden tekrar teslim ikinci süreç açabilir. PID kaydı hatasını ayrı ele alın ve başlatılan süreci izlemeyi sürdürün.
- [LOW] src/kommunai/mcp.py:346-347,449-450 — `-T` için kullanıcıya verilen `close` ve `reopen` komutlarının ikisi de ayrıştırıcıda eksik task_id hatası veriyor. Gerekçeden sonra `-- -T` kullanın.

Sahte kurulum ve KOMMUNAI_SPAWNED testleri ayrı çalıştırıldığında geçti. tests.test_mcp geçici depoda git init erişim hatasıyla durdu. Gerçek ajan ve istemci kurulumu denenmedi.
