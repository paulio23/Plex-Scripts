#!/usr/bin/env python3
"""
aac_surround_fix.py - find AAC 5.1 / 7.1 tracks in MKV files that have no AAC
stereo track in the same language, and offer to:

  1. add an AAC stereo downmix of that track, and/or
  2. for AAC 5.1: convert the track to E-AC-3 5.1 (replaces it), or
     for AAC 7.1: add an E-AC-3 5.1 track alongside it (original is kept).

Prompts are asked once per MKV file. Requires ffmpeg and ffprobe in PATH.

Usage:
    ./aac_surround_fix.py [--dry-run] [--stereo-bitrate 192k] file1.mkv file2.mkv ...

Notes:
  * ffmpeg's E-AC-3 encoder only supports up to 6 channels (5.1), which is
    why 7.1 tracks get an added 5.1 downmix instead of being converted.
  * The original file is replaced only after ffmpeg finishes successfully.
  * Only tracks that lack a same-language AAC stereo track are touched.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path


def probe_audio(path):
    """Return a list of audio stream dicts (in file order) for the given file."""
    cmd = [
        "ffprobe", "-v", "error",
        "-select_streams", "a",
        "-show_entries",
        "stream=index,codec_name,channels,profile:stream_tags=language,title",
        "-of", "json",
        str(path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip() or "ffprobe failed")
    streams = json.loads(res.stdout).get("streams", [])
    out = []
    for n, s in enumerate(streams):
        tags = s.get("tags", {}) or {}
        out.append({
            "abs_index": s["index"],      # index among all streams
            "audio_index": n,             # index among audio streams (a:N)
            "codec": s.get("codec_name", ""),
            "channels": s.get("channels", 0),
            "lang": (tags.get("language") or "und").lower(),
            "title": tags.get("title", ""),
        })
    return out


def find_candidates(audio):
    """AAC 5.1/7.1 tracks whose language has no AAC stereo track."""
    stereo_langs = {a["lang"] for a in audio
                    if a["codec"] == "aac" and a["channels"] == 2}
    cands = []
    for a in audio:
        if a["codec"] == "aac" and a["channels"] in (6, 8):
            if a["lang"] in stereo_langs:
                continue
            cands.append(a)
    return cands


def ask(question):
    while True:
        try:
            ans = input(f"{question} [y/N] ").strip().lower()
        except EOFError:
            return False
        if ans in ("", "n", "no"):
            return False
        if ans in ("y", "yes"):
            return True
        print("Please answer y or n.")


def layout(ch):
    return {6: "5.1", 8: "7.1"}.get(ch, f"{ch}ch")


def describe(a):
    title = f' "{a["title"]}"' if a["title"] else ""
    return (f'audio #{a["audio_index"]} (stream {a["abs_index"]}): '
            f'AAC {layout(a["channels"])}, lang={a["lang"]}{title}')


def build_command(src, dst, audio, add_stereo, convert, add_eac3, stereo_bitrate):
    n_audio = len(audio)
    cmd = ["ffmpeg", "-hide_banner", "-y", "-i", str(src),
           "-map", "0", "-c", "copy"]

    # Convert AAC 5.1 to E-AC-3 5.1 in place (keeps track order)
    for a in convert:
        n = a["audio_index"]
        cmd += [f"-c:a:{n}", "eac3", f"-b:a:{n}", "640k"]

    # Append new tracks as extra audio streams at the end
    m = n_audio

    # AAC stereo downmixes
    for a in add_stereo:
        cmd += ["-map", f"0:{a['abs_index']}",
                f"-c:a:{m}", "aac",
                f"-b:a:{m}", stereo_bitrate,
                f"-ac:a:{m}", "2",
                f"-metadata:s:a:{m}", f"language={a['lang']}",
                f"-metadata:s:a:{m}", "title=Stereo",
                f"-disposition:a:{m}", "0"]
        m += 1

    # E-AC-3 5.1 tracks added next to the original AAC 7.1 track
    for a in add_eac3:
        cmd += ["-map", f"0:{a['abs_index']}",
                f"-c:a:{m}", "eac3",
                f"-b:a:{m}", "640k",
                f"-ac:a:{m}", "6",
                f"-metadata:s:a:{m}", f"language={a['lang']}",
                f"-metadata:s:a:{m}", "title=E-AC-3 5.1",
                f"-disposition:a:{m}", "0"]
        m += 1

    cmd.append(str(dst))
    return cmd


def process(path, args):
    print(f"\n=== {path}")
    try:
        audio = probe_audio(path)
    except Exception as e:  # noqa: BLE001
        print(f"  Error probing file: {e}")
        return

    cands = find_candidates(audio)
    if not cands:
        print("  Nothing to do (no AAC 5.1/7.1 track without a matching AAC stereo track).")
        return

    print("  AAC surround tracks with no same-language AAC stereo track:")
    for a in cands:
        print(f"    - {describe(a)}")

    add_stereo = []
    convert = []
    add_eac3 = []

    if ask("  Add an AAC stereo track for these?"):
        add_stereo = cands

    cands_51 = [a for a in cands if a["channels"] == 6]
    cands_71 = [a for a in cands if a["channels"] == 8]

    if cands_51:
        print("  E-AC-3 5.1 conversion (replaces the AAC 5.1 track) would apply to:")
        for a in cands_51:
            print(f"    - audio #{a['audio_index']} ({a['lang']})")
        if ask("  Convert these AAC 5.1 tracks to E-AC-3 5.1?"):
            convert = cands_51

    if cands_71:
        print("  An E-AC-3 5.1 track (downmixed; the AAC 7.1 track is kept) could be added for:")
        for a in cands_71:
            print(f"    - audio #{a['audio_index']} ({a['lang']})")
        if ask("  Add an E-AC-3 5.1 track for these AAC 7.1 tracks?"):
            add_eac3 = cands_71

    if not add_stereo and not convert and not add_eac3:
        print("  Skipped.")
        return

    dst = path.with_name(path.stem + ".tmp-aacfix.mkv")
    cmd = build_command(path, dst, audio, add_stereo, convert, add_eac3,
                        args.stereo_bitrate)

    if args.dry_run:
        print("  [dry run] " + " ".join(f'"{c}"' if " " in c else c for c in cmd))
        return

    print("  Running ffmpeg...")
    res = subprocess.run(cmd, check=False)
    if res.returncode != 0:
        print("  ffmpeg failed; original file left untouched.")
        if dst.exists():
            dst.unlink()
        return

    os.replace(dst, path)
    print("  Done. Original replaced.")


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("files", nargs="+", help="MKV files to process")
    p.add_argument("--dry-run", action="store_true",
                   help="show the ffmpeg command instead of running it")
    p.add_argument("--stereo-bitrate", default="192k",
                   help="bitrate for added AAC stereo tracks (default: 192k)")
    args = p.parse_args()

    for tool in ("ffmpeg", "ffprobe"):
        if shutil.which(tool) is None:
            sys.exit(f"{tool} not found in PATH")

    for f in args.files:
        path = Path(f)
        if not path.is_file():
            print(f"\n=== {f}\n  Not a file, skipping.")
            continue
        if path.suffix.lower() != ".mkv":
            print(f"\n=== {f}\n  Not an .mkv, skipping.")
            continue
        process(path, args)


if __name__ == "__main__":
    main()