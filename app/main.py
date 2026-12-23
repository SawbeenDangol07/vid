import asyncio
import contextlib
import shutil
import time
from contextlib import asynccontextmanager
from typing import Literal
from urllib.parse import quote

import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.config import settings
from app.extractor import (
    ExtractionError,
    PreparedJob,
    extract_media_info,
    format_bytes,
    prepare_media_download,
)
from app.security import SecurityError, SlidingWindowRateLimiter, validate_public_url

_prepared_jobs: dict[str, PreparedJob] = {}
_rate_limiter = SlidingWindowRateLimiter(max_requests=settings.rate_limit_per_min, window_seconds=60)


def _sweep_expired_jobs(force_all: bool = False) -> None:
    now = time.time()
    expired_tokens = [
        token
        for token, job in list(_prepared_jobs.items())
        if force_all or (now - job.created_at) > settings.temp_retention_seconds
    ]
    for token in expired_tokens:
        job = _prepared_jobs.pop(token, None)
        if job:
            shutil.rmtree(job.job_dir, ignore_errors=True)

    if settings.temp_dir.is_dir():
        for child in settings.temp_dir.iterdir():
            if not child.is_dir():
                continue
            try:
                age = now - child.stat().st_mtime
                if force_all or age > settings.temp_retention_seconds + 60:
                    shutil.rmtree(child, ignore_errors=True)
            except OSError:
                pass


async def _cleanup_loop() -> None:
    while True:
        await asyncio.sleep(60)
        _sweep_expired_jobs(force_all=False)


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings.temp_dir.mkdir(parents=True, exist_ok=True)
    _sweep_expired_jobs(force_all=True)
    cleanup_task = asyncio.create_task(_cleanup_loop())
    try:
        yield
    finally:
        cleanup_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await cleanup_task
        _sweep_expired_jobs(force_all=True)


app = FastAPI(
    title="SnapStream Media Downloader",
    version="1.0.0",
    docs_url=None,
    redoc_url=None,
    lifespan=lifespan,
)
app.add_middleware(GZipMiddleware, minimum_size=500)


@app.middleware("http")
async def security_and_cache_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    if request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "public, max-age=86400"
    return response


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _enforce_rate_limit(request: Request) -> None:
    if not _rate_limiter.allow(_client_ip(request)):
        raise HTTPException(
            status_code=429,
            detail="Too many requests. Please wait a few seconds and try again.",
        )


class InfoRequest(BaseModel):
    url: str = Field(..., min_length=6, max_length=2048)


class PrepareRequest(BaseModel):
    url: str = Field(..., min_length=6, max_length=2048)
    mode: Literal["video", "audio"] = "video"
    quality: str = Field(default="1080", max_length=24)


@app.get("/api/health")
async def health_check():
    return {"status": "ok", "version": "1.0.0"}


@app.get("/api/config")
async def public_config():
    client_id = settings.adsense_client_id
    enabled = bool(client_id and client_id.startswith("ca-pub-"))
    return {
        "adsense": {
            "enabled": enabled,
            "client_id": client_id if enabled else "",
            "slots": {
                "top_banner": settings.adsense_slot_top_banner,
                "conversion": settings.adsense_slot_conversion,
                "in_content": settings.adsense_slot_in_content,
            },
        }
    }


@app.get("/ads.txt", response_class=PlainTextResponse)
async def ads_txt():
    client_id = settings.adsense_client_id
    if client_id.startswith("ca-pub-"):
        pub_id = client_id.replace("ca-", "", 1)
        return f"google.com, {pub_id}, DIRECT, f08c47fec0942fa0\n"
    return "# Configure ADSENSE_CLIENT_ID=ca-pub-XXXXXXXXXXXXXXXX in .env to publish your official Google AdSense ads.txt record.\n"


@app.get("/robots.txt", response_class=PlainTextResponse)
async def robots_txt():
    return (
        "User-agent: Mediapartners-Google\n"
        "Allow: /\n\n"
        "User-agent: *\n"
        "Allow: /\n"
        "Disallow: /api/\n"
    )


