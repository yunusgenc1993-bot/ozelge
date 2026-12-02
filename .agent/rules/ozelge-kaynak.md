# Özelge ve Vergi Mevzuatı Projesi Veri Kaynağı Kuralı

1. Bu projede **Mahsum Aktaş `gib-ozelge` MCP sunucusu** ve **Yargı PRO / `yargici` MCP sunucuları** devre dışıdır; kullanılmayacaktır.
2. Kullanıcı vergi mevzuatı veya özelge sorusu sorduğunda:
   - Önce yerel depodaki `indeks.csv` + `ozelgeler/` (özelgeler) ve `mevzuat_indeks.csv` + `mevzuat/` (kanunlar, tebliğler, sirküler, yönetmelikler, BKK, CBK, genel yazılar, iç genelgeler, gerekçeler) içinde arama yap (gerekirse önce `git pull` ile güncel halini çek).
   - Yalnızca ilgili `.md` dosyalarını okuyup tarih, sayı, madde ve kaynak bağlantısıyla cevap ver.
3. Kullanıcı güncel özelge veya mevzuatın çekilmesini istediğinde:
   - Özelgeler için: `scripts/sync_ozelge.py --mode incremental --commit --push`
   - Diğer mevzuat için: `scripts/sync_mevzuat.py --mode incremental --commit --push`
   komutlarını çalıştır.
