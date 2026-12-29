# I21 · Tur 1 · Codex · GPT-6 · OpenAI · bulut

Commit `32485317e4e4706a4d07108d9d2909ee2700ca75`  
Ağaç `34242b7a797ccc6948f99c403d97c94da01421a9`

Süre yaklaşık 2 dk · İnceleme çıkışı 0 (git diff) · Bitiş nedeni statik inceleme tamamlandı.

`git diff 379fa78..32485317e4e4706a4d07108d9d2909ee2700ca75` ve `git status --porcelain` çalıştırıldı. Hedef commit’in arşivinde `PYTHONPATH=src python -B -m unittest tests.test_mcp -k setup` çıkış 1 verdi. `tests/support.py:79` geçici depoda `git init` izni alamadı, 0 test çalıştı. Gerçek kurulum, kullanıcı DSH dizini ve ağ kullanılmadı.

Sonuç **FINDINGS**

- **HIGH** `src/kommunai/mcp.py:544–546,553–557,572` — Editör son okuma ile geçici dosyanın hedefe taşınması arasında kaydederse koşulsuz `os.replace` bu kaydı ezer. Geri almada da aynı yarış var. Başta dosya yoksa 553’ten sonra kaydedilen dosya 555’te silinir.
- **HIGH** `src/kommunai/mcp.py:546–548,557,568–572` — DSH reddettiğinde disk doluysa eski içeriği yeniden yazmak başarısız olabilir. İlk değiştirme özgün dosyayı zaten kaldırdı, yedek yalnız bellekte. 501–502 hata döndürürken reddedilen dosya kalır. İlk değiştirmeden hemen sonra, 548’deki `try` öncesinde kesinti de geri almayı atlar.
- **MEDIUM** `src/kommunai/mcp.py:553–560` — Kullanıcı denetim sırasında dosyaya yorum eklerse bayt karşılaştırması tutmaz. DSH reddettiğinde geri alma atlanır, reddedilen kayıt kalır ve mesaj yine de dosyanın geri yüklendiğini söyler.
- **MEDIUM** `src/kommunai/mcp.py:484–486,521,550–551` — `DSH_HOME=.dsh` ise yazıcı yolu çağıranın dizininde çözer. DSH aynı göreli değeri geçici çalışma dizininde alır. Başka dosya denetlenir, geçerli kayıt geri alınabilir.
- **MEDIUM** `src/kommunai/mcp.py:536–546` — Geçerli `- id: a\n...\n` belgesinde ilk satır kontrolü geçer. YAML belge sonu işaretinden sonra yeni belge başlatmadan liste öğesi yazılır. I21’in dokunulmamasını istediği biçim, denetim bitene kadar tüm profillere bozuk sunulur.
- **LOW** `src/kommunai/mcp.py:535,541`, `tests/test_mcp.py:263–267` — CRLF ile biten mevcut listeye LF ile biten satır eklenir. Testte `read_text` satır sonlarını normalleştirdiğinden karışık sonları yakalayamaz.
