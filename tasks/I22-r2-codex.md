# I22 · Tur 2 · Codex · GPT-6 · OpenAI · bulut

Commit `6bcd154b379cbff0376c53480846d13a1ed8778d`

Ağaç `29ca82e4a9aaf7ed72a05e445ac6e07cbf0e648d`

Yaklaşık 2 dakika. Statik inceleme tamamlandı. HEAD doğrulandı. `git diff f3941b0..6bcd154`, `git diff a504004..6bcd154`, `git show`, `git grep`, `git status --porcelain` çalıştırıldı. Her iki aralıkta `git diff --check` çıkış kodu 2 (yalnız ilk tur raporu). Test ve setup çalıştırılmadı, ağ kullanılmadı.

## İlk tur

1. HIGH kapandı. Pencere proje iznini ve kaldırılan istisnayı gösteriyor.
2. MEDIUM kapandı. Onay sırasında oluşan veritabanı init öncesinde çakışma sayılıyor.
3. MEDIUM kapandı. Son sorgu geri alınan izni görüyor.
4. MEDIUM kapandı. Geçersiz gitdir işaret dosyasını Git reddediyor.
5. MEDIUM kapandı. Hatırlanan program kaldırılmışsa kurulu önerilere dönülüyor.
6. MEDIUM kapandı. MCP model komutunu veriyor, varsayılan seçimde Gemini diğerlerini durdurmuyor.
7. LOW kapandı. §3.14 dosya koşulunu proje ile sınırlıyor.
8. LOW kabul edilmiş sınır olarak kapandı (docs/known-limits.md).

## FINDINGS

- MEDIUM — src/kommunai/setup.py:193-196. Claude ve Gemini izinliyken Gemini modeli bilinmiyorsa `setup --agents claude,gemini` Claude'u da hazırlamadan 2 döner. `named` kontrolü izinli ajanı da kapsıyor ve §3.1.1 gereği sürdürülecek planı iptal ediyor.
- MEDIUM — src/kommunai/setup.py:310. Bulut ajanlarının son denetimi biterken kullanıcı aynı izin listesini `agents allow --require-local` ile kaydederse izin ve VERIFIED korunur (core.py:1116-1133). Son sorgu yerellik koşulunu okumadığı için incelemede reddedilecek ajanlara SETUP_READY der (core.py:2862).
- MEDIUM — src/kommunai/setup.py:133-140. Bir deponun alt klasöründe boş bir `.git` dizini varsa Git üst depoyu bulabilir. `rev-parse --git-dir` başarılı olur. Kök yolu karşılaştırılmadığından setup alt klasöre ayrı proje kurar.
- LOW — skill/SKILL.md:14-17. Yeni projede 2. adım hâlâ önce `init` çalıştırıyor. 5. adımda kullanıcı setup onayını reddetse bile proje dosyaları çoktan oluşturulmuş oluyor.
- LOW — docs/usage.tr.md:37. Yeni projede yalnız yerel model isteyen kullanıcıya önce `agents allow` öneriliyor. Bu komut kurulu veritabanı ister (core.py:1015). İlk kurulumda `init --require-local` kullanılabilir (cli.py:139).
