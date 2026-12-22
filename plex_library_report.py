#!/usr/bin/env python3
# Written by Paul Kaloudis
"""
Plex library report -> spreadsheet.

Connects to your Plex server, walks every movie and TV library, and writes
one sheet per library with resolution, video/audio codec, audio languages
and subtitle languages for every movie and episode.

Usage:
    export PLEX_TOKEN=your_token_here
    python3 plex_library_report.py --output plex_library_report.xlsx
    python3 plex_library_report.py --host 192.168.1.142 --port 32400 \
        --format ods --output plex_library_report.ods
    python3 plex_library_report.py --format csv --output ./plex_report

Output formats:
    .xlsx  one workbook, one sheet per library (written with the stdlib)
    .ods   one workbook, one sheet per library (written with the stdlib)
    .csv   one CSV file per library inside the output folder

Finding your token: in the Plex web app, open any item > "..." > Get Info >
View XML, then copy the X-Plex-Token value from the URL.

Standard library only; no pip installs needed.
"""

import argparse
import csv
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from xml.sax.saxutils import escape as xml_escape

PAGE_SIZE = 500

MOVIE_HEADER = ["Title", "Year", "Resolution", "Video Codec", "Audio Languages",
                "Audio Codec", "Subtitle Languages", "Container", "File", "Size (GB)"]
EPISODE_HEADER = ["Show", "Season", "Episode", "Title", "Resolution", "Video Codec",
                  "Audio Languages", "Audio Codec", "Subtitle Languages",
                  "Container", "File", "Size (GB)"]


def plex_get(base, token, path, params=None, quiet=False):
    params = dict(params or {})
    url = f"{base}{path}"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "X-Plex-Token": token},
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.load(resp)["MediaContainer"]
    except urllib.error.HTTPError as e:
        if quiet:
            return None
        if e.code == 401:
            sys.exit("Error: Plex rejected the token (401 Unauthorized).")
        sys.exit(f"Error: HTTP {e.code} from {url}")
    except urllib.error.URLError as e:
        if quiet:
            return None
        sys.exit(f"Error: could not reach Plex at {base}: {e.reason}")
    except (ValueError, KeyError):
        if quiet:
            return None
        sys.exit(f"Error: unexpected response from {url}")


def paged(base, token, path, extra=None):
    """Yield the 'Metadata' items from a paged Plex endpoint."""
    start = 0
    while True:
        params = dict(extra or {})
        params["X-Plex-Container-Start"] = start
        params["X-Plex-Container-Size"] = PAGE_SIZE
        mc = plex_get(base, token, path, params)
        items = mc.get("Metadata", [])
        yield from items
        start += len(items)
        total = mc.get("totalSize", mc.get("size", 0))
        if not items or start >= total:
            break


def fmt_resolution(res, height=None):
    r = str(res or "").strip().lower()
    if r == "4k":
        return "4K (2160p)"
    if r == "sd":
        return "SD"
    if r:
        return f"{r}p" if r.isdigit() else r.upper()
    try:
        h = int(height)
    except (TypeError, ValueError):
        return ""
    if h >= 2000:
        return "4K (2160p)"
    return f"{h}p"


def add_stream(info, stream):
    """Fold one Plex stream into the running summary."""
    try:
        stype = int(stream.get("streamType", 0))
    except (TypeError, ValueError):
        return
    codec = str(stream.get("codec") or "").upper()
    lang = str(stream.get("language") or stream.get("languageCode") or "Unknown").strip()

    if stype == 1:  # video
        if not info["video_codec"] and codec:
            info["video_codec"] = codec
        if not info["resolution"]:
            info["resolution"] = fmt_resolution(stream.get("videoResolution"), stream.get("height"))
    elif stype == 2:  # audio
        if lang and lang not in info["audio_langs"]:
            info["audio_langs"].append(lang)
        if codec and codec not in info["audio_codecs"]:
            info["audio_codecs"].append(codec)
    elif stype == 3:  # subtitle
        if codec == "NONE":
            return
        if lang and lang not in info["sub_langs"]:
            info["sub_langs"].append(lang)


