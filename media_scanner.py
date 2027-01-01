#!/usr/bin/env python3
# Written by Paul Kaloudis
"""
Media Scanner - Find media files with dual audio tracks
Scans Plex, Tautulli, or direct library mounts to identify media with 2+ audio tracks.
Perfect for Unraid Docker setups on a Debian host.
"""

import json
import os
import sys
import urllib.request
from pathlib import Path

# Default config — override via script args or env vars
DEFAULT_CONFIG = {
    "base_url": "",            # Leave empty for direct scanning
    "api_key": "",             # Plex premium API key or Tautulli auth
    "library_id": 1,           # Tautulli library ID (Plex is often 1)
    "library_name": "Movies",  # Used for direct mounts
    "audio_tracks": 2,         # Number of audio tracks to look for
    "output_format": "text",   # "text" or "json"
}


def scan_plex_api(base_url, library_id, audio_tracks):
    """Query Plex API for items with dual audio tracks."""
    results = []
    url = f"{base_url}/library/sections/{library_id}/all?part=1"
    
    try:
        with urllib.request.urlopen(url, timeout=30) as response:
            data = json.loads(response.read().decode())
            
            for section in data.get("MediaContainer", {}).get("Directory", []):
                for item in section.get("items", []):
                    media_type = item.get("mediaType", "movie")
                    title = item.get("title", item.get("grandparentTitle", "Unknown"))
                    audio = item.get("audioTrackCount", item.get("audioTrack", 1))
                    
                    if "audio" in item and isinstance(item["audio"], dict):
                        audio = item["audio"].get("trackCount", item["audio"].get("track", 1))
                    
                    if audio and str(audio) not in ["1", "0", "None", "default", "unknown"]:
                        results.append({
                            "library": f"{base_url.split('/')[2]}",
                            "type": media_type,
                            "title": title,
                            "year": item.get("year"),
                            "audio_tracks": audio,
                            "rating": item.get("rating"),
                            "path": item.get("path", ""),
                        })
                    
            for section in data.get("MediaContainer", {}).get("Directory", []):
                for item in section.get("items", []):
                    if "audio" in item and item.get("mediaType") not in ["director", "series"]:
                        audio_track = item["audio"].get("trackCount") or item["audio"].get("track")
                        if audio_track and str(audio_track) not in ["1", "0"]:
                            results.append({
                                "library": f"{base_url.split('/')[2]}",
                                "type": item.get("mediaType", "movie"),
                                "title": item.get("title"),
                                "audio_tracks": audio_track,
                            })
                    
    except Exception as e:  # noqa: BLE001
        print(f"Plex API error: {e}", file=sys.stderr)
    
    return results


def scan_tautulli_api(base_url, library_id, audio_tracks):
    """Query Tautulli API for movies with dual audio tracks."""
    results = []
    url = f"{base_url}/library/section/{library_id}/all?include_meta=%25true%25&include_parent=%25true%25"
    
    try:
        with urllib.request.urlopen(url, timeout=30) as response:
            data = json.loads(response.read().decode())
            
            for item in data.get("resources", []):
                title = item.get("title", "Unknown")
                meta = item.get("meta", {})
                audio = meta.get("audio", meta.get("audios", []))
                
                if audio:
                    if isinstance(audio, list):
                        for a in audio:
                            if len(a) > 1:
                                results.append({
                                    "library": f"{base_url.split('/')[2]}",
                                    "type": item.get("type", "movie"),
                                    "title": title,
                                    "year": meta.get("year"),
                                    "audio_tracks": len(a),
                                    "rating": meta.get("rating"),
                                })
                    else:
                        track_count = len(audio.get("audio", ["track"]))
                        if track_count > 1:
                            results.append({
                                "library": f"{base_url.split('/')[2]}",
                                "type": item.get("type", "movie"),
                                "title": title,
                                "year": meta.get("year"),
                                "audio_tracks": track_count,
                                "rating": meta.get("rating"),
                            })
                        
    except Exception as e:  # noqa: BLE001
        print(f"Tautulli API error: {e}", file=sys.stderr)
    
    return results


