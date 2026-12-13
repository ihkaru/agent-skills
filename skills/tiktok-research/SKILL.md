---
name: tiktok-research
description: >
  Read-only TikTok account inspection, video listing, and transcript extraction using yt-dlp with zero API keys and zero login required.
  Use when the user asks to check a TikTok account, list videos from a TikTok profile, or extract/read transcripts from TikTok videos.
version: 1.0.0
---

# TikTok Research (`tiktok-research`)

Read-only TikTok account & transcript extraction powered by `/root/.local/bin/yt-dlp` — **0 API keys, 0 login**.

## Capabilities

1. **List videos from a TikTok account**
   ```bash
   /root/.local/bin/yt-dlp --flat-playlist --playlist-end 10 --print "%(id)s | %(title)s | %(webpage_url)s" "https://www.tiktok.com/@USERNAME"
   ```

2. **Extract clean transcript from a TikTok video (JSON or plain text)**
   ```bash
   python3 /root/.agents/skills/tiktok-research/scripts/tiktok_transcript.py "https://www.tiktok.com/@USERNAME/video/VIDEO_ID" --json
   ```

3. **Batch extract transcripts from an account's latest N videos**
   ```bash
   python3 /root/.agents/skills/tiktok-research/scripts/tiktok_transcript.py "https://www.tiktok.com/@USERNAME" --limit 5 --json
   ```

## Notes
- Uses native TikTok VTT subtitles (`ind-ID`, `eng-US`, or any available language) without downloading the video file (`--skip-download`).
- If a video has no native subtitle track, the script reports `has_transcript: false` cleanly.