def summarise_media(media_list):
    """Collapse a Plex Media list into one row of display values."""
    info = {"resolution": "", "video_codec": "", "container": "", "size_gb": None,
            "audio_langs": [], "audio_codecs": [], "sub_langs": [], "file": ""}
    for media in media_list or []:
        if not info["resolution"]:
            info["resolution"] = fmt_resolution(media.get("videoResolution"), media.get("height"))
        if not info["video_codec"]:
            info["video_codec"] = str(media.get("videoCodec") or "").upper()
        if not info["container"]:
            info["container"] = str(media.get("container") or "").upper()
        media_size = 0
        parts = media.get("Part", []) or []
        for part in parts:
            try:
                size = int(part.get("size") or 0)
            except (TypeError, ValueError):
                size = 0
            if size:
                media_size += size
            if not info["file"]:
                info["file"] = os.path.basename(str(part.get("file") or ""))
            for stream in part.get("Stream", []) or []:
                add_stream(info, stream)
        if media_size:
            info["size_gb"] = (info["size_gb"] or 0) + media_size / (1024 ** 3)
        else:
            try:
                size = int(media.get("size") or 0)
            except (TypeError, ValueError):
                size = 0
            if size:
                info["size_gb"] = (info["size_gb"] or 0) + size / (1024 ** 3)
    return info


def fetch_detail_media(base, token, rating_key):
    """Fetch /library/metadata/<key> to get Media/Part/Stream detail."""
    if not rating_key:
        return []
    mc = plex_get(base, token, f"/library/metadata/{rating_key}", quiet=True)
    if not mc:
        return []
    metadata = mc.get("Metadata") or [{}]
    return metadata[0].get("Media") or []


def to_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return ""


def build_library(base, token, section, workers):
    """Return (header, rows) for one Plex library section, or None if skipped."""
    stype = section.get("type")
    if stype == "movie":
        kind = "movie"
        items = list(paged(base, token, f"/library/sections/{section['key']}/all", {"type": 1}))
    elif stype == "show":
        kind = "episode"
        items = list(paged(base, token, f"/library/sections/{section['key']}/all", {"type": 4}))
    else:
        return None

    print(f"  {section['title']}: {len(items)} {'movies' if kind == 'movie' else 'episodes'}",
          file=sys.stderr)

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        details = list(pool.map(
            lambda it: fetch_detail_media(base, token, it.get("ratingKey")), items))

    rows = []
    for item, detail_media in zip(items, details):
        media = detail_media or item.get("Media") or []
        info = summarise_media(media)
        tail = [info["resolution"], info["video_codec"], ", ".join(info["audio_langs"]),
                ", ".join(info["audio_codecs"]), ", ".join(info["sub_langs"]),
                info["container"], info["file"],
                round(info["size_gb"], 2) if info["size_gb"] else ""]
        if kind == "movie":
            rows.append([item.get("title", ""), to_int(item.get("year"))] + tail)
        else:
            rows.append([
                item.get("grandparentTitle", ""),
                to_int(item.get("parentIndex")),
                to_int(item.get("index")),
                item.get("title", ""),
            ] + tail)

    if kind == "movie":
        rows.sort(key=lambda r: str(r[0]).lower())
        return MOVIE_HEADER, rows

    def ep_key(r):
        return (str(r[0]).lower(),
                r[1] if isinstance(r[1], int) else 0,
                r[2] if isinstance(r[2], int) else 0)

    rows.sort(key=ep_key)
    return EPISODE_HEADER, rows


# --------------------------------------------------------------------------- #
# Spreadsheet writers (stdlib only)
# --------------------------------------------------------------------------- #

def clean_sheet_name(name, used):
    name = re.sub(r"[\[\]:*?/\\]", " ", name or "").strip(" ' ") or "Library"
    name = name[:31]
    base_name = name
    n = 2
    while name.lower() in used:
        suffix = f" ({n})"
        name = base_name[:31 - len(suffix)] + suffix
        n += 1
    used.add(name.lower())
    return name


def col_letter(n):
    letters = ""
    while n:
        n, rem = divmod(n - 1, 26)
        letters = chr(65 + rem) + letters
    return letters


def attr_escape(value):
    return xml_escape(str(value), {'"': "&quot;"})


