---
name: file-seeker
description: >-
  Use whenever searching for files, documents, books, academic publications, or torrents on the internet,
  inspecting Libgen/BitTorrent metadata and mirrors, or downloading files headlessly via libtorrent and HTTP stream.
---

# File Seeker Skill (Multi-Source Internet File & Book Discovery)

Equips AI agents with headless, non-interactive discovery, metadata inspection, and downloading of files from the internet (books, documents, PDF, EPUB, datasets, and torrent/magnet links) without requiring a GUI browser.

Combines a modern BitTorrent engine (`libtorrent`) with multi-source book catalog lookup (Libgen) and public non-interactive torrent indexers (Bitsearch & Apibay).

---

## 1. Trigger Conditions

Activate this skill when:
1. **Searching for Files or Books Online**: e.g., finding a book PDF/EPUB, academic paper, ISO, dataset, or torrent.
2. **Downloading Direct URLs or Magnet/Torrent Links**: downloading a magnet URI, local `.torrent` file, or direct HTTP/HTTPS file stream into a destination directory.
3. **Multi-Source Fallback**: locating alternative MD5 hashes or magnet links when a direct download link is dead.

---

## 2. Requirements

- Python 3 (standard library covers `search-book`, `search-torrent`, and `download-http`).
- Optional: `libtorrent` Python bindings (`pip install libtorrent` or OS package) for `download-torrent`.

---

## 3. Standard Operating Procedures (SOP)

Invoke the CLI at `~/.agents/skills/file-seeker/scripts/file_seeker.py` (relative to the skill root: `scripts/file_seeker.py`):

### SOP 1: Search Books & Academic Documents (Libgen Catalog)
```bash
python3 ~/.agents/skills/file-seeker/scripts/file_seeker.py search-book "<book_query>" --limit 5
# JSON output:
python3 ~/.agents/skills/file-seeker/scripts/file_seeker.py search-book "<book_query>" --limit 5 --json
```
Returns title, author, year, publisher, format (PDF/EPUB), size, MD5 hash, and download info URLs.

### SOP 2: Search Torrents & Magnet Links
```bash
python3 ~/.agents/skills/file-seeker/scripts/file_seeker.py search-torrent "<query>" --limit 5
# JSON output:
python3 ~/.agents/skills/file-seeker/scripts/file_seeker.py search-torrent "<query>" --limit 5 --json
```
Returns title, source, info hash, and magnet URI (with tracker).

### SOP 3: Headless Torrent Download (`libtorrent`)
```bash
python3 ~/.agents/skills/file-seeker/scripts/file_seeker.py download-torrent "<magnet_uri_or_torrent_path>" --save-path "downloads" --timeout 120
```

### SOP 4: Direct HTTP/HTTPS Stream Download
```bash
python3 ~/.agents/skills/file-seeker/scripts/file_seeker.py download-http "<direct_url>" --out "downloads/<filename>"
```

---

## 4. Operational Guardrails
1. **Non-Interactive Environment**: Do not invoke interactive TUI torrent clients (such as Textual TUI apps) that block stdin in headless runs. Always use headless `file_seeker.py`.
2. **Large / Long-Running Downloads**: For large files (>50 MB) or transfers exceeding ~10s, run detached in the background and report progress incrementally.
3. **No CAPTCHA Bypass**: Never attempt to bypass or wait out CAPTCHA / Cloudflare Turnstile challenges on file-sharing sites. Use open APIs, direct mirrors, or magnet links instead.
