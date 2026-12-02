#!/usr/bin/env python3
"""GİB Vergi Mevzuatı (özelge dışı tüm türler) doğrudan senkronizasyon aracı.

Yalnızca Python standart kütüphanesi kullanır. Doğrudan gib.gov.tr portalından:
  - 221 vergi kanunu ve tüm maddelerini (mevzuat/kanunlar/)
  - Genel Tebliğler, Sirküler, Yönetmelikler, BKK, CBK, Genel Yazılar,
    İç Genelgeler ve Kanun Gerekçelerini (mevzuat/<tur>/)
çeker, Markdown (.md) olarak kaydeder ve mevzuat_indeks.csv dosyasını günceller.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

API_BASE = "https://gib.gov.tr/api/gibportal/"
BASE_BODY = {"status": 2, "deleted": False, "ktype": 99}
HEADERS_JSON = {
    "Accept": "application/json, text/plain, */*",
    "Accept-Encoding": "gzip",
    "Content-Type": "application/json",
    "Origin": "https://www.gib.gov.tr",
    "Referer": "https://www.gib.gov.tr/",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
}

KANUN_SHORT_NAMES = {
    "193": "GVK",
    "3065": "KDV",
    "5520": "KVK",
    "213": "VUK",
    "4760": "OTV",
    "488": "DAMGA",
    "492": "HARCLAR",
    "7338": "VIVK",
    "197": "MTV",
    "6802": "GIDER-VERGILERI",
    "1319": "EMLAK",
    "2464": "BELEDIYE-GELIRLERI",
    "6183": "AATUHK",
    "3568": "SMMM-YMM",
    "3100": "OKC",
    "210": "DEGERLI-KAGITLAR",
}

MEVZUAT_TYPES: dict[str, dict[str, Any]] = {
    "teblig": {
        "endpoint": "mevzuat/teblig/list",
        "folder": "tebligler",
        "subdir_by_kanun": True,
        "date_field": "resmiGazeteTarih",
        "no_field": "resmiGazeteSayi",
        "label": "Genel Tebliğ",
    },
    "sirkuler": {
        "endpoint": "mevzuat/sirkuler/list",
        "folder": "sirkuler",
        "subdir_by_kanun": True,
        "date_field": "sirkulerTarih",
        "no_field": "sirkulerNo",
        "label": "Sirküler",
    },
    "yonetmelik": {
        "endpoint": "mevzuat/yonetmelikler/list",
        "folder": "yonetmelikler",
        "subdir_by_kanun": False,
        "date_field": "resmiGazeteTarih",
        "no_field": "resmiGazeteSayi",
        "label": "Yönetmelik",
    },
    "bkk": {
        "endpoint": "mevzuat/bkk/list",
        "folder": "bkk",
        "subdir_by_kanun": False,
        "date_field": "resmiGazeteTarih",
        "no_field": "no",
        "label": "Bakanlar Kurulu Kararı",
    },
    "cbk": {
        "endpoint": "mevzuat/cbk/list",
        "folder": "cbk",
        "subdir_by_kanun": False,
        "date_field": "resmiGazeteTarih",
        "no_field": "no",
        "label": "Cumhurbaşkanı Kararı",
    },
    "genel_yazi": {
        "endpoint": "mevzuat/genelYazilar/list",
        "folder": "genel-yazilar",
        "subdir_by_kanun": False,
        "date_field": "tarih",
        "no_field": "sayi",
        "label": "Genel Yazı",
    },
    "ic_genelge": {
        "endpoint": "mevzuat/icGenelge/list",
        "folder": "ic-genelgeler",
        "subdir_by_kanun": False,
        "date_field": "tarih",
        "no_field": "sayi",
        "label": "İç Genelge",
    },
    "gerekce": {
        "endpoint": "mevzuat/gerekce/list",
        "folder": "gerekceler",
        "subdir_by_kanun": False,
        "date_field": None,
        "no_field": None,
        "label": "Kanun Gerekçesi",
    },
}

TR_MAP = str.maketrans({
    "ç": "c", "Ç": "c",
    "ğ": "g", "Ğ": "g",
    "ı": "i", "İ": "i", "I": "i",
    "ö": "o", "Ö": "o",
    "ş": "s", "Ş": "s",
    "ü": "u", "Ü": "u",
})

CSV_FIELDS = [
    "tur",
    "id",
    "tarih",
    "belge_no",
    "kanun_no",
    "kanun",
    "baslik",
    "guncelleme",
    "kaynak",
    "dosya_yolu",
]

_NEWLINE_TAGS = {
    "p", "div", "table", "tr", "li", "ul", "ol", "br",
    "h1", "h2", "h3", "h4", "h5", "h6", "blockquote",
}
_SPACE_TAGS = {"td", "th"}


class _HtmlToText(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._cell_depth = 0

    def _break(self) -> None:
        self.parts.append(" " if self._cell_depth > 0 else "\n")

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag in _SPACE_TAGS:
            self._cell_depth += 1
            self.parts.append(" ")
        elif tag in ("table", "tr"):
            self.parts.append("\n")
        elif tag in _NEWLINE_TAGS:
            self._break()

    def handle_endtag(self, tag: str) -> None:
        if tag in _SPACE_TAGS:
            self._cell_depth = max(0, self._cell_depth - 1)
            self.parts.append(" ")
        elif tag in ("table", "tr"):
            self.parts.append("\n")
        elif tag in _NEWLINE_TAGS:
            self._break()

    def handle_data(self, data: str) -> None:
        self.parts.append(data.replace("\n", " ").replace("\r", " "))


def html_to_text(raw: str | None) -> str:
    if not raw:
        return ""
    parser = _HtmlToText()
    parser.feed(raw)
    parser.close()
    text = "".join(parser.parts).replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = "\n".join(line.strip() for line in text.split("\n"))
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def slugify(text: str, max_len: int = 55) -> str:
    s = (text or "").translate(TR_MAP).lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    if not s:
        return "belge"
    if len(s) > max_len:
        s = s[:max_len].rstrip("-")
    return s or "belge"


def kanun_folder(kanun_no: str, kanun_title: str) -> str:
    kn = (kanun_no or "").strip()
    if kn in KANUN_SHORT_NAMES:
        return KANUN_SHORT_NAMES[kn]
    if kanun_title:
        return slugify(kanun_title, max_len=36).upper()
    if kn:
        return f"KANUN-{slugify(kn, max_len=20).upper()}"
    return "DIGER"


def extract_date(raw_date: Any) -> str:
    if not raw_date:
        return ""
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", str(raw_date).strip())
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    return ""


def yaml_str(val: str) -> str:
    return json.dumps(val, ensure_ascii=False)


def api_request(
    endpoint: str,
    method: str = "POST",
    body: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
    retries: int = 5,
) -> dict[str, Any]:
    url = API_BASE + endpoint
    if params:
        url += "?" + urllib.parse.urlencode(params)
    payload = json.dumps(body).encode("utf-8") if (method == "POST" and body is not None) else None
    headers = dict(HEADERS_JSON)
    if method == "GET":
        headers.pop("Content-Type", None)

    last_err: Exception | None = None
    for attempt in range(1, retries + 1):
        req = urllib.request.Request(url, data=payload, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=45) as resp:
                raw = resp.read()
                if resp.headers.get("Content-Encoding", "").lower() == "gzip":
                    raw = gzip.decompress(raw)
                data = json.loads(raw.decode("utf-8"))
                return data.get("resultContainer") or data
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, json.JSONDecodeError) as exc:
            last_err = exc
            wait = min(30.0, 1.5 * (2 ** (attempt - 1)))
            print(f"[uyarı] {endpoint} deneme={attempt}/{retries} hata={exc} -> {wait:.1f}s bekleniyor", file=sys.stderr, flush=True)
            time.sleep(wait)
    raise RuntimeError(f"İstek başarısız ({endpoint}): {last_err}")


def load_index(index_path: Path) -> dict[tuple[str, str], dict[str, str]]:
    rows: dict[tuple[str, str], dict[str, str]] = {}
    if not index_path.exists():
        return rows
    with index_path.open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            tur = (row.get("tur") or "").strip()
            rid = (row.get("id") or "").strip()
            if tur and rid:
                rows[(tur, rid)] = {k: (row.get(k) or "") for k in CSV_FIELDS}
    return rows


def save_index(index_path: Path, rows: dict[tuple[str, str], dict[str, str]]) -> None:
    ordered = sorted(
        rows.values(),
        key=lambda r: (
            r.get("tur") or "",
            r.get("tarih") or "0000-00-00",
            int(r["id"]) if r["id"].isdigit() else 0,
        ),
        reverse=True,
    )
    tmp_path = index_path.with_suffix(".csv.tmp")
    with tmp_path.open("w", encoding="utf-8", newline="\n") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(ordered)
    tmp_path.replace(index_path)


def run_git(repo_root: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GCM_INTERACTIVE"] = "never"
    return subprocess.run(
        ["git", *args],
        cwd=str(repo_root),
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


def git_commit_and_push(repo_root: Path, message: str, push: bool) -> None:
    st = run_git(repo_root, ["status", "--porcelain", "mevzuat", "mevzuat_indeks.csv"])
    if not st.stdout.strip():
        print("[git] Mevzuatta gönderilecek değişiklik yok.", flush=True)
        return
    add_res = run_git(repo_root, ["add", "mevzuat", "mevzuat_indeks.csv"])
    if add_res.returncode != 0:
        raise RuntimeError(f"git add hatası: {add_res.stderr}")
    com_res = run_git(repo_root, ["commit", "-m", message])
    if com_res.returncode != 0:
        raise RuntimeError(f"git commit hatası: {com_res.stderr or com_res.stdout}")
    print(f"[git] Commit oluşturuldu: {message}", flush=True)
    if push:
        push_res = run_git(repo_root, ["push", "origin", "main"])
        if push_res.returncode != 0:
            raise RuntimeError(f"git push hatası: {push_res.stderr or push_res.stdout}")
        print("[git] GitHub'a push tamamlandı.", flush=True)


def sync_kanunlar(
    repo_root: Path,
    rows: dict[tuple[str, str], dict[str, str]],
    mode: str,
    delay: float,
    limit: int = 0,
) -> int:
    print("[kanunlar] Vergi kanunları listesi çekiliyor...", flush=True)
    res = api_request(
        "mevzuat/kanun/filterList",
        method="POST",
        body={"kanunType": 99},
        params={"page": 0, "size": 1000, "sortFieldName": "priority", "sortType": "ASC"},
    )
    kanunlar = res.get("content") or []
    print(f"[kanunlar] Toplam {len(kanunlar)} kanun bulundu.", flush=True)

    updated_count = 0
    processed = 0
    for k in kanunlar:
        if limit > 0 and processed >= limit:
            break
        kid = str(k.get("id") or "").strip()
        if not kid:
            continue
        kno = str(k.get("kanunNo") or "").strip()
        ktitle = re.sub(r"\s+", " ", str(k.get("title") or "")).strip() or f"Kanun {kid}"
        kupdated = str(k.get("updated_at") or k.get("ts") or "").strip()
        rg_tarih = extract_date(k.get("resmiGazeteTarih"))
        kabul_tarih = extract_date(k.get("kanunKabulTarihi"))
        rg_sayi = str(k.get("resmiGazeteSayi") or "").strip()
        kaynak = f"https://gib.gov.tr/mevzuat/kanun/{kid}"

        existing = rows.get(("kanun", kid))
        if existing:
            ex_path = existing.get("dosya_yolu") or ""
            ex_upd = existing.get("guncelleme") or ""
            if ex_path and (repo_root / ex_path).exists():
                if mode == "incremental" and kupdated and ex_upd == kupdated:
                    continue
                if mode == "full" and ex_upd == kupdated:
                    continue

        # Fetch all articles (paginated if > 2000, though max is ~400)
        maddeler: list[dict[str, Any]] = []
        mpage = 0
        while True:
            mres = api_request(
                "mevzuat/madde/findByKanunId",
                method="GET",
                params={
                    "kanunId": kid,
                    "status": 2,
                    "page": mpage,
                    "size": 1000,
                    "sortFieldName": "priority",
                    "sortType": "ASC",
                },
            )
            batch = mres.get("content") or []
            maddeler.extend(batch)
            total_m = int(mres.get("totalElements") or len(maddeler))
            if not batch or len(maddeler) >= total_m:
                break
            mpage += 1

        prefix = f"{slugify(kno, max_len=16)}_" if kno else ""
        fname = f"{prefix}{kid}_{slugify(ktitle, max_len=55)}.md"
        rel_path = Path("mevzuat") / "kanunlar" / fname
        abs_path = repo_root / rel_path
        abs_path.parent.mkdir(parents=True, exist_ok=True)

        fm = [
            "---",
            'tur: "kanun"',
            f"id: {kid}",
            f"kanun_no: {yaml_str(kno)}",
            f"baslik: {yaml_str(ktitle)}",
            f"kabul_tarihi: {yaml_str(kabul_tarih)}",
            f"resmi_gazete_tarihi: {yaml_str(rg_tarih)}",
            f"resmi_gazete_sayisi: {yaml_str(rg_sayi)}",
            f"madde_sayisi: {len(maddeler)}",
            f"guncelleme: {yaml_str(kupdated)}",
            f"kaynak: {yaml_str(kaynak)}",
            "---",
        ]

        sections = ["\n".join(fm), f"# {kno + ' Sayılı ' if kno else ''}{ktitle}"]
        kdesc = html_to_text(k.get("description"))
        if kdesc:
            sections.append(kdesc)

        for m in maddeler:
            mtitle = html_to_text(m.get("title")) or f"Madde {m.get('id')}"
            mtitle = re.sub(r"\s+", " ", mtitle).strip()
            mdesc = html_to_text(m.get("description"))
            mid = m.get("id")
            sections.append(f"## {mtitle}\n\n<!-- madde_id: {mid} -->\n\n{mdesc}")

        abs_path.write_text("\n\n".join(sections) + "\n", encoding="utf-8", newline="\n")

        rows[("kanun", kid)] = {
            "tur": "kanun",
            "id": kid,
            "tarih": rg_tarih or kabul_tarih,
            "belge_no": kno,
            "kanun_no": kno,
            "kanun": ktitle,
            "baslik": f"{ktitle} ({len(maddeler)} madde)",
            "guncelleme": kupdated,
            "kaynak": kaynak,
            "dosya_yolu": rel_path.as_posix(),
        }
        updated_count += 1
        processed += 1
        if updated_count % 20 == 0 or updated_count <= 3:
            print(f"[kanunlar] {updated_count}/{len(kanunlar)} yazıldı -> {kno or kid} {ktitle[:45]} ({len(maddeler)} madde)", flush=True)

        if delay > 0:
            time.sleep(delay)

    print(f"[kanunlar] Tamamlandı: {updated_count} kanun eklendi/güncellendi.", flush=True)
    return updated_count


def sync_mevzuat_type(
    repo_root: Path,
    rows: dict[tuple[str, str], dict[str, str]],
    tur: str,
    cfg: dict[str, Any],
    mode: str,
    page_size: int,
    delay: float,
    max_pages: int = 0,
    stop_after_empty_pages: int = 2,
) -> int:
    page = 0
    pages_done = 0
    total_pages: int | None = None
    added_total = 0
    empty_streak = 0

    while True:
        if max_pages > 0 and pages_done >= max_pages:
            break
        if total_pages is not None and page >= total_pages:
            break

        data = api_request(
            cfg["endpoint"],
            method="POST",
            body=BASE_BODY,
            params={"page": page, "size": page_size, "sortFieldName": "id", "sortType": "DESC"},
        )
        if total_pages is None:
            total_pages = int(data.get("totalPages") or 0)
            total_el = int(data.get("totalElements") or 0)
            print(f"[{tur}] Toplam {total_el} kayıt, {total_pages} sayfa", flush=True)

        items = data.get("content") or []
        if not items:
            break

        added_this_page = 0
        for item in items:
            rid = str(item.get("id") or "").strip()
            if not rid:
                continue
            updated = str(item.get("updated_at") or item.get("ts") or "").strip()
            existing = rows.get((tur, rid))
            if existing:
                ex_path = existing.get("dosya_yolu") or ""
                if ex_path and (repo_root / ex_path).exists():
                    if mode == "incremental" and (not updated or existing.get("guncelleme") == updated):
                        continue
                    if mode == "full" and (not updated or existing.get("guncelleme") == updated):
                        continue

            tarih = extract_date(item.get(cfg["date_field"])) if cfg["date_field"] else ""
            belge_no = str(item.get(cfg["no_field"]) or "").strip() if cfg["no_field"] else ""
            kanun_id = str(item.get("kanunId") or "").strip()
            kanun_no = str(item.get("kanunNo") or "").strip()
            kanun_title = str(item.get("kanunTitle") or "").strip()
            baslik = re.sub(r"\s+", " ", str(item.get("title") or "")).strip() or f"{cfg['label']} {rid}"
            kaynak = str(item.get("siteLink") or "").strip()
            if not kaynak and kanun_id:
                kaynak = f"https://gib.gov.tr/mevzuat/kanun/{kanun_id}/{tur}/{rid}"

            file_names = [str(fn).strip() for fn in (item.get("fileNames") or []) if fn]
            icerik = html_to_text(item.get("description"))
            if not icerik:
                icerik = html_to_text(item.get("summary"))

            date_prefix = tarih if tarih else "tarihsiz"
            fname = f"{date_prefix}_{rid}_{slugify(baslik, max_len=55)}.md"
            if cfg["subdir_by_kanun"]:
                rel_path = Path("mevzuat") / cfg["folder"] / kanun_folder(kanun_no, kanun_title) / fname
            else:
                rel_path = Path("mevzuat") / cfg["folder"] / fname
            abs_path = repo_root / rel_path
            abs_path.parent.mkdir(parents=True, exist_ok=True)

            fm = [
                "---",
                f"tur: {yaml_str(tur)}",
                f"tur_adi: {yaml_str(cfg['label'])}",
                f"id: {rid}",
                f"tarih: {yaml_str(tarih)}",
                f"belge_no: {yaml_str(belge_no)}",
                f"kanun_no: {yaml_str(kanun_no)}",
                f"kanun: {yaml_str(kanun_title)}",
                f"kanun_id: {yaml_str(kanun_id)}",
                f"guncelleme: {yaml_str(updated)}",
            ]
            if file_names:
                fm.append("ek_dosyalar:")
                for fn in file_names:
                    fm.append(f"  - {yaml_str(fn)}")
            fm.append(f"kaynak: {yaml_str(kaynak)}")
            fm.append("---")

            body_parts = ["\n".join(fm), f"# {baslik}"]
            if icerik:
                body_parts.append(icerik)
            if file_names:
                ek_lines = ["## Ek Dosyalar (GİB Portalı)"] + [f"- `{fn}`" for fn in file_names]
                body_parts.append("\n".join(ek_lines))

            abs_path.write_text("\n\n".join(body_parts) + "\n", encoding="utf-8", newline="\n")

            rows[(tur, rid)] = {
                "tur": tur,
                "id": rid,
                "tarih": tarih,
                "belge_no": belge_no,
                "kanun_no": kanun_no,
                "kanun": kanun_title,
                "baslik": baslik,
                "guncelleme": updated,
                "kaynak": kaynak,
                "dosya_yolu": rel_path.as_posix(),
            }
            added_this_page += 1
            added_total += 1

        pages_done += 1
        if added_this_page == 0:
            empty_streak += 1
        else:
            empty_streak = 0

        if pages_done % 5 == 0 or added_this_page > 0:
            print(f"[{tur}] sayfa {page + 1}/{total_pages}: +{added_this_page} (tür toplamı: {added_total})", flush=True)

        if mode == "incremental" and empty_streak >= stop_after_empty_pages:
            print(f"[{tur}] Art arda {empty_streak} sayfada yeni kayıt yok, durduruluyor.", flush=True)
            break

        page += 1
        if delay > 0:
            time.sleep(delay)

    print(f"[{tur}] Tamamlandı: {added_total} kayıt eklendi/güncellendi.", flush=True)
    return added_total


def main() -> int:
    parser = argparse.ArgumentParser(description="GİB vergi mevzuatı (özelge dışı tüm türler) senkronizasyon aracı")
    parser.add_argument("--mode", choices=["incremental", "full"], default="incremental")
    parser.add_argument(
        "--types",
        default="all",
        help="Virgülle ayrılmış türler (kanun,teblig,sirkuler,yonetmelik,bkk,cbk,genel_yazi,ic_genelge,gerekce) veya all",
    )
    parser.add_argument("--page-size", type=int, default=50)
    parser.add_argument("--delay", type=float, default=0.30)
    parser.add_argument("--max-pages", type=int, default=0, help="Her liste türü için max sayfa (0=sınırsız)")
    parser.add_argument("--kanun-limit", type=int, default=0, help="Test için kanun limiti (0=sınırsız)")
    parser.add_argument("--push-per-type", action="store_true", help="Her tür tamamlandığında commit+push yap")
    parser.add_argument("--commit", action="store_true")
    parser.add_argument("--push", action="store_true")
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parent.parent
    index_path = repo_root / "mevzuat_indeks.csv"
    rows = load_index(index_path)
    print(f"[başlangıç] Mevcut mevzuat indeksinde {len(rows)} kayıt var. Mod={args.mode}", flush=True)

    all_order = ["kanun", "teblig", "sirkuler", "yonetmelik", "bkk", "cbk", "genel_yazi", "ic_genelge", "gerekce"]
    selected = all_order if args.types.strip().lower() == "all" else [t.strip() for t in args.types.split(",") if t.strip()]

    grand_total = 0
    try:
        for tur in selected:
            if tur == "kanun":
                cnt = sync_kanunlar(repo_root, rows, mode=args.mode, delay=args.delay, limit=args.kanun_limit)
            elif tur in MEVZUAT_TYPES:
                cnt = sync_mevzuat_type(
                    repo_root,
                    rows,
                    tur=tur,
                    cfg=MEVZUAT_TYPES[tur],
                    mode=args.mode,
                    page_size=args.page_size,
                    delay=args.delay,
                    max_pages=args.max_pages,
                )
            else:
                print(f"[uyarı] Bilinmeyen tür atlandı: {tur}", file=sys.stderr)
                continue

            grand_total += cnt
            if cnt > 0:
                save_index(index_path, rows)
                if args.push_per_type:
                    git_commit_and_push(
                        repo_root,
                        f"GİB mevzuat güncellendi: {tur} (+{cnt}, toplam mevzuat {len(rows)})",
                        push=True,
                    )
    finally:
        if grand_total > 0 or not index_path.exists():
            save_index(index_path, rows)
            print(f"[indeks] mevzuat_indeks.csv kaydedildi: {len(rows)} kayıt", flush=True)

    if (args.commit or args.push) and grand_total > 0 and not args.push_per_type:
        git_commit_and_push(
            repo_root,
            f"GİB mevzuat güncellendi (+{grand_total}, toplam mevzuat {len(rows)})",
            push=args.push,
        )

    print(f"[tamamlandı] Yeni/güncel mevzuat: {grand_total} | Toplam mevzuat indeksi: {len(rows)}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