def column_widths(header, rows):
    widths = []
    for i, title in enumerate(header):
        longest = len(str(title))
        for row in rows:
            if i < len(row):
                longest = max(longest, len(str(row[i])))
        widths.append(min(max(longest + 2, 10), 60))
    return widths


def xlsx_row(row_index, values, header=False):
    style = ' s="1"' if header else ""
    cells = []
    for i, value in enumerate(values, 1):
        ref = f"{col_letter(i)}{row_index}"
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            cells.append(f'<c r="{ref}"{style}><v>{value}</v></c>')
        else:
            text = xml_escape("" if value is None else str(value))
            cells.append(f'<c r="{ref}"{style} t="inlineStr"><is><t xml:space="preserve">{text}</t></is></c>')
    return f'<row r="{row_index}">' + "".join(cells) + "</row>"


STYLES_XML = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
    '<fonts count="2">'
    '<font><sz val="11"/><name val="Calibri"/></font>'
    '<font><b/><sz val="11"/><name val="Calibri"/></font>'
    '</fonts>'
    '<fills count="2">'
    '<fill><patternFill patternType="none"/></fill>'
    '<fill><patternFill patternType="gray125"/></fill>'
    '</fills>'
    '<borders count="1"><border/></borders>'
    '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
    '<cellXfs count="2">'
    '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
    '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/>'
    '</cellXfs>'
    '</styleSheet>'
)


def write_xlsx(path, sheets):
    """Write a minimal, valid .xlsx workbook with one sheet per entry."""
    overrides = "".join(
        f'<Override PartName="/xl/worksheets/sheet{i}.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        for i in range(1, len(sheets) + 1))
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/styles.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        + overrides + '</Types>')
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="xl/workbook.xml"/></Relationships>')

    sheet_tags = []
    rels = []
    for i, (name, _header, _rows) in enumerate(sheets, 1):
        sheet_tags.append(f'<sheet name="{attr_escape(name)}" sheetId="{i}" r:id="rId{i}"/>')
        rels.append(
            f'<Relationship Id="rId{i}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            f'Target="worksheets/sheet{i}.xml"/>')
    rels.append(
        f'<Relationship Id="rId{len(sheets) + 1}" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
        'Target="styles.xml"/>')

    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets>' + "".join(sheet_tags) + '</sheets></workbook>')
    workbook_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(rels) + '</Relationships>')

    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", content_types)
        z.writestr("_rels/.rels", root_rels)
        z.writestr("xl/workbook.xml", workbook_xml)
        z.writestr("xl/_rels/workbook.xml.rels", workbook_rels)
        z.writestr("xl/styles.xml", STYLES_XML)
        for i, (_name, header, rows) in enumerate(sheets, 1):
            widths = column_widths(header, rows)
            cols = "".join(
                f'<col min="{j}" max="{j}" width="{w}" customWidth="1"/>'
                for j, w in enumerate(widths, 1))
            body = [xlsx_row(1, header, header=True)]
            for r, row in enumerate(rows, 2):
                body.append(xlsx_row(r, row))
            sheet_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                f'<cols>{cols}</cols><sheetData>' + "".join(body) + '</sheetData></worksheet>')
            z.writestr(f"xl/worksheets/sheet{i}.xml", sheet_xml)


