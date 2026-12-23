import asyncio
import mimetypes
import os
import re
import shutil
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yt_dlp

from app.config import settings

STANDARD_TIERS = [2160, 1440, 1080, 720, 480, 360]
TIER_LABELS = {
    2160: "4K Ultra HD",
    1440: "2K QHD",
    1080: "1080p Full HD",
    720: "720p HD",
    480: "480p Standard",
    360: "360p Data Saver",
}


@dataclass
class PreparedJob:
    token: str
    file_path: Path
    job_dir: Path
    filename: str
    mime_type: str
    size_bytes: int
    created_at: float


class ExtractionError(RuntimeError):
    """User-facing media extraction or conversion error."""


_download_semaphore = asyncio.Semaphore(settings.max_concurrent_downloads)
_ffmpeg_dir: str | None = None
_ffmpeg_exe = shutil.which("ffmpeg")
if _ffmpeg_exe:
    _ffmpeg_dir = str(Path(_ffmpeg_exe).resolve().parent)

_js_runtimes: dict[str, dict[str, str | None]] = {}
for _rt in ("deno", "node"):
    _rt_path = shutil.which(_rt)
    if _rt_path:
        _js_runtimes[_rt] = {"path": _rt_path}


def format_bytes(num_bytes: int | float | None) -> str | None:
    if not num_bytes or num_bytes <= 0:
        return None
    units = ["B", "KB", "MB", "GB"]
    val = float(num_bytes)
    for unit in units:
        if val < 1024.0 or unit == units[-1]:
            return f"{val:.1f} {unit}" if unit != "B" else f"{int(val)} B"
        val /= 1024.0
    return None


def format_duration(seconds: int | float | None) -> str | None:
    if seconds is None or seconds < 0:
        return None
    total = int(round(seconds))
    hrs, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    if hrs > 0:
        return f"{hrs}:{mins:02d}:{secs:02d}"
    return f"{mins}:{secs:02d}"


def sanitize_filename(title: str, ext: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", title or "media")
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ._-")
    if not cleaned:
        cleaned = "media_download"
    cleaned = cleaned[:110].strip()
    return f"{cleaned}.{ext.lstrip('.')}"


def detect_platform(url: str, extractor_key: str = "") -> dict[str, str]:
    haystack = f"{url.lower()} {extractor_key.lower()}"
    if "youtube" in haystack or "youtu.be" in haystack:
        return {"id": "youtube", "label": "YouTube"}
    if "instagram" in haystack:
        return {"id": "instagram", "label": "Instagram"}
    if "facebook" in haystack or "fb.watch" in haystack or "fb.com" in haystack:
        return {"id": "facebook", "label": "Facebook"}
    if "tiktok" in haystack:
        return {"id": "tiktok", "label": "TikTok"}
    if "twitter" in haystack or "x.com" in haystack:
        return {"id": "x", "label": "X / Twitter"}
    if "soundcloud" in haystack:
        return {"id": "soundcloud", "label": "SoundCloud"}
    if "spotify" in haystack:
        return {"id": "spotify", "label": "Spotify"}
    if "reddit" in haystack:
        return {"id": "reddit", "label": "Reddit"}
    if "vimeo" in haystack:
        return {"id": "vimeo", "label": "Vimeo"}
    return {"id": "web", "label": extractor_key.title() if extractor_key else "Web Media"}


def _base_ydl_opts() -> dict[str, Any]:
    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "noplaylist": True,
        "socket_timeout": 20,
        "retries": 2,
        "nocheckcertificate": False,
        "geo_bypass": True,
    }
    if _js_runtimes:
        opts["js_runtimes"] = _js_runtimes
    if _ffmpeg_dir:
        opts["ffmpeg_location"] = _ffmpeg_dir
    if settings.cookies_file and os.path.isfile(settings.cookies_file):
        opts["cookiefile"] = settings.cookies_file
    return opts


def _friendly_error(exc: Exception) -> str:
    msg = str(exc)
    lower = msg.lower()
    if "private video" in lower or "login required" in lower or "sign in" in lower:
        return "This content is private or requires sign-in on the source platform."
    if "not available in your country" in lower or "geo" in lower:
        return "This video is region-restricted by the publisher."
    if "unsupported url" in lower:
        return "Unsupported link. Try pasting a public YouTube, Instagram Reel, Facebook Reel, TikTok, or SoundCloud URL."
    if "drm" in lower:
        return "DRM-protected streams (like Spotify/Netflix) cannot be downloaded."
    if "video unavailable" in lower or "404" in lower:
        return "Media unavailable or deleted. Please double-check the link."
    return "Could not extract media from this link. Ensure the post or video is public."