@app.post("/api/info")
async def get_media_info(payload: InfoRequest, request: Request):
    _enforce_rate_limit(request)
    try:
        clean_url = validate_public_url(payload.url)
        info = await extract_media_info(clean_url)
        if info.get("thumbnail"):
            info["thumbnail_proxy"] = f"/api/thumbnail?url={quote(info['thumbnail'], safe='')}"
        return info
    except SecurityError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ExtractionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/thumbnail")
async def proxy_thumbnail(request: Request, url: str = Query(..., max_length=2048)):
    _enforce_rate_limit(request)
    try:
        clean_url = validate_public_url(url)
    except SecurityError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        async with httpx.AsyncClient(
            timeout=8.0,
            follow_redirects=False,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
                )
            },
        ) as client:
            for _ in range(4):
                resp = await client.get(clean_url)
                if resp.is_redirect and resp.headers.get("location"):
                    next_url = str(resp.url.join(resp.headers["location"]))
                    clean_url = validate_public_url(next_url)
                    continue
                break
    except SecurityError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail="Could not load thumbnail.") from exc

    content_type = resp.headers.get("content-type", "").split(";")[0].strip().lower()
    if resp.status_code != 200 or not content_type.startswith("image/") or len(resp.content) > 5 * 1024 * 1024:
        raise HTTPException(status_code=404, detail="Thumbnail unavailable.")

    return Response(
        content=resp.content,
        media_type=content_type,
        headers={"Cache-Control": "public, max-age=3600"},
    )


@app.post("/api/prepare")
async def prepare_download(payload: PrepareRequest, request: Request):
    _enforce_rate_limit(request)
    allowed_qualities = {"2160", "1440", "1080", "720", "480", "360", "best", "mp3_320", "mp3_192", "m4a_best"}
    if payload.quality not in allowed_qualities:
        raise HTTPException(status_code=400, detail="Unsupported quality selection.")

    try:
        clean_url = validate_public_url(payload.url)
        job = await prepare_media_download(clean_url, payload.mode, payload.quality)
    except SecurityError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ExtractionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    _prepared_jobs[job.token] = job
    return {
        "token": job.token,
        "download_url": f"/api/stream/{job.token}",
        "filename": job.filename,
        "size_bytes": job.size_bytes,
        "size_human": format_bytes(job.size_bytes),
    }


@app.get("/api/stream/{token}")
async def stream_download(token: str):
    if not token.isalnum() or len(token) > 64:
        raise HTTPException(status_code=400, detail="Invalid download token.")

    job = _prepared_jobs.get(token)
    if not job or not job.file_path.is_file():
        raise HTTPException(status_code=404, detail="Download link expired. Please prepare the file again.")

    ascii_fallback = "".join(ch if 32 <= ord(ch) < 127 and ch not in '"\\' else "_" for ch in job.filename)
    utf8_quoted = quote(job.filename, safe="")
    headers = {
        "Content-Disposition": f"attachment; filename=\"{ascii_fallback}\"; filename*=UTF-8''{utf8_quoted}",
        "Cache-Control": "private, max-age=120",
    }
    return FileResponse(
        path=job.file_path,
        media_type=job.mime_type,
        headers=headers,
    )


@app.get("/")
async def serve_index():
    index_path = settings.static_dir / "index.html"
    if not index_path.is_file():
        return PlainTextResponse("Frontend assets missing.", status_code=500)
    html = index_path.read_text(encoding="utf-8")
    client_id = settings.adsense_client_id
    if client_id.startswith("ca-pub-"):
        safe_id = "".join(ch for ch in client_id if ch.isalnum() or ch == "-")
        adsense_head = (
            f'  <meta name="google-adsense-account" content="{safe_id}" />\n'
            f'  <script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client={safe_id}" crossorigin="anonymous"></script>\n'
            "</head>"
        )
        html = html.replace("</head>", adsense_head, 1)
    return HTMLResponse(content=html)


settings.static_dir.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=settings.static_dir), name="static")
