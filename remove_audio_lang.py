#!/usr/bin/env python3
# Written by Paul Kaloudis, 2026
"""
Remove audio language track(s) from MKV files.

Usage:
    ./remove_audio_lang.py file1.mkv file2.mkv ...

Requires: mkvmerge (from MKVToolNix) in PATH.
Optional: ffprobe (from FFmpeg) in PATH -- enables per-track size display.

The script lists all distinct audio-track languages found in the given
files (with approximate track sizes in MB when ffprobe is available and
MEASURE_TRACK_SIZES is True), lets you pick one or more by number (e.g.
"3" or "1,4,6"), then remuxes every file without the tracks of those
languages (video, subtitles, chapters, attachments are kept untouched —
no re-encoding).
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

# Set to True  -> keep the original as "<name>.mkv.bak" next to the output
# Set to False -> overwrite the original without keeping a backup
KEEP_BACKUP = False

# Measure the size of each audio track with ffprobe before showing the
# language menu. This walks every audio packet in each file, which can be
# very slow on large/long files. Set to False to skip it (sizes are then
# simply not shown; removing tracks works exactly the same).
MEASURE_TRACK_SIZES = False

# ---------------------------------------------------------------------------


def die(msg: str) -> None:
    print(f"Error: {msg}", file=sys.stderr)
    sys.exit(1)


def check_mkvmerge() -> None:
    if shutil.which("mkvmerge") is None:
        die("mkvmerge not found in PATH. Install MKVToolNix "
            "(e.g. 'sudo apt install mkvtoolnix' or 'brew install mkvtoolnix').")


def probe(file: Path) -> dict:
    """Return parsed JSON from mkvmerge -J."""
    result = subprocess.run(
        ["mkvmerge", "-J", str(file)],
        capture_output=True, text=True, check=False,
    )
    if result.returncode != 0:
        die(f"mkvmerge failed to read '{file.name}':\n{result.stderr.strip()}")
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        die(f"could not parse mkvmerge output for '{file.name}'")


def audio_tracks(info: dict) -> list[dict]:
    return [t for t in info.get("tracks", []) if t.get("type") == "audio"]


def subtitle_tracks(info: dict) -> list[dict]:
    return [t for t in info.get("tracks", []) if t.get("type") == "subtitles"]


def track_lang(t: dict) -> str:
    props = t.get("properties", {})
    return props.get("language") or props.get("language_ietf") or "und"


def track_sizes_bytes(file: Path) -> dict[int, int]:
    """
    Approximate per-audio-track size in bytes, keyed by the ordinal
    position of the audio track (matching the order audio_tracks()
    returns them from mkvmerge). Returns {} if ffprobe is unavailable
    or fails; the caller then just omits sizes.
    """
    if shutil.which("ffprobe") is None:
        return {}

    result = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a",
         "-show_entries", "packet=stream_index,size",
         "-of", "csv=p=0", str(file)],
        capture_output=True, text=True, check=False,
    )
    if result.returncode != 0:
        return {}

    totals: dict[int, int] = {}
    for line in result.stdout.splitlines():
        parts = line.strip().split(",")
        if len(parts) != 2:
            continue
        try:
            stream_idx, size = int(parts[0]), int(parts[1])
        except ValueError:
            continue
        totals[stream_idx] = totals.get(stream_idx, 0) + size

    # Map ffprobe audio stream index -> ordinal position among audio tracks.
    return {ordinal: totals[stream_idx]
            for ordinal, stream_idx in enumerate(sorted(totals))}


def fmt_mb(num_bytes: int) -> str:
    return f"{num_bytes / (1024 * 1024):.1f} MB"


def track_label(t: dict, size: int | None) -> str:
    props = t.get("properties", {})
    lang = props.get("language") or props.get("language_ietf") or "und"
    name = props.get("track_name", "")
    codec = t.get("codec", "?")
    tid = t.get("id")
    extra = f" ({name})" if name else ""
    label = f"{lang:<8} track #{tid}: {codec}{extra}"
    if size is not None:
        label += f" [{fmt_mb(size)}]"
    return label


def main() -> None:
    files = [Path(a) for a in sys.argv[1:]]
    if not files:
        die(f"usage: {Path(sys.argv[0]).name} file1.mkv [file2.mkv ...]")

    check_mkvmerge()

    infos = {}
    for f in files:
        if not f.is_file():
            die(f"'{f}' does not exist or is not a file")
        if f.suffix.lower() != ".mkv":
            die(f"'{f.name}' is not an .mkv file")
        infos[f] = probe(f)

    sizes = {f: track_sizes_bytes(f) for f in files} if MEASURE_TRACK_SIZES \
        else {f: {} for f in files}
    have_sizes = MEASURE_TRACK_SIZES and any(bool(sizes[f]) for f in files)

    # Build the list of distinct languages across all files.
    langs = []          # ordered, unique
    for f, info in infos.items():
        for t in audio_tracks(info):
            props = t.get("properties", {})
            lang = props.get("language") or props.get("language_ietf") or "und"
            if lang not in langs:
                langs.append(lang)

    if not langs:
        die("no audio tracks found in the given files")

    print("\nAudio languages found:")
    for i, lang in enumerate(langs, start=1):
        total = 0
        have_all = True
        details = []
        for f, info in infos.items():
            f_sizes = sizes.get(f, {})
            for ord_, t in enumerate(audio_tracks(info)):
                props = t.get("properties", {})
                l = props.get("language") or props.get("language_ietf") or "und"
                if l == lang:
                    size = f_sizes.get(ord_)
                    if size is None:
                        have_all = False
                    else:
                        total += size
                    details.append((f, t, size))
                    break  # just show the first per file
        if not have_sizes:
            hint = "(MEASURE_TRACK_SIZES is False)" if not MEASURE_TRACK_SIZES \
                else "(install ffprobe for track sizes)"
            print(f"  {i}) {lang}  — e.g. {track_label(details[0][1], None)} "
                  f"{hint}")
            continue
        size_note = f"  — total ≈ {fmt_mb(total)}" if (details and have_all) else ""
        print(f"  {i}) {lang}  — e.g. {track_label(details[0][1], details[0][2])}{size_note}")

    raw = input("\nEnter the number(s) of the language(s) to REMOVE "
                "(e.g. 3 or 1,4,6): ").strip()
    try:
        picks = [int(p) for p in raw.replace(" ", "").split(",") if p]
    except ValueError:
        die("that is not a number")
    if not picks:
        die("no language numbers given")
    bad = [p for p in picks if not 1 <= p <= len(langs)]
    if bad:
        die(f"number(s) {', '.join(str(b) for b in bad)} out of range "
            f"(must be 1-{len(langs)})")

    # Ordered, unique list of selected languages.
    targets = list(dict.fromkeys(langs[p - 1] for p in picks))
    targets_desc = ", ".join(f"'{t}'" for t in targets)

    print(f"\nRemoving all {targets_desc} audio tracks...\n")

    for f, info in infos.items():
        f_sizes = sizes.get(f, {})
        matched = [
            (ord_, t)
            for ord_, t in enumerate(audio_tracks(info))
            if (t.get("properties", {}).get("language")
                or t.get("properties", {}).get("language_ietf")
                or "und") in targets
        ]
        tids = [t["id"] for _, t in matched]
        if not tids:
            print(f"{f.name}: no {targets_desc} track, skipping.")
            continue

        if len(tids) == len(audio_tracks(info)):
            print(f"{f.name}: all audio tracks are {targets_desc}, skipping "
                  "(removing them would leave no audio).")
            continue

        # Forced subtitle tracks in the languages being removed -> un-force them.
        unforce = [
            t["id"] for t in subtitle_tracks(info)
            if track_lang(t) in targets
            and t.get("properties", {}).get("forced_track")
        ]


        freed = sum(f_sizes.get(o, 0) for o, _ in matched)
        freed_note = f", freed ≈ {fmt_mb(freed)}" if f_sizes else ""

        # --audio-tracks takes ONE comma-separated list; a single leading '!'
        # negates the whole list. e.g. --audio-tracks '!2,5'
        negations = "!" + ",".join(str(tid) for tid in tids)
        with tempfile.TemporaryDirectory(dir=f.parent) as tmp:
            out = Path(tmp) / (f.stem + ".removed.mkv")
            cmd = [
                "mkvmerge",
                "-o", str(out),
                "--audio-tracks", negations,
            ]
            for sid in unforce:
                cmd += ["--forced-display-flag", f"{sid}:0"]
            cmd.append(str(f))

            r = subprocess.run(cmd, capture_output=True, text=True, check=False)
            if r.returncode not in (0, 1):   # 1 = warnings, still OK
                detail = (r.stdout + "\n" + r.stderr).strip()
                die(f"remux failed for '{f.name}' (exit code {r.returncode}):\n{detail}")

            # Match the original's permissions, and its group if we're allowed to.
            st = f.stat()
            os.chmod(out, 0o666)
            try:
                os.chown(out, -1, st.st_gid)
            except PermissionError:
                pass

            unforce_note = (f", un-forced {len(unforce)} subtitle track(s)"
                            if unforce else "")

            if KEEP_BACKUP:
                backup = f.with_suffix(".mkv.bak")
                shutil.move(str(f), backup)
                shutil.move(str(out), f)
                print(f"{f.name}: removed {len(tids)} audio track(s) "
                      f"({targets_desc})"
                      f"{freed_note}{unforce_note}. (backup kept as {backup.name})")
            else:
                shutil.move(str(out), f)
                print(f"{f.name}: removed {len(tids)} audio track(s) "
                      f"({targets_desc})"
                      f"{freed_note}{unforce_note}. (original overwritten, no backup)")

    print("\nDone.")


if __name__ == "__main__":
    main()
