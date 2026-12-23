# SnapSave — Lightweight Universal Video, Reel & Song Downloader

A fast, deployment-ready web app for downloading **Instagram Reels**, **Facebook Reels**, **YouTube Videos & Shorts**, **TikTok**, and **320kbps MP3 Songs** from any public link, with built-in **Google AdSense** monetization.

## Highlights

- **Ultra-Lightweight Performance:** Vanilla HTML5/CSS3/ES6 frontend (~7.5 KB gzipped, zero heavy JS framework overhead, zero Cumulative Layout Shift).
- **Universal Media Extraction:** Powered by `yt-dlp` + `FFmpeg` in-process via FastAPI (`1080p/720p/480p/4K MP4` with H.264/AAC faststart muxing + `320kbps/192kbps MP3` & `M4A` audio with embedded metadata).
- **Vertical Reel & Meta Thumbnail Aware:** Accurately classifies vertical `1080×1920` Reels and proxies thumbnails safely so Instagram/Facebook previews never break due to cross-origin headers.
- **Google AdSense Ready:**
  - Server-injected `<meta name="google-adsense-account">` & `adsbygoogle.js` tag when `ADSENSE_CLIENT_ID` is set (passes Google's site verification crawler immediately).
  - Automatic `/ads.txt` and `Mediapartners-Google`-friendly `/robots.txt`.
  - Three zero-CLS responsive ad slots: **Top Banner**, **High-Viewability Conversion Wait Unit**, and **Lazy-Loaded In-Content Unit** (shows clean preview placeholders in development when unconfigured).
- **Production Hardened:** SSRF IP/DNS validation, sliding-window per-IP rate limiting, concurrency semaphore, and automatic background cleanup of temporary files.

---

## Run Locally

### Prerequisites
- Python 3.10+
- `ffmpeg` available on your `PATH`

### Start the Server

```bash
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

Open `http://localhost:8000` in your browser.

---

## Enable Live Google AdSense Ads

1. Sign in to [Google AdSense](https://www.google.com/adsense/) and add your deployed domain.
2. Copy your Publisher ID (`ca-pub-XXXXXXXXXXXXXXXX`) and create up to 3 Responsive Display Ad units.
3. Set these environment variables in `.env` (or your cloud dashboard):

```env
ADSENSE_CLIENT_ID=ca-pub-1234567890123456
ADSENSE_SLOT_TOP_BANNER=1111111111
ADSENSE_SLOT_CONVERSION=2222222222
ADSENSE_SLOT_IN_CONTENT=3333333333
```

Once `ADSENSE_CLIENT_ID` is set:
- `/` automatically renders `<meta name="google-adsense-account" content="ca-pub-...">` and the AdSense script.
- `/ads.txt` automatically publishes `google.com, pub-..., DIRECT, f08c47fec0942fa0`.

---

## Deploy to Production

### Option 1: Render / Railway / Koyeb / Fly.io (Recommended)
Push this folder to a GitHub repository:
- **Render:** Click **New → Blueprint** (uses `render.yaml` automatically) or **New → Web Service → Docker**.
- **Railway:** Click **New Project → Deploy from GitHub repo** (auto-detects `Dockerfile` and `$PORT`).

### Option 2: Any Docker VPS (Ubuntu / Debian)

```bash
docker build -t snapsave .
docker run -d --name snapsave -p 8000:8000 --env-file .env --restart unless-stopped snapsave
```
