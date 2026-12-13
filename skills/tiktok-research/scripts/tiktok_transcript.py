#!/usr/bin/env python3
"""Zero-API-key TikTok video lister & clean VTT transcript extractor using yt-dlp."""

import argparse
import glob
import json
import os
import re
import subprocess
import sys
import tempfile

YTDLP = "/root/.local/bin/yt-dlp"


def clean_vtt(vtt_text: str) -> str:
    """Strip WEBVTT headers, timestamps, and duplicate lines into clean plain text."""
    lines = []
    seen = set()
    for raw in vtt_text.splitlines():
        line = raw.strip()
        if not line or line.startswith("WEBVTT") or "-->" in line or line.isdigit():
            continue
        line = re.sub(r"<[^>]+>", "", line).strip()
        if line and line not in seen:
            seen.add(line)
            lines.append(line)
    return " ".join(lines)


def fetch_account_videos(url: str, limit: int) -> list[dict]:
    """List latest videos from a TikTok profile URL."""
    cmd = [
        YTDLP,
        "--flat-playlist",
        "--playlist-end",
        str(limit),
        "--print",
        "%(id)s\t%(title)s\t%(webpage_url)s",
        url,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    videos = []
    for line in res.stdout.splitlines():
        parts = line.split("\t", 2)
        if len(parts) == 3:
            videos.append({"id": parts[0], "title": parts[1], "url": parts[2]})
    return videos


def fetch_video_transcript(url: str, lang: str) -> dict:
    """Download native VTT subtitles for a single TikTok video and return clean text."""
    with tempfile.TemporaryDirectory() as tmpdir:
        out_tpl = os.path.join(tmpdir, "%(id)s")
        cmd = [
            YTDLP,
            "--write-subs",
            "--sub-lang",
            lang,
            "--skip-download",
            "-o",
            out_tpl,
            url,
        ]
        subprocess.run(cmd, capture_output=True, text=True, check=False)
        vtt_files = glob.glob(os.path.join(tmpdir, "*.vtt"))
        if not vtt_files:
            return {"url": url, "has_transcript": False, "transcript": ""}
        with open(vtt_files[0], "r", encoding="utf-8", errors="replace") as f:
            text = clean_vtt(f.read())
        return {
            "url": url,
            "has_transcript": bool(text),
            "subtitle_file": os.path.basename(vtt_files[0]),
            "transcript": text,
        }


def main() -> int:
    parser = argparse.ArgumentParser(description="Extract TikTok transcripts without API keys.")
    parser.add_argument("url", help="TikTok video URL or @username profile URL")
    parser.add_argument("--limit", type=int, default=5, help="Max videos when given a profile URL")
    parser.add_argument("--lang", default="ind-ID,eng-US,en.*", help="Subtitle language priority")
    parser.add_argument("--json", action="store_true", help="Output JSON")
    args = parser.parse_args()

    is_video = "/video/" in args.url
    if is_video:
        results = [fetch_video_transcript(args.url, args.lang)]
    else:
        videos = fetch_account_videos(args.url, args.limit)
        results = []
        for v in videos:
            item = fetch_video_transcript(v["url"], args.lang)
            item["id"] = v["id"]
            item["title"] = v["title"]
            results.append(item)

    if args.json:
        print(json.dumps({"ok": True, "count": len(results), "items": results}, ensure_ascii=False, indent=2))
    else:
        for item in results:
            print(f"=== {item.get('title', item['url'])} ===")
            print(item["transcript"] if item["has_transcript"] else "(No native transcript)")
            print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
