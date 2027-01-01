#!/usr/bin/env python3
"""Flag the original-language audio track(s) in MKV files.

For each MKV file given on the command line:
  1. Read the track list with `mkvmerge -J`.
  2. Show every audio track: language, track name, codec, channels and
     whether it is currently flagged as default / original.
  3. Ask which track(s) are the original language.
  4. Write that back into the file with `mkvpropedit`, using the Matroska
     "original" track header flag (`flag-original`):
       * chosen tracks      -> flag-original=1
       * all other audio    -> flag-original=0
       * chosen tracks also get flag-default=1 and the rest flag-default=0
         (disable with --keep-default)
       * optionally a language code can be forced with --lang
       * optionally the track name can be tagged with --suffix "(Original)"

Requires MKVToolNix >= 56 (mkvmerge + mkvpropedit) on PATH, and optionally
ffprobe (used only to display the current original flag, since mkvmerge's
JSON output does not expose it).

Usage:
    python mark_original_audio.py Show.S01E01.mkv Show.S01E02.mkv
    python mark_original_audio.py --dry-run Season1/*.mkv
    python mark_original_audio.py --keep-default foo.mkv
    python mark_original_audio.py --lang jpn --suffix "(Original)" movie.mkv
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

LANGUAGE_NAMES = {
    "eng": "English", "jpn": "Japanese", "fre": "French", "fra": "French",
    "ger": "German", "deu": "German", "spa": "Spanish", "ita": "Italian",
    "por": "Portuguese", "rus": "Russian", "chi": "Chinese", "zho": "Chinese",
    "kor": "Korean", "ara": "Arabic", "hin": "Hindi", "dut": "Dutch",
    "nld": "Dutch", "swe": "Swedish", "nor": "Norwegian", "dan": "Danish",
    "fin": "Finnish", "pol": "Polish", "cze": "Czech", "ces": "Czech",
    "gre": "Greek", "ell": "Greek", "tur": "Turkish", "heb": "Hebrew",
    "tha": "Thai", "vie": "Vietnamese", "ukr": "Ukrainian", "hun": "Hungarian",
    "rum": "Romanian", "ron": "Romanian", "bul": "Bulgarian", "hrv": "Croatian",
    "srp": "Serbian", "slo": "Slovak", "slk": "Slovak", "slv": "Slovenian",
    "fas": "Persian", "per": "Persian", "ind": "Indonesian", "may": "Malay",
    "msa": "Malay", "tam": "Tamil", "tel": "Telugu", "ben": "Bengali",
    "und": "Undetermined", "mul": "Multiple",
}


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------

def find_tool(name: str) -> str:
    exe = shutil.which(name)
    if not exe:
        sys.exit(
            f"error: {name!r} not found on PATH. "
            "Install MKVToolNix (https://mkvtoolnix.download/) and try again."
        )
    return exe


def lang_label(track: dict) -> str:
    """Human-readable language for a track, falling back to the raw code."""
    for key in (track["language"], (track["language_ietf"] or "")[:3]):
        if key in LANGUAGE_NAMES:
            return LANGUAGE_NAMES[key]
    return track["language_ietf"] or track["language"] or "Unknown"


def has_suffix(name: str, suffix: str) -> bool:
    return bool(name and suffix) and bool(re.search(rf"(?i)\b{re.escape(suffix)}\b", name))


def strip_suffix(name: str, suffix: str) -> str:
    """Remove the marker (and its brackets/separators) from a track name."""
    if not name or not suffix:
        return name or ""
    pattern = rf"(?i)\s*[\(\[\-–—|]?\s*{re.escape(suffix)}\s*[\)\]]?"
    out = re.sub(pattern, " ", name)
    out = re.sub(r"\s{2,}", " ", out).strip(" -–—|()[]")
    return out


def with_suffix(name: str, suffix: str, fallback: str) -> str:
    base = (name or "").strip() or fallback
    if has_suffix(base, suffix):
        return base
    return f"{base} ({suffix})" if suffix else base


def ffprobe_original_flags(path: Path) -> list[bool] | None:
    """Current 'original' disposition per audio stream, or None if unknown."""
    exe = shutil.which("ffprobe")
    if not exe:
        return None
    proc = subprocess.run(
        [exe, "-v", "error", "-print_format", "json", "-show_streams",
         "-select_streams", "a", str(path)],
        capture_output=True, text=True, check=False,
    )
    if proc.returncode != 0:
        return None
    try:
        streams = json.loads(proc.stdout).get("streams", [])
    except json.JSONDecodeError:
        return None
    return [bool(s.get("disposition", {}).get("original", 0)) for s in streams]


def probe(mkvmerge: str, path: Path) -> list[dict]:
    """Return the audio tracks of *path* (with their file-wide track numbers)."""
    proc = subprocess.run(
        [mkvmerge, "-J", str(path)], capture_output=True, text=True, check=False
    )
    # mkvmerge exits 0 (clean) or 1 (warnings); both still print valid JSON
    if proc.returncode not in (0, 1):
        raise RuntimeError(
            f"mkvmerge failed on {path.name} (exit {proc.returncode}): "
            f"{proc.stderr.strip()}"
        )
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"could not parse mkvmerge output for {path.name}: {exc}")

    flags = ffprobe_original_flags(path)

    audio = []
    # mkvpropedit numbers tracks 1..N across the whole file, in file order
    for position, track in enumerate(data.get("tracks", []), start=1):
        if track.get("type") != "audio":
            continue
        props = track.get("properties", {})
        audio.append({
            "track_number": position,
            "codec": track.get("codec", ""),
            "language": props.get("language", "und"),
            "language_ietf": props.get("language_ietf", ""),
            "name": props.get("name", "") or "",
            "default": bool(props.get("default_track", False)),
            "forced": bool(props.get("forced_track", False)),
            "channels": props.get("audio_channels", ""),
            # True / False if ffprobe could tell us, otherwise None
            "original": flags[len(audio)] if flags and len(audio) < len(flags) else None,
        })
    return audio


def print_tracks(path: Path, tracks: list[dict], suffix: str) -> None:
    print(f"\n=== {path.name} ===")
    if not tracks:
        print("  (no audio tracks found)")
        return

    rows = []
    for i, t in enumerate(tracks, start=1):
        lang = f"{t['language']}"
        if t["language_ietf"] and t["language_ietf"] != t["language"]:
            lang += f" ({t['language_ietf']})"
        orig = {True: "yes", False: "", None: "?"}[t["original"]]
        rows.append([
            str(i),
            str(t["track_number"]),
            lang,
            t["name"] or "-",
            t["codec"],
            str(t["channels"] or "-"),
            "yes" if t["default"] else "",
            orig,
            "yes" if has_suffix(t["name"], suffix) else "",
        ])

    header = ["#", "trk", "language", "name", "codec", "ch",
              "default", "original", "name-tag"]
    widths = [len(h) for h in header]
    for row in rows:
        for idx, cell in enumerate(row):
            widths[idx] = max(widths[idx], len(cell))

    def fmt(cells):
        return "  ".join(c.ljust(widths[i]) for i, c in enumerate(cells)).rstrip()

    print("  " + fmt(header))
    print("  " + "  ".join("-" * w for w in widths))
    for row in rows:
        print("  " + fmt(row))


def parse_selection(text: str, count: int) -> set[int]:
    """Parse '1 3', '2-4', 'a' into a set of 1-based display indices."""
    text = text.strip().lower()
    if text == "a":
        return set(range(1, count + 1))
    chosen: set[int] = set()
    for part in re.split(r"[,\s]+", text):
        if not part:
            continue
        if "-" in part:
            lo_s, hi_s = part.split("-", 1)
            if not (lo_s.isdigit() and hi_s.isdigit()):
                raise ValueError(text)
            lo, hi = sorted((int(lo_s), int(hi_s)))
            if lo < 1 or hi > count:
                raise ValueError(text)
            chosen.update(range(lo, hi + 1))
        elif part.isdigit():
            value = int(part)
            if not 1 <= value <= count:
                raise ValueError(text)
            chosen.add(value)
        else:
            raise ValueError(text)
    return chosen


def plan_edits(tracks: list[dict], chosen: set[int], args) -> tuple[list[str], list[str]]:
    """Return (mkvpropedit args, human-readable change lines)."""
    edits: list[str] = []
    lines: list[str] = []

    for i, t in enumerate(tracks, start=1):
        num = t["track_number"]
        want = i in chosen
        bits: list[str] = []

        # --- the original-language flag ---
        if want and t["original"] is not True:
            edits += ["--edit", f"track:{num}", "--set", "flag-original=1"]
            bits.append("flag-original -> 1")
        elif not want and t["original"] is not False:
            edits += ["--edit", f"track:{num}", "--set", "flag-original=0"]
            bits.append("flag-original -> 0")

        # --- optional track-name tag ---
        if args.suffix:
            marked = has_suffix(t["name"], args.suffix)
            if want and not marked:
                new_name = with_suffix(t["name"], args.suffix, lang_label(t))
                edits += ["--edit", f"track:{num}", "--set", f"name={new_name}"]
                bits.append(f'name -> "{new_name}"')
            elif not want and marked:
                stripped = strip_suffix(t["name"], args.suffix)
                if stripped:
                    edits += ["--edit", f"track:{num}", "--set", f"name={stripped}"]
                    bits.append(f'name -> "{stripped}"')
                else:
                    edits += ["--edit", f"track:{num}", "--delete", "name"]
                    bits.append("name -> (removed)")

        # --- optional language override ---
        if want and args.lang and t["language"] != args.lang:
            edits += ["--edit", f"track:{num}", "--set", f"language={args.lang}"]
            bits.append(f"language -> {args.lang}")

        # --- default flag ---
        if not args.keep_default:
            if want and not t["default"]:
                edits += ["--edit", f"track:{num}", "--set", "flag-default=1"]
                bits.append("flag-default -> 1")
            elif not want and t["default"]:
                edits += ["--edit", f"track:{num}", "--set", "flag-default=0"]
                bits.append("flag-default -> 0")

        if bits:
            lines.append(f"    track {num} ({lang_label(t)}): " + "; ".join(bits))

    return edits, lines


# --------------------------------------------------------------------------
# per-file processing
# --------------------------------------------------------------------------

def process_file(mkvmerge: str, mkvpropedit: str, path: Path, args) -> int:
    """Returns 0 on success/skip, 2 on 'quit' request, 1 on failure."""
    try:
        tracks = probe(mkvmerge, path)
    except RuntimeError as exc:
        print(f"\n[error] {path.name}: {exc}", file=sys.stderr)
        return 1

    print_tracks(path, tracks, args.suffix)
    if not tracks:
        return 0

    while True:
        try:
            reply = input(
                "\nWhich audio track(s) are the ORIGINAL language? "
                "[numbers / 2-3 / 'a' all / Enter skip / q quit]: "
            ).strip()
        except EOFError:
            print()
            return 2
        if reply.lower() == "q":
            return 2
        if reply == "":
            print("  skipped (no changes).")
            return 0
        try:
            chosen = parse_selection(reply, len(tracks))
        except ValueError:
            print("  could not parse that — use track numbers like '2' or '2 4', "
                  "a range '2-3', or 'a'.")
            continue
        break

    if not chosen:
        print("  skipped (no changes).")
        return 0

    edits, lines = plan_edits(tracks, chosen, args)
    if not edits:
        print("  nothing to change — metadata already matches.")
        return 0

    print("\n  planned changes:")
    for line in lines:
        print(line)

    cmd = [mkvpropedit, str(path), *edits]
    print("  command:", shlex.join(cmd))

    if args.dry_run:
        print("  (dry run — not applied)")
        return 0

    if not args.yes:
        try:
            confirm = input("\n  Apply these changes? [Y/n]: ").strip().lower()
        except EOFError:
            confirm = "n"
        if confirm not in ("", "y", "yes"):
            print("  skipped.")
            return 0

    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    # mkvpropedit writes its warnings and errors to stdout
    detail = (result.stdout + "\n" + result.stderr).strip()
    # exit 1 means the changes were applied, but with warnings
    if result.returncode not in (0, 1):
        print(f"  [error] mkvpropedit failed (exit {result.returncode}):", file=sys.stderr)
        if detail:
            print("  " + detail, file=sys.stderr)
        return 1

    if result.returncode == 1:
        print("  [warning] mkvpropedit reported warnings:", file=sys.stderr)
        if detail:
            print("  " + detail, file=sys.stderr)
    print("  updated.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "List the audio tracks of MKV files, let you declare which one(s) "
            "are the original language, and write that to the Matroska "
            "'original' track flag with mkvpropedit."
        )
    )
    parser.add_argument("files", nargs="+", type=Path, help="MKV file(s) to process")
    parser.add_argument(
        "--suffix", default=None,
        help='also tag the chosen track name with this marker, e.g. "Original"',
    )
    parser.add_argument(
        "--lang", default=None,
        help="force this ISO 639-2 language code on the chosen track(s), e.g. eng / jpn",
    )
    parser.add_argument(
        "--keep-default", action="store_true",
        help="do not touch the flag-default property",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="print what would be done without modifying any file",
    )
    parser.add_argument(
        "--yes", "-y", action="store_true",
        help="apply changes without asking for confirmation",
    )
    args = parser.parse_args(argv)

    mkvmerge = find_tool("mkvmerge")
    mkvpropedit = find_tool("mkvpropedit")

    missing = [str(p) for p in args.files if not p.is_file()]
    if missing:
        for name in missing:
            print(f"error: no such file: {name}", file=sys.stderr)
        return 1

    failures = 0
    try:
        for path in args.files:
            rc = process_file(mkvmerge, mkvpropedit, path, args)
            if rc == 2:
                print("  stopped.", file=sys.stderr)
                break
            if rc == 1:
                failures += 1
    except KeyboardInterrupt:
        print("\ninterrupted.", file=sys.stderr)
        return 130

    if failures:
        print(f"\n{failures} file(s) failed.", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
