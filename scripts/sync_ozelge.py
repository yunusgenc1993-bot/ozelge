#!/usr/bin/env python3
"""GİB Özelge Portalı doğrudan senkronizasyon aracı (yalnızca Python stdlib).

Gelir İdaresi Başkanlığı (gib.gov.tr) mevzuat portalındaki özelgeleri doğrudan
çeker, ozelgeler/<KANUN>/<YIL>/ altına Markdown (.md) olarak kaydeder ve
indeks.csv dosyasını güncel tutar.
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

API_URL = "https://gib.gov.tr/api/gibportal/mevzuat/ozelge/list"
BASE_BODY = {"status": 2, "deleted": False, "ktype": 99}
HEADERS = {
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

TR_MAP = str.maketrans({
    "ç": "c", "Ç": "c",
    "ğ": "g", "Ğ": "g",
    "ı": "i", "İ": "i", "I": "i",
    "ö": "o", "Ö": "o",
    "ş": "s", "Ş": "s",
    "ü": "u", "Ü": "u",
})

CSV_FIELDS = [
    "id",
    "tarih",
    "ozelge_no",
    "kanun_no",
    "kanun",
    "madde",
    "konu",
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
        return "ozelge"
    if len(s) > max_len:
        s = s[:max_len].rstrip("-")
    return s or "ozelge"


def kanun_folder(kanun_no: str, kanun_title: str) -> str:
    kn = (kanun_no or "").strip()
    if kn in KANUN_SHORT_NAMES:
        return KANUN_SHORT_NAMES[kn]
    if kanun_title:
        return slugify(kanun_title, max_len=36).upper()
    if kn:
        return f"KANUN-{slugify(kn, max_len=20).upper()}"
    return "DIGER"


def extract_date(raw_date: str | None) -> tuple[str, str]:
    if not raw_date:
        return ("", "TARIHSIZ")
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", str(raw_date).strip())
    if not m:
        return ("", "TARIHSIZ")
    return (f"{m.group(1)}-{m.group(2)}-{m.group(3)}", m.group(1))


def yaml_str(val: str) -> str:
    return json.dumps(val, ensure_ascii=False)


def fetch_page(page: int, size: int, sort_field: str = "id", sort_type: str = "DESC", retries: int = 5) -> dict[str, Any]:
    params = urllib.parse.urlencode({
        "page": page,
        "size": size,
        "sortFieldName": sort_field,
        "sortType": sort_type,
    })
    url = f"{API_URL}?{params}"
    payload = json.dumps(BASE_BODY).encode("utf-8")

    last_err: Exception | None = None
    for attempt in range(1, retries + 1):
        req = urllib.request.Request(url, data=payload, headers=HEADERS, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read()
                if resp.headers.get("Content-Encoding", "").lower() == "gzip":
                    raw = gzip.decompress(raw)
                data = json.loads(raw.decode("utf-8"))
                return data.get("resultContainer") or data
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, json.JSONDecodeError) as exc:
            last_err = exc
            wait = min(30.0, 1.5 * (2 ** (attempt - 1)))
            print(f"[uyarı] sayfa={page} deneme={attempt}/{retries} hata={exc} -> {wait:.1f}s bekleniyor", file=sys.stderr, flush=True)
            time.sleep(wait)
    raise RuntimeError(f"Sayfa {page} çekilemedi: {last_err}")


def load_index(index_path: Path) -> dict[int, dict[str, str]]:
    rows: dict[int, dict[str, str]] = {}
    if not index_path.exists():
        return rows
    with index_path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            raw_id = (row.get("id") or "").strip()
            if raw_id.isdigit():
                rows[int(raw_id)] = {k: (row.get(k) or "") for k in CSV_FIELDS}
    return rows


def save_index(index_path: Path, rows: dict[int, dict[str, str]]) -> None:
    ordered = sorted(
        rows.values(),
        key=lambda r: (r.get("tarih") or "0000-00-00", int(r["id"]) if r["id"].isdigit() else 0),
        reverse=True,
    )
    tmp_path = index_path.with_suffix(".csv.tmp")
    with tmp_path.open("w", encoding="utf-8", newline="\n") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(ordered)
    tmp_path.replace(index_path)


def write_ozelge(repo_root: Path, item: dict[str, Any]) -> dict[str, str]:
    oid = int(item["id"])
    tarih, yil = extract_date(item.get("ozelgeTarih"))
    ozelge_no = str(item.get("ozelgeNo") or "").strip()
    kanun_id = item.get("kanunId") or ""
    kanun_no = str(item.get("kanunNo") or "").strip()
    kanun_title = str(item.get("kanunTitle") or "").strip()
    baslik = re.sub(r"\s+", " ", str(item.get("title") or "")).strip() or f"Özelge {oid}"
    kaynak = str(item.get("siteLink") or "").strip()
    if not kaynak and kanun_id:
        kaynak = f"https://gib.gov.tr/mevzuat/kanun/{kanun_id}/ozelge/{oid}"

    maddeler: list[str] = []
    for m in item.get("maddeList") or []:
        if isinstance(m, dict):
            mt = re.sub(r"<[^>]+>", " ", str(m.get("title") or ""))
            mt = re.sub(r"\s+", " ", mt).strip()
            if mt:
                maddeler.append(mt)

    folder = kanun_folder(kanun_no, kanun_title)
    slug = slugify(baslik, max_len=55)
    date_prefix = tarih if tarih else "tarihsiz"
    rel_path = Path("ozelgeler") / folder / yil / f"{date_prefix}_{oid}_{slug}.md"
    abs_path = repo_root / rel_path
    abs_path.parent.mkdir(parents=True, exist_ok=True)

    icerik = html_to_text(item.get("description"))
    if not icerik:
        icerik = html_to_text(item.get("summary"))

    fm_lines = [
        "---",
        f"id: {oid}",
        f"tarih: {yaml_str(tarih)}",
        f"ozelge_no: {yaml_str(ozelge_no)}",
        f"kanun_no: {yaml_str(kanun_no)}",
        f"kanun: {yaml_str(kanun_title)}",
        f"kanun_id: {yaml_str(str(kanun_id))}",
    ]
    if maddeler:
        fm_lines.append("ilgili_maddeler:")
        for mt in maddeler:
            fm_lines.append(f"  - {yaml_str(mt)}")
    fm_lines.append(f"kaynak: {yaml_str(kaynak)}")
    fm_lines.append("---")

    content = "\n".join(fm_lines) + f"\n\n# {baslik}\n\n{icerik}\n"
    abs_path.write_text(content, encoding="utf-8", newline="\n")

    madde_ozet = "; ".join(m[:100] for m in maddeler[:3])
    return {
        "id": str(oid),
        "tarih": tarih,
        "ozelge_no": ozelge_no,
        "kanun_no": kanun_no,
        "kanun": kanun_title,
        "madde": madde_ozet,
        "konu": baslik,
        "kaynak": kaynak,
        "dosya_yolu": rel_path.as_posix(),
    }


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
    st = run_git(repo_root, ["status", "--porcelain"])
    if not st.stdout.strip():
        print("[git] Gönderilecek değişiklik yok.", flush=True)
        return
    add_res = run_git(repo_root, ["add", "ozelgeler", "indeks.csv"])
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


def main() -> int:
    parser = argparse.ArgumentParser(description="GİB özelge portalı senkronizasyon aracı")
    parser.add_argument("--mode", choices=["incremental", "full"], default="incremental")
    parser.add_argument("--page-size", type=int, default=50)
    parser.add_argument("--start-page", type=int, default=0)
    parser.add_argument("--max-pages", type=int, default=0, help="0 = sınırsız")
    parser.add_argument("--delay", type=float, default=0.35, help="Sayfalar arası bekleme (sn)")
    parser.add_argument("--stop-after-empty-pages", type=int, default=2, help="incremental modda art arda kaç boş sayfada dursun")
    parser.add_argument("--push-every", type=int, default=0, help="Her N yeni özelgede otomatik commit+push (0=kapalı)")
    parser.add_argument("--commit", action="store_true", help="Bitişte değişiklikleri commit et")
    parser.add_argument("--push", action="store_true", help="Bitişte GitHub'a push et (--commit gerektirir)")
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parent.parent
    index_path = repo_root / "indeks.csv"
    rows = load_index(index_path)
    print(f"[başlangıç] Mevcut indekste {len(rows)} özelge var. Mod={args.mode}", flush=True)

    page = args.start_page
    pages_done = 0
    total_pages: int | None = None
    total_elements: int | None = None
    added_total = 0
    added_since_push = 0
    empty_streak = 0

    try:
        while True:
            if args.max_pages > 0 and pages_done >= args.max_pages:
                break
            if total_pages is not None and page >= total_pages:
                break

            data = fetch_page(page=page, size=args.page_size, sort_field="id", sort_type="DESC")
            if total_pages is None:
                total_pages = int(data.get("totalPages") or 0)
                total_elements = int(data.get("totalElements") or 0)
                print(f"[gib] Toplam {total_elements} özelge, {total_pages} sayfa (sayfa boyutu={args.page_size})", flush=True)

            items = data.get("content") or []
            if not items:
                break

            added_this_page = 0
            for item in items:
                oid = item.get("id")
                if oid is None:
                    continue
                oid_int = int(oid)
                if oid_int in rows:
                    existing_rel = rows[oid_int].get("dosya_yolu") or ""
                    if existing_rel and (repo_root / existing_rel).exists():
                        continue
                row = write_ozelge(repo_root, item)
                rows[oid_int] = row
                added_this_page += 1
                added_total += 1
                added_since_push += 1

            pages_done += 1
            if added_this_page == 0:
                empty_streak += 1
            else:
                empty_streak = 0

            if pages_done % 5 == 0 or added_this_page > 0:
                print(
                    f"[sayfa {page + 1}/{total_pages}] +{added_this_page} yeni (toplam yeni: {added_total}, indeks: {len(rows)})",
                    flush=True,
                )

            if args.push_every > 0 and added_since_push >= args.push_every:
                save_index(index_path, rows)
                git_commit_and_push(
                    repo_root,
                    f"GİB özelge arşivi güncellendi (+{added_since_push}, toplam {len(rows)})",
                    push=True,
                )
                added_since_push = 0

            if args.mode == "incremental" and empty_streak >= args.stop_after_empty_pages:
                print(f"[incremental] Art arda {empty_streak} sayfada yeni özelge bulunmadı, durduruluyor.", flush=True)
                break

            page += 1
            if args.delay > 0:
                time.sleep(args.delay)
    finally:
        if added_total > 0 or not index_path.exists():
            save_index(index_path, rows)
            print(f"[indeks] Kaydedildi: {len(rows)} özelge", flush=True)

    if (args.commit or args.push) and added_since_push > 0:
        git_commit_and_push(
            repo_root,
            f"GİB özelge arşivi güncellendi (+{added_since_push}, toplam {len(rows)})",
            push=args.push,
        )

    print(f"[tamamlandı] Yeni eklenen: {added_total} | Toplam arşiv: {len(rows)}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
