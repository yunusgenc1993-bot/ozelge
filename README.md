# GİB Vergi Mevzuatı ve Özelge Arşivi

Gelir İdaresi Başkanlığı (`gib.gov.tr`) mevzuat portalındaki kamuya açık **tüm vergi mevzuatı ve özelgelerin** Markdown arşivi.

## Klasör Yapısı

```text
ozelge/
├── README.md
├── indeks.csv                         # Tüm özelgelerin (18.434+) hızlı arama indeksi
├── mevzuat_indeks.csv                 # Kanun, tebliğ, sirküler, yönetmelik, BKK, CBK, genel yazı, iç genelge ve gerekçe indeksi
├── scripts/
│   ├── sync_ozelge.py                 # Doğrudan GİB'den özelge çeken bağımsız Python scripti
│   └── sync_mevzuat.py                # Doğrudan GİB'den diğer tüm vergi mevzuatını çeken bağımsız Python scripti
├── .github/workflows/
│   └── sync-ozelge.yml                # Her gün TSİ 09:00'da yeni özelge ve mevzuat güncellemelerini otomatik ekler
├── .agent/rules/
│   └── ozelge-kaynak.md               # Yapay zekâ asistanı için depo kullanım kuralı
├── ozelgeler/
│   └── <KANUN>/<YIL>/*.md
└── mevzuat/
    ├── kanunlar/                      # Tüm vergi kanunları (maddeleriyle birlikte)
    ├── tebligler/<KANUN>/             # Genel Tebliğler
    ├── sirkuler/<KANUN>/              # Sirküler
    ├── yonetmelikler/                 # Yönetmelikler
    ├── bkk/                           # Bakanlar Kurulu Kararları
    ├── cbk/                           # Cumhurbaşkanı Kararları
    ├── genel-yazilar/                 # Genel Yazılar
    ├── ic-genelgeler/                 # İç Genelgeler
    └── gerekceler/                    # Kanun Gerekçeleri
```

## Kullanım

### Sadece yeni/güncellenen kayıtları çekip GitHub'a göndermek
```powershell
uv run python scripts/sync_ozelge.py --mode incremental --commit --push
uv run python scripts/sync_mevzuat.py --mode incremental --commit --push
```

### Tam senkronizasyon (kaldığı yerden devam destekli)
```powershell
uv run python scripts/sync_ozelge.py --mode full --push-every 2000 --commit --push
uv run python scripts/sync_mevzuat.py --mode full --push-per-type
```

> **Not:** Bu projede harici MCP sunucuları (Mahsum Aktaş `gib-ozelge` ve Yargı PRO) devre dışıdır. Tüm veriler doğrudan `gib.gov.tr` üzerinden standart Python kütüphanesi ile alınır.