def _estimate_size(fmt: dict[str, Any], duration: float | None) -> int | None:
    size = fmt.get("filesize") or fmt.get("filesize_approx")
    if size and size > 0:
        return int(size)
    tbr = fmt.get("tbr") or fmt.get("vbr") or fmt.get("abr")
    if tbr and duration and duration > 0:
        return int((float(tbr) * 1000.0 / 8.0) * float(duration))
    return None


def _build_quality_options(info: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    formats = info.get("formats") or []
    duration = info.get("duration")

    best_audio_bytes = 0
    tier_video_bytes: dict[int, int] = {}
    available_short_edges: set[int] = set()
    has_video = False

    for fmt in formats:
        vcodec = fmt.get("vcodec")
        acodec = fmt.get("acodec")
        est = _estimate_size(fmt, duration) or 0

        if acodec and acodec != "none" and (not vcodec or vcodec == "none"):
            best_audio_bytes = max(best_audio_bytes, est)

        if vcodec and vcodec != "none":
            has_video = True
            w = fmt.get("width")
            h = fmt.get("height")
            if w and h:
                short_edge = min(int(w), int(h))
            elif h:
                short_edge = int(h)
            elif w:
                short_edge = int(w)
            else:
                short_edge = 0

            if short_edge > 0:
                matched_tier = None
                for tier in STANDARD_TIERS:
                    if abs(short_edge - tier) <= 80 or (tier == 480 and 460 <= short_edge <= 560):
                        matched_tier = tier
                        break
                if matched_tier is None:
                    for tier in STANDARD_TIERS:
                        if short_edge >= tier:
                            matched_tier = tier
                            break
                if matched_tier:
                    available_short_edges.add(matched_tier)
                    total_est = est + (0 if (acodec and acodec != "none") else best_audio_bytes)
                    tier_video_bytes[matched_tier] = max(tier_video_bytes.get(matched_tier, 0), total_est)

    video_options: list[dict[str, Any]] = []
    sorted_tiers = sorted(available_short_edges, reverse=True)

    for idx, tier in enumerate(sorted_tiers):
        video_options.append(
            {
                "id": str(tier),
                "label": TIER_LABELS.get(tier, f"{tier}p MP4"),
                "badge": "HD" if tier >= 720 else "SD",
                "ext": "MP4",
                "size_estimate": format_bytes(tier_video_bytes.get(tier)),
                "recommended": idx == 0 if tier <= 1080 else (tier == 1080),
            }
        )

    if has_video and not video_options:
        direct_size = _estimate_size(info, duration)
        video_options.append(
            {
                "id": "best",
                "label": "Best Quality Video",
                "badge": "HD",
                "ext": "MP4",
                "size_estimate": format_bytes(direct_size),
                "recommended": True,
            }
        )
    elif video_options and not any(opt["recommended"] for opt in video_options):
        video_options[0]["recommended"] = True

    mp3_320_est = int(duration * (320_000 / 8)) if duration else None
    mp3_192_est = int(duration * (192_000 / 8)) if duration else None
    m4a_est = best_audio_bytes or (int(duration * (128_000 / 8)) if duration else None)

    audio_options = [
        {
            "id": "mp3_320",
            "label": "MP3 • 320 kbps",
            "badge": "HQ Song",
            "ext": "MP3",
            "size_estimate": format_bytes(mp3_320_est),
            "recommended": True,
        },
        {
            "id": "mp3_192",
            "label": "MP3 • 192 kbps",
            "badge": "Compact",
            "ext": "MP3",
            "size_estimate": format_bytes(mp3_192_est),
            "recommended": False,
        },
        {
            "id": "m4a_best",
            "label": "M4A • Original Audio",
            "badge": "Fast",
            "ext": "M4A",
            "size_estimate": format_bytes(m4a_est),
            "recommended": False,
        },
    ]

    return video_options, audio_options


def _extract_info_sync(url: str) -> dict[str, Any]:
    opts = _base_ydl_opts()
    opts["skip_download"] = True
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as exc:
        raise ExtractionError(_friendly_error(exc)) from exc

    if not info:
        raise ExtractionError("No media information found at this URL.")

    if "entries" in info and info["entries"]:
        entries = [e for e in info["entries"] if e]
        if not entries:
            raise ExtractionError("No playable items found in this post.")
        info = entries[0]

    duration = info.get("duration")
    if duration and duration > settings.max_duration_seconds:
        max_hrs = settings.max_duration_seconds // 3600
        raise ExtractionError(f"Media exceeds maximum allowed length ({max_hrs} hours).")

    platform = detect_platform(url, info.get("extractor_key") or info.get("extractor") or "")
    video_options, audio_options = _build_quality_options(info)

    thumbnail = info.get("thumbnail")
    if not thumbnail and info.get("thumbnails"):
        thumbs = [t.get("url") for t in info["thumbnails"] if t.get("url")]
        if thumbs:
            thumbnail = thumbs[-1]

    return {
        "title": info.get("title") or "Untitled Media",
        "uploader": info.get("uploader") or info.get("channel") or info.get("artist") or platform["label"],
        "duration": duration,
        "duration_text": format_duration(duration),
        "thumbnail": thumbnail,
        "platform": platform,
        "is_audio_only": len(video_options) == 0,
        "video_options": video_options,
        "audio_options": audio_options,
    }


async def extract_media_info(url: str) -> dict[str, Any]:
    return await asyncio.to_thread(_extract_info_sync, url)


def _download_media_sync(url: str, mode: str, quality: str, job_dir: Path) -> PreparedJob:
    if not _ffmpeg_exe:
        raise ExtractionError("FFmpeg is required on the server for high-quality MP4/MP3 merging.")

    token = uuid.uuid4().hex
    outtmpl = str(job_dir / "output.%(ext)s")
    opts = _base_ydl_opts()
    opts["outtmpl"] = outtmpl
    opts["max_filesize"] = 1500 * 1024 * 1024  # 1.5 GB safety guard

    if mode == "audio":
        opts["format"] = "bestaudio[ext=m4a]/bestaudio/best" if quality == "m4a_best" else "bestaudio/best"
        codec = "m4a" if quality == "m4a_best" else "mp3"
        bitrate = "0" if quality == "m4a_best" else ("192" if quality == "mp3_192" else "320")
        opts["postprocessors"] = [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": codec,
                "preferredquality": bitrate,
            },
            {"key": "FFmpegMetadata", "add_metadata": True},
        ]
        target_ext = codec
    else:
        opts["format"] = "bestvideo+bestaudio/best"
        opts["merge_output_format"] = "mp4"
        if quality != "best" and quality.isdigit():
            opts["format_sort"] = [
                f"res:{quality}",
                "vcodec:h264",
                "acodec:aac",
                "ext:mp4:m4a",
            ]
        else:
            opts["format_sort"] = [
                "vcodec:h264",
                "acodec:aac",
                "ext:mp4:m4a",
            ]
        opts["postprocessor_args"] = {"merger": ["-movflags", "+faststart"]}
        target_ext = "mp4"

    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
    except Exception as exc:
        raise ExtractionError(_friendly_error(exc)) from exc

    if info and "entries" in info and info["entries"]:
        entries = [e for e in info["entries"] if e]
        info = entries[0] if entries else info

    candidates = [
        p for p in job_dir.iterdir()
        if p.is_file() and not p.name.endswith((".part", ".ytdl", ".temp"))
    ]
    if not candidates:
        raise ExtractionError("Download finished, but output media file could not be finalized.")

    preferred = [p for p in candidates if p.suffix.lower().lstrip(".") == target_ext]
    final_file = preferred[0] if preferred else max(candidates, key=lambda p: p.stat().st_size)
    actual_ext = final_file.suffix.lstrip(".") or target_ext

    raw_title = (info or {}).get("title") or "media_download"
    suffix_tag = f" ({quality}p)" if (mode == "video" and quality.isdigit()) else ""
    filename = sanitize_filename(f"{raw_title}{suffix_tag}", actual_ext)

    mime_type, _ = mimetypes.guess_type(filename)
    if not mime_type:
        mime_type = "audio/mpeg" if actual_ext == "mp3" else ("audio/mp4" if actual_ext == "m4a" else "video/mp4")

    return PreparedJob(
        token=token,
        file_path=final_file,
        job_dir=job_dir,
        filename=filename,
        mime_type=mime_type,
        size_bytes=final_file.stat().st_size,
        created_at=time.time(),
    )


async def prepare_media_download(url: str, mode: str, quality: str) -> PreparedJob:
    async with _download_semaphore:
        settings.temp_dir.mkdir(parents=True, exist_ok=True)
        job_dir = settings.temp_dir / uuid.uuid4().hex
        job_dir.mkdir(parents=True, exist_ok=True)
        try:
            return await asyncio.to_thread(_download_media_sync, url, mode, quality, job_dir)
        except Exception:
            shutil.rmtree(job_dir, ignore_errors=True)
            raise
