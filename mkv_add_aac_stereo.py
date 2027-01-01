#!/usr/bin/env python3
# Written by Paul Kaloudis
"""
mkv_add_aac_stereo.py — For each MKV file passed as an argument:
  - Checks that there is exactly one audio track
  - Checks that it is AAC and surround sound (>2 channels)
  - If so, adds a new AAC stereo (2ch) downmix track
  - Writes output to <original_name>.stereo.mkv

Requirements: ffmpeg and ffprobe must be installed.
  sudo apt install ffmpeg
"""

import json
import os
import shutil
import subprocess
import sys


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
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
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
        print("  SKIP — file not found.")
        return

    if not filepath.lower().endswith(".mkv"):
        print("  SKIP — not an MKV file.")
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
    language = track.get("tags", {}).get("language", "und")

    print(f"  Audio track : codec={codec}, channels={channels}, layout={channel_layout}")

    if codec != "aac":
        print(f"  SKIP — audio codec is '{codec}', not AAC.")
        return

    if channels <= 2:
        print(f"  SKIP — audio has {channels} channel(s); surround (>2) required.")
        return

    # --- Build output path ---
    base, ext = os.path.splitext(filepath)
    output_path = f"{base}.stereo{ext}"

    if os.path.exists(output_path):
        print(f"  SKIP — output already exists: {output_path}")
        return

    # 192k is transparent for AAC stereo
    aac_bitrate = "192k"

    print(f"  Adding AAC stereo track — 2ch @ {aac_bitrate} → {output_path}")

    # ffmpeg command:
    #   -map 0          — copy all existing streams
    #   -map 0:a:0      — duplicate first audio stream for downmix
    #   -c copy         — copy everything by default
    #   -c:a:1 aac      — re-encode only the new stream as AAC
    #   -ac:a:1 2       — downmix to stereo
    #   -b:a:1 192k     — target bitrate for the new stream
    #   -filter:a:1     — use the 'pan' filter for a proper Dolby downmix
    #                     (avoids clipping that simple -ac 2 can cause)
    cmd = [
        "ffmpeg",
        "-i", filepath,
        "-map", "0",
        "-map", "0:a:0",
        "-c", "copy",
        "-c:a:1", "aac",
        "-ac:a:1", "2",
        "-b:a:1", aac_bitrate,
        # Dolby-style downmix: centre -3dB, surround -3dB, LFE dropped
        "-filter:a:1",
        "pan=stereo|FL < FL + 0.707*FC + 0.707*BL|FR < FR + 0.707*FC + 0.707*BR",
        "-metadata:s:a:1", "title=AAC Stereo",
        "-metadata:s:a:1", f"language={language}",
        "-y",
        output_path,
    ]

    result = subprocess.run(cmd, capture_output=True, text=True, check=False)

    if result.returncode != 0:
        print(f"  ERROR — ffmpeg failed:\n{result.stderr[-2000:]}")
        if os.path.exists(output_path):
            os.remove(output_path)
        return

    orig_size = os.path.getsize(filepath) / (1024 ** 2)
    new_size = os.path.getsize(output_path) / (1024 ** 2)
    print(f"  Done!  {orig_size:.1f} MB → {new_size:.1f} MB")
    print(f"  Output: {output_path}")


def main():
    if len(sys.argv) < 2:
        print("Usage: mkv_add_aac_stereo.py <file1.mkv> [file2.mkv ...]")
        sys.exit(1)

    check_tools()

    for filepath in sys.argv[1:]:
        process_file(filepath)

    print(f"\n{'='*60}")
    print("All files processed.")


if __name__ == "__main__":
    main()
