#!/usr/bin/env python3
# Written by Paul Kaloudis
"""
Made by Paul Kaloudis

List MKV files that contain audio tracks with undetermined or missing language.
Usage: ./list_undetermined_audio.py file1.mkv [file2.mkv ...]
       ./list_undetermined_audio.py *.mkv
"""

import sys
import subprocess
import json
import os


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
        print(f"Error reading MKV file '{mkv_file}': {e}", file=sys.stderr)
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
                track_name = props.get('track_name', 'Unnamed')
                codec = props.get('codec_id', 'Unknown codec')
                undetermined_tracks.append({
                    'id': track['id'],
                    'name': track_name,
                    'codec': codec,
                    'language': language or 'not set'
                })
    
    return undetermined_tracks


def check_file(input_file):
    """Check a single MKV file for undetermined audio tracks."""
    if not os.path.isfile(input_file):
        print(f"Warning: File '{input_file}' not found. Skipping.", file=sys.stderr)
        return None
    
    # Get track information
    track_info = get_track_info(input_file)
    if track_info is None:
        return None
    
    # Find undetermined audio tracks
    undetermined_tracks = find_undetermined_audio_tracks(track_info)
    
    if undetermined_tracks:
        return {
            'file': input_file,
            'tracks': undetermined_tracks
        }
    
    return None


def main():
    if len(sys.argv) < 2:
        print("Usage: ./list_undetermined_audio.py file1.mkv [file2.mkv ...]", file=sys.stderr)
        print("       ./list_undetermined_audio.py *.mkv", file=sys.stderr)
        sys.exit(1)
    
    input_files = sys.argv[1:]
    
    print(f"Checking {len(input_files)} file(s) for undetermined audio tracks...\n")
    
    # Check each file
    files_with_undetermined = []
    
    for input_file in input_files:
        result = check_file(input_file)
        if result:
            files_with_undetermined.append(result)
    
    # Display results
    if not files_with_undetermined:
        print("✓ No files found with undetermined audio tracks.")
        print(f"All {len(input_files)} file(s) have properly set audio languages.")
    else:
        print(f"Found {len(files_with_undetermined)} file(s) with undetermined audio tracks:\n")
        print("="*80)
        
        for item in files_with_undetermined:
            print(f"\nFile: {item['file']}")
            print(f"  Undetermined audio tracks: {len(item['tracks'])}")
            for track in item['tracks']:
                print(f"    - Track ID {track['id']}: {track['name']} ({track['codec']}) [language: {track['language']}]")
        
        print("\n" + "="*80)
        print(f"\nSummary:")
        print(f"  Total files checked: {len(input_files)}")
        print(f"  Files with undetermined audio: {len(files_with_undetermined)}")
        print(f"  Files with proper audio language: {len(input_files) - len(files_with_undetermined)}")
        
        # Print simple list of filenames
        print(f"\nFiles with undetermined audio tracks:")
        for item in files_with_undetermined:
            print(f"  {item['file']}")


if __name__ == '__main__':
    main()
