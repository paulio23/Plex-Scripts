#!/usr/bin/env python3
"""
Remove an audio language track from MKV files.

Usage:
    ./remove_audio_lang.py file1.mkv file2.mkv ...

Requires: mkvmerge (from MKVToolNix) in PATH.

The script lists all distinct audio-track languages found in the given
files, lets you pick one by number, then remuxes every file without the
tracks of that language (video, subtitles, chapters, attachments are
kept untouched — no re-encoding).
"""

import json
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
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        die(f"mkvmerge failed to read '{file.name}':\n{result.stderr.strip()}")
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        die(f"could not parse mkvmerge output for '{file.name}'")


def audio_tracks(info: dict) -> list[dict]:
    return [t for t in info.get("tracks", []) if t.get("type") == "audio"]


def track_label(t: dict, idx: int) -> str:
    props = t.get("properties", {})
    lang = props.get("language") or props.get("language_ietf") or "und"
    name = props.get("track_name", "")
    codec = t.get("codec", "?")
    tid = t.get("id")
    extra = f" ({name})" if name else ""
    return f"{lang:<8} track #{tid}: {codec}{extra}"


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
        details = []
        for f, info in infos.items():
            for t in audio_tracks(info):
                props = t.get("properties", {})
                l = props.get("language") or props.get("language_ietf") or "und"
                if l == lang:
                    details.append(track_label(t, i))
                    break  # just show the first per file
        print(f"  {i}) {lang}  — e.g. {details[0]}")

    try:
        choice = int(input("\nEnter the number of the language to REMOVE: ").strip())
    except ValueError:
        die("that is not a number")
    if not 1 <= choice <= len(langs):
        die(f"number must be between 1 and {len(langs)}")
    target = langs[choice - 1]

    print(f"\nRemoving all '{target}' audio tracks...\n")

    for f, info in infos.items():
        tids = [
            t["id"]
            for t in audio_tracks(info)
            if (t.get("properties", {}).get("language")
                or t.get("properties", {}).get("language_ietf")
                or "und") == target
        ]
        if not tids:
            print(f"{f.name}: no '{target}' track, skipping.")
            continue

        # --audio-tracks takes ONE comma-separated list; '!' prefixes each
        # track id to exclude it. e.g. --audio-tracks '!2,!5'
        negations = ",".join(f"!{tid}" for tid in tids)
        with tempfile.TemporaryDirectory(dir=f.parent) as tmp:
            out = Path(tmp) / (f.stem + ".removed.mkv")
            cmd = [
                "mkvmerge",
                "-o", str(out),
                "--audio-tracks", negations,
                str(f),
            ]

            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode not in (0, 1):   # 1 = warnings, still OK
                detail = (r.stdout + "\n" + r.stderr).strip()
                die(f"remux failed for '{f.name}' (exit code {r.returncode}):\n{detail}")

            if KEEP_BACKUP:
                backup = f.with_suffix(".mkv.bak")
                shutil.move(str(f), backup)
                shutil.move(str(out), f)
                print(f"{f.name}: removed {len(tids)} '{target}' track(s). "
                      f"(backup kept as {backup.name})")
            else:
                shutil.move(str(out), f)
                print(f"{f.name}: removed {len(tids)} '{target}' track(s). "
                      f"(original overwritten, no backup)")

    print("\nDone.")


if __name__ == "__main__":
    main()