def scan_direct_mount(directory, media_path, audio_tracks):
    """Scan a direct NFS/SMB mounted library on your Debian box."""
    results = []
    library = Path(directory) / media_path
    
    if not library.exists():
        print(f"Direct library not found at: {library}", file=sys.stderr)
        return results
    
    extensions = {".mp4", ".mkv", ".avi", ".m4v", ".mov", ".webm"}
    
    for root, dirs, files in os.walk(library):
        for filename in files:
            if any(filename.endswith(ext) for ext in extensions):
                filepath = Path(root) / filename
                rel_path = str(filepath.relative_to(library))
                
                results.append({
                    "library": directory,
                    "path": f"{Path(directory).name}/{rel_path}",
                    "filename": filename,
                    "extension": filename.split(".")[-1] if "." in filename else filename,
                    "size_mb": filepath.stat().st_size / (1024 * 1024) if filepath.exists() else 0,
                })
    
    return results


def run_scan(mode, **kwargs):
    """Orchestrator: Run the appropriate scanner based on mode."""
    results = []
    base_url = kwargs.get("base_url", DEFAULT_CONFIG["base_url"])
    library_id = kwargs.get("library_id", DEFAULT_CONFIG["library_id"])
    
    if mode == "plex-api":
        results = scan_plex_api(base_url, library_id, kwargs.get("audio_tracks", DEFAULT_CONFIG["audio_tracks"]))
    elif mode == "tautulli-api":
        results = scan_tautulli_api(base_url, library_id, kwargs.get("audio_tracks", DEFAULT_CONFIG["audio_tracks"]))
    elif mode == "direct":
        directory = kwargs.get("directory", kwargs.get("base_url", ""))
        results = scan_direct_mount(directory, kwargs.get("media_path", "Movies"), 
                                    kwargs.get("audio_tracks", DEFAULT_CONFIG["audio_tracks"]))
    elif mode == "all":
        plex = scan_plex_api(base_url, library_id, kwargs.get("audio_tracks", DEFAULT_CONFIG["audio_tracks"]))
        tautulli = scan_tautulli_api(base_url, library_id, kwargs.get("audio_tracks", DEFAULT_CONFIG["audio_tracks"]))
        direct = scan_direct_mount(kwargs.get("directory", "."), kwargs.get("media_path", "Movies"), 
                                   kwargs.get("audio_tracks", DEFAULT_CONFIG["audio_tracks"]))
        results = plex + tautulli + direct
    
    return results


def format_output(results, format_type="text"):
    """Format results for display."""
    if not results:
        return "No dual audio tracks found, or check your configuration."
    
    lines = []
    lines.append(f"\nFound {len(results)} media files with dual audio tracks:")
    lines.append("-" * 80)
    
    if format_type == "json":
        lines.append(json.dumps(results, indent=2))
    else:
        for i, item in enumerate(results, 1):
            lines.append(f"\n{i}. {item.get('library', 'Unknown')} - {item.get('type', 'movie')}")
            lines.append(f"   Title: {item.get('title', 'Untitled')}")
            lines.append(f"   Tracks: {item.get('audio_tracks', item.get('filename', 'N/A'))}")
            if "year" in item:
                lines.append(f"   Year:  {item['year']}")
            if "rating" in item:
                lines.append(f"   Rating: {item['rating']}")
            lines.append("-" * 40)
    
    return "\n".join(lines)


def main():
    """CLI entry point."""
    mode = "all"  # Default mode
    
    if len(sys.argv) >= 3:
        mode = sys.argv[1]
        base_url = sys.argv[2] if sys.argv[2] not in ["all", "direct"] else "./"
        
        results = run_scan(mode, base_url=base_url)
        
        output_format = DEFAULT_CONFIG["output_format"]
        if len(sys.argv) >= 5:
            output_format = sys.argv[3]
        
        print(format_output(results, output_format))
    
    return len(results)


if __name__ == "__main__":
    main()

