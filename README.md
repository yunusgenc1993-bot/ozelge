# Özelge Arşivi

Gelir İdaresi Başkanlığı (`gib.gov.tr`) mevzuat portalındaki kamuya açık özelgelerin (mukteza) Markdown arşivi.

## Klasör Yapısı

```text
ozelge/
├── README.md
├── indeks.csv                         # Tüm özelgelerin hızlı arama indeksi
├── scripts/
│   └── sync_ozelge.py                 # Doğrudan GİB'den özelge çeken bağımsız Python scripti
├── .github/workflows/
│   └── sync-ozelge.yml                # Her gün TSİ 09:00'da yeni özelgeleri otomatik ekler
├── .agent/rules/
│   └── ozelge-kaynak.md               # Yapay zekâ asistanı için depo kullanım kuralı
└── ozelgeler/
    └── <KANUN>/
        └── <YIL>/
            └── YYYY-AA-GG_<id>_<kisa-baslik>.md
```

## Kullanım

### Sadece yeni eklenen özelgeleri çekip GitHub'a göndermek
```powershell
uv run python scripts/sync_ozelge.py --mode incremental --commit --push
```

### Tüm arşivi (18.434+ özelge) kaldığı yerden devam ederek ve her 1.000 özelgede bir push ederek çekmek
```powershell
uv run python scripts/sync_ozelge.py --mode full --push-every 1000 --commit --push
```

> **Not:** Bu projede harici MCP sunucuları (Mahsum Aktaş `gib-ozelge` ve Yargı PRO) devre dışıdır. Tüm veriler doğrudan `gib.gov.tr` üzerinden standart Python kütüphanesi ile alınır.
