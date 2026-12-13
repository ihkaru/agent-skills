---
name: threads-search
description: >
  Read-only Meta Threads (threads.com / threads.net) research tool without login,
  API key, or proxy. Use whenever searching Threads posts by keyword or hashtag,
  reading post details and reply/comment trees, browsing user profiles/tabs, or
  sorting results by top, recent, likes, replies, reposts, newest, or oldest.
---

# Threads Search & Comment Reader (`threads-cli`)

Zero-login, zero-API-key, zero-proxy CLI backed by `omkarcloud/threads-scraper` (using `curl_cffi` TLS impersonation against public `threads.com` GraphQL & SSR payloads).

## Quick Commands

All commands automatically emit clean JSON when piped (`--json` or `--compact` to force JSON on TTY; `--text` for human-readable summaries).

```bash
# Search public posts (top / recent / both) and sort
threads-cli search "AI agent" --surface top --sort likes --limit 10 --json
threads-cli search "AI agent" --surface recent --sort newest --json
threads-cli search "AI agent" --surface both --sort replies --limit 15 --json

# Read a post and its replies/comments, sorted by likes / replies / newest / oldest
threads-cli replies "https://www.threads.com/@user/post/CODE" --sort likes --limit 20 --json
threads-cli replies CODE --sort newest --json

# Read single post details, parent chain, or related threads
threads-cli post CODE --json
threads-cli parents CODE --json
threads-cli related CODE --json

# Read user profile or tabs (threads / replies / media / reposts) with pagination
threads-cli user @zuck --tab profile --json
threads-cli user @zuck --tab threads --pages 2 --sort likes --limit 10 --json
threads-cli user @zuck --tab replies --json

# Search accounts, hashtags, or logged-out For You feed
threads-cli users "openai" --limit 10 --json
threads-cli tag "#python" --sort likes --json
threads-cli feed --country ID --pages 2 --sort replies --json
```

## Capabilities & Logged-Out Boundaries

- **Search (`search`)**: Fetches Threads' logged-out search surface (`top` returns up to ~20 posts; `recent` returns ~8–15 newest posts; `--surface both` merges & deduplicates both). Client-side `--sort` supports `relevance`, `likes`, `replies`, `reposts`, `quotes`, `shares`, `newest`, `oldest`.
- **Comments/Replies (`replies`)**: Fetches post details, pinned replies, author self-thread, and up to ~30–45 distinct direct replies + reply chains (merged across default, `unreplied_to`, and `recent` sort variants). Supports `--sort default|likes|replies|reposts|quotes|shares|newest|oldest`.
- **Exit codes**: `0` success, `2` bad input/cursor, `3` not found, `4` upstream/rate-limit error, `1` internal error.
- **Read-only**: Never logs in, posts, likes, or replies.
