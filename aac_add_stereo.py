#!/usr/bin/env python3
"""
aac_add_stereo.py - find MKV files whose audio is *only* AAC 5.1 / 7.1 and
offer to add an AAC stereo downmix track for each of those audio tracks.

A file is considered a match when it has at least one audio track and every
audio track is AAC with 6 (5.1) or 8 (7.1) channels. Files that already have
a stereo track, or any non-AAC audio track, are skipped.

The prompt is asked once per MKV file. Requires ffmpeg and ffprobe in PATH.

Usage:
    ./aac_add_stereo.py [--dry-run] [--yes] [--stereo-bitrate 192k] file1.mkv file2.mkv ...

Notes:
  * Everything in the file is stream-copied; only the new stereo track(s) are
    encoded. They are appended at the end, tagged with the source track's
    language, titled "Stereo", and not set as default.
  * The original file is replaced only after ffmpeg finishes successfully.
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
        "stream=index,codec_name,channels:stream_tags=language,title",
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


def only_aac_surround(audio):
    """True if there is audio and every audio track is AAC 5.1 or 7.1."""
    return bool(audio) and all(
        a["codec"] == "aac" and a["channels"] in (6, 8) for a in audio
    )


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


def build_command(src, dst, audio, stereo_bitrate):
    n_audio = len(audio)
    cmd = ["ffmpeg", "-hide_banner", "-y", "-i", str(src),
           "-map", "0", "-c", "copy"]

    for k, a in enumerate(audio):
        m = n_audio + k
        cmd += ["-map", f"0:{a['abs_index']}",
                f"-c:a:{m}", "aac",
                f"-b:a:{m}", stereo_bitrate,
                f"-ac:a:{m}", "2",
                f"-metadata:s:a:{m}", f"language={a['lang']}",
                f"-metadata:s:a:{m}", "title=Stereo",
                f"-disposition:a:{m}", "0"]

    cmd.append(str(dst))
    return cmd


def process(path, args):
    print(f"\n=== {path}")
    try:
        audio = probe_audio(path)
    except Exception as e:  # noqa: BLE001
        print(f"  Error probing file: {e}")
        return

    if not audio:
        print("  No audio tracks, skipping.")
        return
    if not only_aac_surround(audio):
        print("  Skipping (audio is not exclusively AAC 5.1/7.1).")
        return

    print("  Only AAC surround audio found:")
    for a in audio:
        print(f"    - {describe(a)}")

    if not args.yes and not ask("  Add an AAC stereo track for each of these?"):
        print("  Skipped.")
        return

    dst = path.with_name(path.stem + ".tmp-addstereo.mkv")
    cmd = build_command(path, dst, audio, args.stereo_bitrate)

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
    p.add_argument("--yes", "-y", action="store_true",
                   help="don't prompt; add stereo to every matching file")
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
    