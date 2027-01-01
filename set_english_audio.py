#!/usr/bin/env python3
# Written by Paul Kaloudis
"""
Set audio tracks to English if they have no language set or are undetermined.
Usage: ./set_english_audio.py file1.mkv [file2.mkv ...]
       ./set_english_audio.py *.mkv
"""

import json
import os
import subprocess
import sys
from pathlib import Path


def get_track_info(mkv_file):
    """Get track information from MKV file using mkvmerge."""
    try:
        result = subprocess.run(
            ['mkvmerge', '-J', mkv_file],
            capture_output=True,
            text=True,
            check=True
        )
        return json.loads(result.stdout)
    except subprocess.CalledProcessError as e:
        print(f"Error reading MKV file: {e}", file=sys.stderr)
        return None
    except FileNotFoundError:
        print("Error: mkvmerge not found. Please install mkvtoolnix.", file=sys.stderr)
        sys.exit(1)


def find_undetermined_audio_tracks(track_info):
    """Find all audio tracks with undetermined or missing language."""
    undetermined_tracks = []
    
    for track in track_info.get('tracks', []):
        if track['type'] == 'audio':
            props = track.get('properties', {})
            language = props.get('language', 'und')
            
            # Check for undetermined or missing language
            # 'und' = undetermined, empty string, or missing language field
            if language in ['und', '', None]:
                undetermined_tracks.append(track['id'])
                track_name = props.get('track_name', 'Unnamed')
                codec = props.get('codec_id', 'Unknown codec')
                print(f"  Found undetermined audio track: ID {track['id']} - {track_name} ({codec}) [language: {language or 'not set'}]")
    
    return undetermined_tracks


def process_file(input_file):
    """Process a single MKV file to set audio tracks to English."""
    print(f"\n{'='*60}")
    print(f"Processing: {input_file}")
    print('='*60)
    
    if not os.path.isfile(input_file):
        print(f"  Error: File '{input_file}' not found.", file=sys.stderr)
        return False
    
    # Get track information
    track_info = get_track_info(input_file)
    if track_info is None:
        print(f"  Error: Could not read track info from '{input_file}'", file=sys.stderr)
        return False
    
    # Find undetermined audio tracks
    undetermined_tracks = find_undetermined_audio_tracks(track_info)
    
    if not undetermined_tracks:
        print("  No undetermined audio tracks found. Skipping.")
        return True
    
    # Create temporary output filename
    path = Path(input_file)
    temp_file = path.parent / f"{path.stem}_temp{path.suffix}"
    
    # Build mkvmerge command to set language to English
    cmd = ['mkvmerge', '-o', str(temp_file)]
    
    # Add language setting for each undetermined track
    for track_id in undetermined_tracks:
        cmd.extend(['--language', f'{track_id}:eng'])
    
    cmd.append(input_file)
    
    print(f"  Setting {len(undetermined_tracks)} audio track(s) to English...")
    
    try:
        # Run mkvmerge
        subprocess.run(cmd, check=True)
        
        # If successful, replace original with temp file
        os.replace(temp_file, input_file)
        print("  ✓ Success! Original file replaced")
        return True
        
    except subprocess.CalledProcessError as e:
        print(f"  ✗ Error during mkvmerge operation: {e}", file=sys.stderr)
        # Clean up temp file if it exists
        if temp_file.exists():
            temp_file.unlink()
        return False
    except Exception as e:  # noqa: BLE001
        print(f"  ✗ Error replacing file: {e}", file=sys.stderr)
        # Clean up temp file if it exists
        if temp_file.exists():
            temp_file.unlink()
        return False


def main():
    if len(sys.argv) < 2:
        print("Usage: ./set_english_audio.py file1.mkv [file2.mkv ...]", file=sys.stderr)
        print("       ./set_english_audio.py *.mkv", file=sys.stderr)
        sys.exit(1)
    
    input_files = sys.argv[1:]
    
    print(f"Processing {len(input_files)} file(s)...")
    
    # Process each file
    success_count = 0
    error_count = 0
    
    for input_file in input_files:
        if process_file(input_file):
            success_count += 1
        else:
            error_count += 1
    
    # Print summary
    print(f"\n{'='*60}")
    print("SUMMARY")
    print('='*60)
    print(f"Total files: {len(input_files)}")
    print(f"Successful: {success_count}")
    print(f"Errors: {error_count}")
    
    if error_count > 0:
        sys.exit(1)


if __name__ == '__main__':
    main()
