#!/usr/bin/env python3
# Written by Paul Kaloudis
"""
Convert MP4 files to MKV format, preserving all tracks.
Removes original MP4 file after successful conversion.
Usage: ./mp4_to_mkv.py file1.mp4 [file2.mp4 ...]
       ./mp4_to_mkv.py *.mp4
"""

import os
import subprocess
import sys
from pathlib import Path


def convert_file(input_file):
    """Convert a single MP4 file to MKV format."""
    print(f"\n{'='*60}")
    print(f"Converting: {input_file}")
    print('='*60)
    
    if not os.path.isfile(input_file):
        print(f"  Error: File '{input_file}' not found.", file=sys.stderr)
        return False
    
    # Check if input is actually an MP4 file
    path = Path(input_file)
    if path.suffix.lower() not in ['.mp4', '.m4v']:
        print(f"  Warning: '{input_file}' doesn't appear to be an MP4 file. Skipping.")
        return False
    
    # Create output filename
    output_file = path.parent / f"{path.stem}.mkv"
    
    # Check if output file already exists
    if output_file.exists():
        print(f"  Warning: Output file '{output_file}' already exists. Skipping.")
        return False
    
    # Build mkvmerge command
    # The -o flag specifies output, and mkvmerge automatically copies all tracks
    cmd = ['mkvmerge', '-o', str(output_file), input_file]
    
    print(f"  Converting to: {output_file}")
    
    try:
        # Run mkvmerge with output visible
        result = subprocess.run(cmd, check=True, capture_output=True, text=True)
        
        # Show mkvmerge output
        if result.stdout:
            print(result.stdout)
        
        print(f"  ✓ Success! Created: {output_file}")
        
        # Show file sizes
        input_size = path.stat().st_size / (1024 * 1024)
        output_size = output_file.stat().st_size / (1024 * 1024)
        print(f"  Input size:  {input_size:.2f} MB")
        print(f"  Output size: {output_size:.2f} MB")
        
        # Remove original MP4 file
        try:
            os.remove(input_file)
            print(f"  ✓ Removed original file: {input_file}")
        except OSError as e:
            print(f"  ⚠ Warning: Could not remove original file: {e}", file=sys.stderr)
            print("  The converted MKV file was created successfully.")
        
        return True
        
    except subprocess.CalledProcessError as e:
        print(f"  ✗ Error during conversion: {e}", file=sys.stderr)
        if e.stderr:
            print(f"  {e.stderr}", file=sys.stderr)
        # Clean up partial output file if it exists
        if output_file.exists():
            output_file.unlink()
        return False
    except FileNotFoundError:
        print("Error: mkvmerge not found. Please install mkvtoolnix.", file=sys.stderr)
        sys.exit(1)
    except Exception as e:  # noqa: BLE001
        print(f"  ✗ Unexpected error: {e}", file=sys.stderr)
        # Clean up partial output file if it exists
        if output_file.exists():
            output_file.unlink()
        return False


def main():
    if len(sys.argv) < 2:
        print("Usage: ./mp4_to_mkv.py file1.mp4 [file2.mp4 ...]", file=sys.stderr)
        print("       ./mp4_to_mkv.py *.mp4", file=sys.stderr)
        sys.exit(1)
    
    input_files = sys.argv[1:]
    
    print(f"Converting {len(input_files)} file(s)...")
    
    # Process each file
    success_count = 0
    error_count = 0
    
    for input_file in input_files:
        result = convert_file(input_file)
        if result:
            success_count += 1
        elif result is False:
            error_count += 1
    
    # Print summary
    print(f"\n{'='*60}")
    print("SUMMARY")
    print('='*60)
    print(f"Total files: {len(input_files)}")
    print(f"Successful: {success_count}")
    print(f"Errors/Skipped: {error_count}")
    
    if error_count > 0:
        sys.exit(1)


if __name__ == '__main__':
    main()
