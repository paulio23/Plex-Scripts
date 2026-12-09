#!/usr/bin/env python3
# Written by Paul Kaloudis
"""
mkv_add_eac3.py — For each MKV file passed as an argument:
  - Checks that there is exactly one audio track
  - Checks that it is AAC and surround sound (>2 channels)
  - If so, adds a new E-AC3 (Dolby Digital Plus) audio track with the same channel count
  - Writes output to <original_name>.eac3.mkv

Requirements: ffmpeg and ffprobe must be installed.
  sudo apt install ffmpeg
"""

import sys
import subprocess
import json
import os
import shutil


def probe_audio_tracks(filepath: str) -> list[dict]:
    """Return a list of audio stream dicts from ffprobe."""
    cmd = [
        "ffprobe",
        "-v", "quiet",
        "-print_format", "json",
        "-show_streams",
        "-select_streams", "a",
        filepath,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"ffprobe failed: {result.stderr.strip()}")
    data = json.loads(result.stdout)
    return data.get("streams", [])


def check_tools():
    """Abort early if ffmpeg/ffprobe are not available."""
    for tool in ("ffmpeg", "ffprobe"):
        if shutil.which(tool) is None:
            print(f"Error: '{tool}' not found. Install it with: sudo apt install ffmpeg")
            sys.exit(1)


def process_file(filepath: str) -> None:
    print(f"\n{'='*60}")
    print(f"Processing: {filepath}")

    if not os.path.isfile(filepath):
        print(f"  SKIP — file not found.")
        return

    if not filepath.lower().endswith(".mkv"):
        print(f"  SKIP — not an MKV file.")
        return

    # --- Probe audio tracks ---
    try:
        audio_tracks = probe_audio_tracks(filepath)
    except RuntimeError as e:
        print(f"  ERROR — {e}")
        return

    if len(audio_tracks) != 1:
        print(f"  SKIP — found {len(audio_tracks)} audio track(s); exactly 1 required.")
        return

    track = audio_tracks[0]
    codec = track.get("codec_name", "").lower()
    channels = track.get("channels", 0)
    channel_layout = track.get("channel_layout", "unknown")
    stream_index = track.get("index", 1)  # absolute stream index in file

    print(f"  Audio track : codec={codec}, channels={channels}, layout={channel_layout}")

    if codec != "aac":
        print(f"  SKIP — audio codec is '{codec}', not AAC.")
        return

    if channels <= 2:
        print(f"  SKIP — audio has {channels} channel(s); surround (>2) required.")
        return

    # --- Build output path ---
    base, ext = os.path.splitext(filepath)
    output_path = f"{base}.eac3{ext}"

    if os.path.exists(output_path):
        print(f"  SKIP — output already exists: {output_path}")
        return

    # --- E-AC3 bitrate: higher ceiling than AC3 (no 640k cap) ---
    # E-AC3 is efficient; these bitrates give excellent transparency.
    eac3_bitrate_map = {3: "192k", 4: "256k", 5: "384k", 6: "768k", 8: "1024k"}
    eac3_bitrate = eac3_bitrate_map.get(channels, "768k")

    print(f"  Adding E-AC3 track — {channels}ch @ {eac3_bitrate} → {output_path}")

    # ffmpeg command:
    #   -map 0          — copy all existing streams
    #   -map 0:a:0      — add a second mapping of the first audio stream
    #   -c copy         — copy everything by default
    #   -c:a:1 eac3     — re-encode only the new (second) audio stream as E-AC3
    #   -b:a:1 ...      — set bitrate for the new stream
    #   -ac:a:1 ...     — preserve channel count explicitly
    cmd = [
        "ffmpeg",
        "-i", filepath,
        "-map", "0",            # all existing streams
        "-map", "0:a:0",        # duplicate first audio stream
        "-c", "copy",           # copy everything …
        "-c:a:1", "eac3",       # … except new audio stream → E-AC3
        "-b:a:1", eac3_bitrate,
        "-ac:a:1", str(channels),
        "-metadata:s:a:1", "title=E-AC3 Surround",
        "-metadata:s:a:1", "language=" + track.get("tags", {}).get("language", "und"),
        "-y",                   # overwrite output if somehow it exists
        output_path,
    ]

    result = subprocess.run(cmd, capture_output=True, text=True)

    if result.returncode != 0:
        print(f"  ERROR — ffmpeg failed:\n{result.stderr[-2000:]}")
        # Clean up partial output
        if os.path.exists(output_path):
            os.remove(output_path)
        return

    orig_size = os.path.getsize(filepath) / (1024 ** 2)
    new_size = os.path.getsize(output_path) / (1024 ** 2)
    print(f"  Done!  {orig_size:.1f} MB → {new_size:.1f} MB")
    print(f"  Output: {output_path}")


def main():
    if len(sys.argv) < 2:
        print("Usage: mkv_add_eac3.py <file1.mkv> [file2.mkv ...]")
        sys.exit(1)

    check_tools()

    for filepath in sys.argv[1:]:
        process_file(filepath)

    print(f"\n{'='*60}")
    print("All files processed.")


if __name__ == "__main__":
    main()
