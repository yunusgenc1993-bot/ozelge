# Özelge Projesi Veri Kaynağı Kuralı

1. Bu projede **Mahsum Aktaş `gib-ozelge` MCP sunucusu** ve **Yargı PRO / `yargici` MCP sunucuları** devre dışıdır; kullanılmayacaktır.
2. Kullanıcı özelge sorusu sorduğunda veya mevzuat/özelge analizi istediğinde:
   - Önce yerel depodaki `indeks.csv` ve `ozelgeler/` klasöründe arama yap (gerekirse önce `git pull` ile güncel halini çek).
   - Yalnızca ilgili `.md` dosyalarını okuyup tarih, özelge sayısı, kanun ve kaynak bağlantısıyla cevap ver.
3. Kullanıcı güncel özelgelerin çekilmesini istediğinde `scripts/sync_ozelge.py --mode incremental --commit --push` komutunu çalıştır.
