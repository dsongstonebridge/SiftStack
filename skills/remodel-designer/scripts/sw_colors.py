"""Sherwin-Williams colors: the ONLY paint source for the remodel designer (Jeff, 2026-12-24).

The list comes straight from Sherwin-Williams' own downloads for designers
(sherwin-williams.com > Architects, Specifiers & Designers > Downloadable Color Palettes):

  * the ColorSnap color spreadsheet (color number, name, locator, RGB, hex), and
  * the ColorSnap swatch pictures, one JPG per color, named by color number.

Both are downloaded into a cache folder on first use, never committed: this repo is public, and the files
are Sherwin-Williams'. The cache is <repo>/output/sw_colors/ unless SW_COLORS_DIR says otherwise.

Note: SW last updated these files in 2019-2021 (1,526 colors, SW 0001 to SW 9186). A color SW added
later is not in the list, so the designer cannot pick it; that is on purpose (no made-up colors).

    python sw_colors.py --fetch            # download SW's files (free, about 6 MB)
    python sw_colors.py SW7029             # look one up
    python sw_colors.py --search "gray"    # find by name
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
import zipfile
from pathlib import Path

import requests

SHEET_URL = "https://images.sherwin-williams.com/content_images/SW-XCL-SHERWIN-WILLIAMS-COLORC.zip"
SWATCH_URL = "https://images.sherwin-williams.com/content_images/sw-colorsnap-coll-by-number.zip"
# Sherwin-Williams forwards this to the color's own page (it fills in the color family itself); checked
# 2026-12-24 on neutral, red and blue colors.
PAGE_URL = "https://www.sherwin-williams.com/homeowners/color/find-and-explore-colors/paint-colors-by-family/{slug}"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}

ROOT = Path(__file__).resolve().parents[3]


def cache_dir() -> Path:
    return Path(os.environ.get("SW_COLORS_DIR") or ROOT / "output" / "sw_colors")


def norm(number: str) -> str:
    """'sw 7029', 'SW-7029', '7029' -> 'SW7029'. '' when it is not a color number."""
    m = re.fullmatch(r"\s*(?:SW)?[\s\-]*(\d{1,4})\s*", str(number or ""), re.I)
    return "SW%04d" % int(m.group(1)) if m else ""


def page_link(number: str, name: str) -> str:
    slug = "%s-%s" % (norm(number), re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-"))
    return PAGE_URL.format(slug=slug)


def _get(url: str) -> bytes:
    r = requests.get(url, headers=UA, timeout=120)
    r.raise_for_status()
    return r.content


def fetch() -> dict:
    """Download SW's spreadsheet and swatch pictures into the cache and write colors.json."""
    import openpyxl

    d = cache_dir()
    (d / "swatches").mkdir(parents=True, exist_ok=True)
    colors: dict[str, dict] = {}
    with zipfile.ZipFile(io.BytesIO(_get(SHEET_URL))) as z:
        name = next(n for n in z.namelist() if n.lower().endswith(".xlsx") and "__macosx" not in n.lower())
        wb = openpyxl.load_workbook(io.BytesIO(z.read(name)), read_only=True, data_only=True)
        for ws in wb.worksheets:
            for row in ws.iter_rows(values_only=True):
                if not row or len(row) < 7:
                    continue
                num = norm(str(row[0] or "")) if re.match(r"\s*SW", str(row[0] or ""), re.I) else ""
                hexv = str(row[6] or "").strip().lstrip("#").upper()
                if not num or not row[1] or not re.fullmatch(r"[0-9A-F]{6}", hexv):
                    continue
                cname = str(row[1]).strip()
                loc = str(row[2] or "").strip()
                colors[num] = {"number": num, "name": cname, "locator": "" if loc.upper() == "N/A" else loc,
                               "rgb": [int(row[3]), int(row[4]), int(row[5])], "hex": "#" + hexv,
                               "link": page_link(num, cname)}
    with zipfile.ZipFile(io.BytesIO(_get(SWATCH_URL))) as z:
        for n in z.namelist():
            m = re.search(r"(SW\d{4})(?:\.f)?\.jpe?g$", n, re.I)
            if m and "__macosx" not in n.lower() and m.group(1).upper() in colors:
                (d / "swatches" / (m.group(1).upper() + ".jpg")).write_bytes(z.read(n))
    for c in colors.values():
        c["swatch"] = (d / "swatches" / (c["number"] + ".jpg")).exists()
    (d / "colors.json").write_text(json.dumps(colors, indent=1), encoding="utf-8")
    return colors


_CACHE: dict | None = None


def load() -> dict:
    """Every SW color by number. Raises when the list was never fetched."""
    global _CACHE
    if _CACHE is None:
        f = cache_dir() / "colors.json"
        if not f.exists():
            raise FileNotFoundError("Sherwin-Williams colors not downloaded yet: run sw_colors.py --fetch")
        _CACHE = json.loads(f.read_text(encoding="utf-8"))
    return _CACHE


def lookup(number: str) -> dict | None:
    return load().get(norm(number))


def check(number: str, name: str) -> str:
    """'' when number and name are the same real SW color; otherwise what is wrong, in words."""
    c = lookup(number)
    if not c:
        return "%s is not a Sherwin-Williams color number" % (number or "(blank)")
    if re.sub(r"[^a-z0-9]", "", (name or "").lower()) != re.sub(r"[^a-z0-9]", "", c["name"].lower()):
        return "%s is %s, not %s" % (c["number"], c["name"], name or "(blank)")
    return ""


def swatch_path(number: str) -> Path | None:
    p = cache_dir() / "swatches" / (norm(number) + ".jpg")
    return p if p.exists() else None


def search(text: str) -> list[dict]:
    t = text.lower()
    return [c for c in load().values() if t in c["name"].lower()]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("number", nargs="?")
    ap.add_argument("--fetch", action="store_true")
    ap.add_argument("--search")
    a = ap.parse_args()
    if a.fetch:
        colors = fetch()
        print("%d Sherwin-Williams colors, %d swatch pictures, in %s"
              % (len(colors), sum(c["swatch"] for c in colors.values()), cache_dir()))
    if a.number:
        print(json.dumps(lookup(a.number), indent=1) or "not a Sherwin-Williams color")
    if a.search:
        for c in search(a.search):
            print(c["number"], c["name"], c["hex"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