def ods_cell(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return (f'<table:table-cell office:value-type="float" office:value="{value}">'
                f'<text:p>{value}</text:p></table:table-cell>')
    text = xml_escape("" if value is None else str(value))
    if not text:
        return "<table:table-cell/>"
    return f'<table:table-cell office:value-type="string"><text:p>{text}</text:p></table:table-cell>'


def write_ods(path, sheets):
    """Write a minimal .ods workbook (Zip container, stored mimetype first)."""
    tables = []
    for name, header, rows in sheets:
        body = ["<table:table-row>" + "".join(ods_cell(v) for v in header) + "</table:table-row>"]
        for row in rows:
            body.append("<table:table-row>" + "".join(ods_cell(v) for v in row) + "</table:table-row>")
        tables.append(
            f'<table:table table:name="{attr_escape(name)}">'
            f'<table:table-column table:number-columns-repeated="{len(header)}"/>'
            + "".join(body) + '</table:table>')

    content_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<office:document-content '
        'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
        'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
        'office:version="1.2"><office:body><office:spreadsheet>'
        + "".join(tables) +
        '</office:spreadsheet></office:body></office:document-content>')
    manifest_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" '
        'manifest:version="1.2">'
        '<manifest:file-entry manifest:full-path="/" '
        'manifest:media-type="application/vnd.oasis.opendocument.spreadsheet"/>'
        '<manifest:file-entry manifest:full-path="content.xml" '
        'manifest:media-type="text/xml"/></manifest:manifest>')

    with zipfile.ZipFile(path, "w") as z:
        info = zipfile.ZipInfo("mimetype")
        info.compress_type = zipfile.ZIP_STORED
        z.writestr(info, "application/vnd.oasis.opendocument.spreadsheet")
        z.writestr("META-INF/manifest.xml", manifest_xml, zipfile.ZIP_DEFLATED)
        z.writestr("content.xml", content_xml, zipfile.ZIP_DEFLATED)


def write_csv_dir(directory, sheets):
    os.makedirs(directory, exist_ok=True)
    written = []
    for name, header, rows in sheets:
        fname = re.sub(r'[\\/:*?"<>|]', " ", name).strip() or "Library"
        path = os.path.join(directory, f"{fname}.csv")
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(header)
            w.writerows(rows)
        written.append(path)
    return written


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #

def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default="192.168.1.142")
    ap.add_argument("--port", default=32400, type=int)
    ap.add_argument("--token", default=os.environ.get("PLEX_TOKEN"),
                    help="Plex token (or set PLEX_TOKEN)")
    ap.add_argument("--https", action="store_true", help="use https instead of http")
    ap.add_argument("--format", choices=["xlsx", "ods", "csv"],
                    help="output format (default: from --output extension, else xlsx)")
    ap.add_argument("--output", default="plex_library_report.xlsx",
                    help="output file (.xlsx/.ods) or folder (csv)")
    ap.add_argument("--workers", type=int, default=8,
                    help="parallel metadata requests (default 8)")
    ap.add_argument("--library", action="append", metavar="NAME",
                    help="only export this library title (repeatable)")
    args = ap.parse_args()

    if not args.token:
        sys.exit("Error: provide a Plex token via --token or the PLEX_TOKEN env var.")

    fmt = args.format
    if not fmt:
        ext = os.path.splitext(args.output)[1].lower()
        fmt = {'.xlsx': "xlsx", '.ods': "ods", '.csv': "csv"}.get(ext, "xlsx")

    base = f"{'https' if args.https else 'http'}://{args.host}:{args.port}"

    sections = plex_get(base, args.token, "/library/sections").get("Directory", [])
    if not sections:
        sys.exit("No libraries found on this server.")

    wanted = {n.lower() for n in (args.library or [])}
    used_names = set()
    sheets = []

    for section in sections:
        title = section.get("title", f"Library {section.get('key')}")
        if wanted and title.lower() not in wanted:
            continue
        print(f"Scanning library: {title}", file=sys.stderr)
        result = build_library(base, args.token, section, args.workers)
        if result is None:
            print(f"  Skipping '{title}' (type '{section.get('type')}': not a movie or TV library)",
                  file=sys.stderr)
            continue
        header, rows = result
        sheets.append((clean_sheet_name(title, used_names), header, rows))

    if not sheets:
        sys.exit("Nothing to export (no matching movie/TV libraries).")

    if fmt == "csv":
        outdir = args.output
        if outdir.lower().endswith(".csv"):
            outdir = outdir[:-4] or "plex_report"
        paths = write_csv_dir(outdir, sheets)
        for p in paths:
            print(f"Wrote {p}", file=sys.stderr)
    elif fmt == "ods":
        write_ods(args.output, sheets)
        print(f"Wrote {args.output}", file=sys.stderr)
    else:
        write_xlsx(args.output, sheets)
        print(f"Wrote {args.output}", file=sys.stderr)

    print(f"\n{len(sheets)} library sheet(s):")
    for name, _header, rows in sheets:
        print(f"  {name}: {len(rows)} rows")


if __name__ == "__main__":
    main()
