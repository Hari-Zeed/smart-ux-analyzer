"""
Smart UX Analyzer – Production-Grade AI-Powered UI/UX Analysis Engine
=======================================================================
FastAPI backend with:
  • Google PageSpeed Insights v5 API (real performance/SEO/accessibility)
  • Async concurrent fetching (HTML + PSI in parallel)
  • Claude AI-generated suggestions (Anthropic)
  • Smart UX heuristic scoring (CTA, nav, headings, readability)
  • Weighted final scoring: 50% PSI + 30% HTML/SEO + 20% UX
  • TTL in-memory cache (5 min) to avoid duplicate API calls
  • SQLite persistence with core_web_vitals column
  • JWT auth, PDF export, user profiles/settings

Run:
    ./venv/bin/uvicorn main:app --reload --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import asyncio
import contextvars
import hashlib
import ipaddress
import json
import logging
import os
import re
import secrets
import smtplib
import socket
import sqlite3
import threading
import time
from collections import OrderedDict, deque
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from io import BytesIO
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Tuple, Union
from urllib.parse import urljoin, urlsplit
import weakref
from xml.sax.saxutils import escape as _xml_escape

# ── Load .env using absolute path so it works regardless of CWD ──────────────
from dotenv import load_dotenv
from pathlib import Path as _Path

_env_path = _Path(os.getenv("SMART_UX_ENV_FILE") or (_Path(__file__).resolve().parent / ".env"))
if os.getenv("SMART_UX_DISABLE_DOTENV") != "1" and _env_path.exists():
    load_dotenv(dotenv_path=_env_path, override=True)

# ── Debug: confirm env vars loaded (booleans only; never print secrets) ──────
print(f"[ENV DEBUG] .env path    : {_env_path}")
print(f"[ENV DEBUG] PAGESPEED_API_KEY loaded : {'YES' if os.getenv('PAGESPEED_API_KEY') else 'NO (empty or missing)'}")
print(f"[ENV DEBUG] ANTHROPIC_API_KEY loaded : {'YES' if os.getenv('ANTHROPIC_API_KEY') else 'NO (empty or missing)'}")

# ── Third-party imports ───────────────────────────────────────────────────────
import certifi
import urllib3
from jose import JWTError, jwt as jose_jwt
import bcrypt as _bcrypt

import httpx
import requests
from bs4 import BeautifulSoup, Comment, NavigableString
from cachetools import TTLCache

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Query, Request
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field, HttpUrl

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.platypus import (
    CondPageBreak,
    HRFlowable,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

# ──────────────────────────────────────────────────────────────────────────────
# Config / Logging
# ──────────────────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)
logger = logging.getLogger("smart_ux_analyzer")

# ── Environment variables & Fail-Closed Secret Checks ─────────────────────────
INSECURE_SECRET_KEYS = {
    "",
    "smart-ux-analyzer-jwt-secret-change-in-production-2024",
    "changeme",
    "change-me",
    "secret",
    "dev-secret",
}


def _load_secret_key() -> str:
    raw = os.getenv("SECRET_KEY", "").strip()
    if not raw or raw.lower() in INSECURE_SECRET_KEYS or len(raw) < 32:
        raise RuntimeError(
            "FATAL: SECRET_KEY must be configured with a strong random value "
            "(at least 32 characters) and must not use the example placeholder secret."
        )
    return raw


def _get_allowed_origins() -> List[str]:
    raw = os.getenv("ALLOWED_ORIGINS", "").strip()
    if raw:
        origins = [o.strip().rstrip("/") for o in raw.split(",") if o.strip() and o.strip() != "*"]
        if origins:
            return origins
    env_mode = (os.getenv("ENVIRONMENT") or ("production" if os.getenv("RENDER") else "development")).lower()
    if env_mode == "production":
        logger.warning("ALLOWED_ORIGINS not set in production — CORS cross-origin requests disabled.")
        return []
    return ["http://localhost:3000", "http://127.0.0.1:3000"]


PAGESPEED_API_KEY: str = os.getenv("PAGESPEED_API_KEY", "")
ANTHROPIC_API_KEY: str = os.getenv("ANTHROPIC_API_KEY", "")
SECRET_KEY: str = _load_secret_key()
GOOGLE_CLIENT_ID: str = os.getenv("GOOGLE_CLIENT_ID", "").strip()
GOOGLE_CLIENT_SECRET: str = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
ALLOWED_ORIGINS: List[str] = _get_allowed_origins()


def _parse_trusted_proxy_cidrs(
    raw: str,
) -> Tuple[Union[ipaddress.IPv4Network, ipaddress.IPv6Network], ...]:
    networks: List[Union[ipaddress.IPv4Network, ipaddress.IPv6Network]] = []
    for entry in raw.split(","):
        cleaned = entry.strip()
        if not cleaned:
            continue
        try:
            networks.append(ipaddress.ip_network(cleaned, strict=False))
        except ValueError:
            logger.warning("Ignoring invalid TRUSTED_PROXY_CIDRS entry: %s", cleaned)
    return tuple(networks)


TRUSTED_PROXY_NETWORKS: Tuple[Union[ipaddress.IPv4Network, ipaddress.IPv6Network], ...] = (
    _parse_trusted_proxy_cidrs(os.getenv("TRUSTED_PROXY_CIDRS", ""))
)

SMTP_HOST: str = os.getenv("SMTP_HOST", "").strip()
SMTP_PORT: int = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER: str = os.getenv("SMTP_USER", "").strip()
SMTP_PASS: str = os.getenv("SMTP_PASS", "").strip()
SMTP_FROM: str = os.getenv("SMTP_FROM", "").strip()

ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_DAYS = 7
RESET_TOKEN_EXPIRE_MINUTES = 30
RATE_LIMIT_MAX_KEYS = 10_000

# ── Tuning & Security Constants ───────────────────────────────────────────────
REQUEST_TIMEOUT_SECONDS = 15
TOTAL_FETCH_TIMEOUT_SECONDS = 25
PAGESPEED_TIMEOUT_SECONDS = 45
MAX_HTML_BYTES = 5 * 1024 * 1024  # 5 MB max fetched response
MAX_REDIRECTS = 5
ALLOWED_PORTS = {None, 80, 443}
ALLOWED_CONTENT_TYPES = ("text/html", "application/xhtml+xml", "text/plain")
USER_AGENT = "Mozilla/5.0 (compatible; SmartUXAnalyzer/2.0; +https://smart-ux-analyzer.vercel.app)"

SLOW_RESPONSE_THRESHOLD = 2.0
VERY_SLOW_RESPONSE_THRESHOLD = 4.0
IDEAL_TITLE_MIN = 50
IDEAL_TITLE_MAX = 60
TOO_MANY_LINKS = 100
EXCESSIVE_LINKS = 200

CTA_KEYWORDS = (
    "buy", "sign up", "signup", "get started", "subscribe", "download",
    "try", "start", "join", "order", "book", "contact", "learn more",
    "add to cart", "shop", "register", "free trial",
    "request demo", "book demo", "watch demo", "see pricing",
)

MAX_RESOURCE_PROBES = 8
RESOURCE_PROBE_TIMEOUT_SECONDS = 2.0
RESOURCE_PROBE_TOTAL_BUDGET_SECONDS = 4.0

PAGESPEED_API_URL = "https://www.googleapis.com/pagespeedonline/v5/runPagespeed"
GOOGLE_JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"

# ── TTL caches & synchronization ──────────────────────────────────────────────
_psi_cache: TTLCache = TTLCache(maxsize=200, ttl=300)
_psi_cache_lock = threading.Lock()
_psi_inflight: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, Dict[str, asyncio.Future]]" = (
    weakref.WeakKeyDictionary()
)
_google_jwks_cache: TTLCache = TTLCache(maxsize=2, ttl=3600)
_google_jwks_lock = threading.Lock()
_google_jwks_last_refresh: float = 0.0

# ──────────────────────────────────────────────────────────────────────────────
# SQLite Database
# ──────────────────────────────────────────────────────────────────────────────

DB_PATH = Path(os.getenv("SMART_UX_DB_PATH") or (Path(__file__).parent / "ux_analyzer.db"))


def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS reports (
                id                INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id           TEXT    NOT NULL DEFAULT 'guest',
                url               TEXT    NOT NULL,
                ux_score          INTEGER NOT NULL,
                accessibility     INTEGER NOT NULL,
                performance       INTEGER NOT NULL,
                seo               INTEGER NOT NULL,
                suggestions       TEXT    NOT NULL,
                core_web_vitals   TEXT    NOT NULL DEFAULT '{}',
                data_source       TEXT    NOT NULL DEFAULT 'html_only',
                suggestion_source TEXT    NOT NULL DEFAULT 'rule_based_fallback',
                analysis_meta     TEXT    NOT NULL DEFAULT '{}',
                created_at        TEXT    NOT NULL
            )
        """)
        # migrate: add columns if they don't exist yet on older DB files
        for migration_sql in (
            "ALTER TABLE reports ADD COLUMN core_web_vitals TEXT NOT NULL DEFAULT '{}'",
            "ALTER TABLE reports ADD COLUMN data_source TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE reports ADD COLUMN suggestion_source TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE reports ADD COLUMN analysis_meta TEXT NOT NULL DEFAULT '{}'",
        ):
            try:
                conn.execute(migration_sql)
            except sqlite3.OperationalError:
                pass

        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id         TEXT PRIMARY KEY,
                name       TEXT NOT NULL DEFAULT '',
                email      TEXT NOT NULL DEFAULT '',
                phone      TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS user_settings (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id       TEXT UNIQUE NOT NULL,
                dark_mode     INTEGER NOT NULL DEFAULT 1,
                auto_analysis INTEGER NOT NULL DEFAULT 0,
                data_sharing  INTEGER NOT NULL DEFAULT 0,
                created_at    TEXT NOT NULL,
                updated_at    TEXT NOT NULL
            )
        """)
        for col in ("auto_analysis", "data_sharing"):
            try:
                conn.execute(f"ALTER TABLE user_settings ADD COLUMN {col} INTEGER NOT NULL DEFAULT 0")
            except sqlite3.OperationalError:
                pass

        conn.execute("""
            CREATE TABLE IF NOT EXISTS auth_users (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                name          TEXT    NOT NULL DEFAULT '',
                email         TEXT    UNIQUE NOT NULL,
                password_hash TEXT,
                google_id     TEXT,
                profile_image TEXT,
                token_version INTEGER NOT NULL DEFAULT 0,
                created_at    TEXT    NOT NULL
            )
        """)
        for col_sql in (
            "ALTER TABLE auth_users ADD COLUMN token_version INTEGER NOT NULL DEFAULT 0",
        ):
            try:
                conn.execute(col_sql)
            except sqlite3.OperationalError:
                pass
        conn.execute("""
            CREATE TABLE IF NOT EXISTS password_reset_tokens (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id    INTEGER NOT NULL,
                token_hash TEXT    UNIQUE NOT NULL,
                expires_at TEXT    NOT NULL,
                used_at    TEXT,
                created_at TEXT    NOT NULL
            )
        """)
        conn.commit()
    logger.info("✅ Database initialised at %s", DB_PATH)


init_db()

# ──────────────────────────────────────────────────────────────────────────────
# Auth: JWT + Password Hashing
# ──────────────────────────────────────────────────────────────────────────────

bearer_scheme = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    return _bcrypt.hashpw(password.encode(), _bcrypt.gensalt()).decode()


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return _bcrypt.checkpw(plain.encode(), hashed.encode())
    except Exception:
        return False


def create_access_token(user_id: int, email: str, token_version: int = 0) -> str:
    expire = datetime.now(timezone.utc) + timedelta(days=ACCESS_TOKEN_EXPIRE_DAYS)
    payload = {
        "sub": str(user_id),
        "email": email,
        "tv": int(token_version),
        "exp": expire,
    }
    return jose_jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def decode_token(token: str) -> Optional[Dict[str, Any]]:
    try:
        return jose_jwt.decode(
            token,
            SECRET_KEY,
            algorithms=[ALGORITHM],
            options={"require_exp": True},
        )
    except JWTError:
        return None


def get_auth_user_from_token(token: str) -> Optional[Dict[str, Any]]:
    payload = decode_token(token)
    if not payload:
        return None

    raw_sub = payload.get("sub")
    if raw_sub is None or isinstance(raw_sub, bool) or not isinstance(raw_sub, (int, str)):
        return None
    try:
        user_id = int(str(raw_sub).strip())
    except (ValueError, TypeError):
        return None
    if user_id <= 0:
        return None

    token_tv = payload.get("tv")
    if isinstance(token_tv, bool) or not isinstance(token_tv, int):
        return None

    with get_db() as conn:
        row = conn.execute(
            "SELECT id, name, email, profile_image, token_version, created_at FROM auth_users WHERE id = ?",
            (user_id,),
        ).fetchone()
    if not row:
        return None

    db_tv = int(row["token_version"]) if row["token_version"] is not None else 0
    if db_tv != token_tv:
        return None

    return dict(row)


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
) -> Dict[str, Any]:
    if not credentials:
        raise HTTPException(status_code=401, detail="Authentication required.")
    user = get_auth_user_from_token(credentials.credentials)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid or expired token.")
    return user


# ──────────────────────────────────────────────────────────────────────────────
# Pydantic Models
# ──────────────────────────────────────────────────────────────────────────────

# ── Auth Models ───────────────────────────────────────────────────────────────

class UserRegister(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    email: str = Field(..., min_length=3)
    password: str = Field(..., min_length=6)


class UserLogin(BaseModel):
    email: str
    password: str


class SocialLogin(BaseModel):
    id_token: str = Field(..., min_length=20, description="Google OAuth ID token (JWT credential)")


class AuthUserResponse(BaseModel):
    id: int
    name: str
    email: str
    profile_image: Optional[str] = None
    created_at: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: AuthUserResponse


class ForgotPasswordRequest(BaseModel):
    email: str


class ResetPasswordRequest(BaseModel):
    token: str
    new_password: str = Field(..., min_length=6)


# ── Analyze Models ────────────────────────────────────────────────────────────

class AnalyzeRequest(BaseModel):
    url: HttpUrl = Field(..., description="Full URL of the website to analyze")
    user_id: Optional[str] = Field(default=None, description="Deprecated; derived from authenticated JWT")


class Suggestion(BaseModel):
    title: str
    description: str
    priority: Literal["High", "Medium", "Low"]


class CoreWebVitals(BaseModel):
    lcp: Optional[str] = None   # Largest Contentful Paint
    fcp: Optional[str] = None   # First Contentful Paint
    cls: Optional[str] = None   # Cumulative Layout Shift
    tbt: Optional[str] = None   # Total Blocking Time
    inp: Optional[str] = None   # Interaction to Next Paint
    ttfb: Optional[str] = None  # Time to First Byte
    speed_index: Optional[str] = None


class AnalyzeResponse(BaseModel):
    id: int
    url: str
    ux_score: int = Field(..., ge=0, le=100)
    accessibility: int = Field(..., ge=0, le=100)
    performance: int = Field(..., ge=0, le=100)
    seo: int = Field(..., ge=0, le=100)
    core_web_vitals: CoreWebVitals = Field(default_factory=CoreWebVitals)
    suggestions: List[Suggestion]
    data_source: str = "html_only"  # "pagespeed" | "html_only"
    suggestion_source: str = "rule_based_fallback"  # "claude_ai" | "rule_based_fallback" | "rule_based_unconfigured"
    score_breakdown: Optional[Dict[str, Any]] = None
    diagnostics: Optional[Dict[str, Any]] = None
    limitations: List[str] = Field(default_factory=list)
    created_at: str


class ReportListItem(BaseModel):
    id: int
    user_id: str
    url: str
    ux_score: int
    accessibility: int
    performance: int
    seo: int
    core_web_vitals: CoreWebVitals = Field(default_factory=CoreWebVitals)
    suggestions: List[Suggestion]
    data_source: str = "html_only"
    suggestion_source: str = "rule_based_fallback"
    score_breakdown: Optional[Dict[str, Any]] = None
    diagnostics: Optional[Dict[str, Any]] = None
    limitations: List[str] = Field(default_factory=list)
    created_at: str


class UserProfile(BaseModel):
    id: str
    name: str = ""
    email: str = ""
    phone: str = ""
    created_at: str = ""


class UserProfileUpdate(BaseModel):
    name: str = ""
    email: str = ""
    phone: str = ""


class SettingsUpdate(BaseModel):
    user_id: Optional[str] = None
    dark_mode: bool = True
    auto_analysis: bool = False
    data_sharing: bool = False


class SettingsResponse(BaseModel):
    user_id: str
    dark_mode: bool
    auto_analysis: bool
    data_sharing: bool


# ──────────────────────────────────────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────────────────────────────────────

def _clamp(value: float, lo: int = 0, hi: int = 100) -> int:
    return max(lo, min(hi, round(value)))


def is_valid_key(key: Optional[str]) -> bool:
    if not key:
        return False
    k = key.strip()
    if not k or "PASTE_YOUR" in k.upper() or "YOUR_KEY" in k.upper() or k.lower().startswith("your_"):
        return False
    return True


def _parse_float(value: Any) -> Optional[float]:
    """Extract a numeric float from a CWV display string (e.g. '0.05', '1,234 ms')."""
    if value is None:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    text = str(value).replace("\u00a0", " ").replace(",", "")
    match = re.search(r"-?\d+(?:\.\d+)?", text)
    return float(match.group(0)) if match else None


def _parse_ms(value: Any) -> Optional[float]:
    """Parse a timing string ('0 ms', '330 ms', '1.8 s') into milliseconds."""
    num = _parse_float(value)
    if num is None:
        return None
    text = str(value).replace("\u00a0", " ").lower()
    if "ms" in text:
        return num
    if re.search(r"\b\d+(?:\.\d+)?\s*s\b", text):
        return num * 1000.0
    return num


# ──────────────────────────────────────────────────────────────────────────────
# 1. SSRF-Hardened HTML Fetch  (sync, runs in thread pool via asyncio.to_thread)
# ──────────────────────────────────────────────────────────────────────────────


_NON_CANONICAL_IPV4_LABEL_RE = re.compile(r"^(?:0[xX][0-9a-fA-F]+|[0-9]+)$")


def _is_non_standard_ipv4_literal(hostname: str) -> bool:
    """
    Detect non-canonical IPv4 forms (octal 0177.0.0.1, short 127.1, decimal 2130706433,
    hex 0x7f000001, or trailing-dot numeric hosts) before OS getaddrinfo() sees them.
    """
    if not hostname:
        return False
    candidate = hostname[:-1] if hostname.endswith(".") else hostname
    if not candidate:
        return True
    labels = candidate.split(".")
    if any(not lbl for lbl in labels):
        return False
    return all(_NON_CANONICAL_IPV4_LABEL_RE.match(lbl) for lbl in labels)


def _format_host_header(hostname: str, port: int, default_port: int) -> str:
    """Format RFC 9110 Host header, bracketing IPv6 literals cleanly."""
    host_part = f"[{hostname}]" if ":" in hostname and not hostname.startswith("[") else hostname
    return host_part if port == default_port else f"{host_part}:{port}"


def _apply_remaining_socket_timeout(resp: Any, deadline: Optional[float]) -> None:
    if deadline is None:
        return
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise HTTPException(status_code=504, detail="Timed out while fetching target website.")
    try:
        conn = getattr(resp, "_connection", None) or getattr(resp, "connection", None)
        sock = getattr(conn, "sock", None) if conn is not None else None
        if sock is not None and hasattr(sock, "settimeout"):
            sock.settimeout(max(0.01, min(float(REQUEST_TIMEOUT_SECONDS), remaining)))
    except Exception:
        pass


def _is_public_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Return True only if ip_obj (unwrapping IPv4-mapped IPv6) is globally routable."""
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped:
        ip_obj = ip_obj.ipv4_mapped
    return (
        ip_obj.is_global
        and not ip_obj.is_private
        and not ip_obj.is_loopback
        and not ip_obj.is_link_local
        and not ip_obj.is_multicast
        and not ip_obj.is_reserved
        and not ip_obj.is_unspecified
    )


def _validate_and_resolve_url(url: str) -> Tuple[str, str, int, str, str]:
    """
    Validate scheme, port, credentials, and resolved DNS IP addresses.
    Returns (scheme, hostname, port, pinned_resolved_ip, request_target).
    Raises HTTPException(400/502) if the target resolves to any private/restricted IP.
    """
    try:
        parsed = urlsplit(url)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid URL format.")

    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        raise HTTPException(status_code=400, detail="Only http and https URLs are allowed.")

    if parsed.username or parsed.password:
        raise HTTPException(status_code=400, detail="Embedded URL credentials are not allowed.")

    hostname = (parsed.hostname or "").strip()
    if not hostname or any(c.isspace() for c in hostname):
        raise HTTPException(status_code=400, detail="Target URL must contain a valid hostname.")

    try:
        explicit_port = parsed.port
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid port in target URL.")

    if explicit_port not in ALLOWED_PORTS:
        raise HTTPException(
            status_code=400,
            detail="Only standard web ports (80 and 443) are permitted.",
        )

    port = explicit_port if explicit_port is not None else (443 if scheme == "https" else 80)

    # Check if hostname is a canonical IP literal first
    try:
        literal_ip = ipaddress.ip_address(hostname.split("%")[0])
    except ValueError:
        literal_ip = None

    if literal_ip is None:
        if ":" in hostname:
            raise HTTPException(status_code=400, detail="Invalid IPv6 address literal in target URL.")
        if _is_non_standard_ipv4_literal(hostname):
            raise HTTPException(
                status_code=400,
                detail="Non-standard or ambiguous numeric IPv4 hostnames are not permitted.",
            )

    if literal_ip is not None:
        if not _is_public_ip(literal_ip):
            raise HTTPException(
                status_code=400,
                detail="Access to private, loopback, link-local, or reserved IP addresses is blocked.",
            )
        resolved_ips = [str(literal_ip.ipv4_mapped if isinstance(literal_ip, ipaddress.IPv6Address) and literal_ip.ipv4_mapped else literal_ip)]
    else:
        try:
            addr_infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
        except socket.gaierror:
            raise HTTPException(status_code=502, detail="Could not resolve target hostname.")
        except Exception:
            raise HTTPException(status_code=502, detail="Failed to resolve target hostname.")

        if not addr_infos:
            raise HTTPException(status_code=502, detail="Target hostname did not resolve to any IP address.")

        resolved_ips = []
        for info in addr_infos:
            raw_ip = info[4][0].split("%")[0]
            try:
                ip_obj = ipaddress.ip_address(raw_ip)
            except ValueError:
                raise HTTPException(status_code=400, detail="Resolved host produced an invalid IP address.")
            if not _is_public_ip(ip_obj):
                raise HTTPException(
                    status_code=400,
                    detail="Target host resolves to a restricted or non-public network address.",
                )
            norm_ip = str(ip_obj.ipv4_mapped if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped else ip_obj)
            if norm_ip not in resolved_ips:
                resolved_ips.append(norm_ip)

    request_target = parsed.path or "/"
    if parsed.query:
        request_target = f"{request_target}?{parsed.query}"

    return scheme, hostname, port, resolved_ips[0], request_target


async def _validate_and_resolve_url_async(url: str) -> Tuple[str, str, int, str, str]:
    """Run SSRF validation and DNS resolution off the asyncio event loop."""
    return await asyncio.to_thread(_validate_and_resolve_url, url)


_current_fetch_deadline: contextvars.ContextVar[Optional[float]] = contextvars.ContextVar(
    "smart_ux_fetch_deadline", default=None
)


def _perform_pinned_get(
    scheme: str,
    resolved_ip: str,
    port: int,
    hostname: str,
    request_target: str,
    headers: Dict[str, str],
    timeout: float,
    deadline: Optional[float] = None,
) -> Tuple[int, Dict[str, str], bytes]:
    """
    Execute a single HTTP/HTTPS GET directly against resolved_ip (preventing DNS rebinding)
    while preserving TLS SNI and certificate hostname verification for HTTPS.
    """
    active_deadline = deadline if deadline is not None else _current_fetch_deadline.get()
    effective_timeout = float(timeout)
    if active_deadline is not None:
        remaining = active_deadline - time.monotonic()
        if remaining <= 0:
            raise HTTPException(status_code=504, detail="Timed out while fetching target website.")
        effective_timeout = min(effective_timeout, remaining)

    pool_headers = dict(headers)
    default_port = 443 if scheme == "https" else 80
    pool_headers["Host"] = _format_host_header(hostname, port, default_port)

    pool: urllib3.HTTPConnectionPool
    if scheme == "https":
        pool = urllib3.HTTPSConnectionPool(
            host=resolved_ip,
            port=port,
            server_hostname=hostname,
            assert_hostname=hostname,
            cert_reqs="CERT_REQUIRED",
            ca_certs=certifi.where(),
            retries=False,
        )
    else:
        pool = urllib3.HTTPConnectionPool(
            host=resolved_ip,
            port=port,
            retries=False,
        )

    resp = None
    try:
        resp = pool.urlopen(
            method="GET",
            url=request_target,
            headers=pool_headers,
            redirect=False,
            preload_content=False,
            timeout=effective_timeout,
        )
        resp_headers = {k.lower(): v for k, v in resp.headers.items()}

        # Check Content-Length header early if declared
        content_len_hdr = resp_headers.get("content-length")
        if content_len_hdr:
            try:
                if int(content_len_hdr) > MAX_HTML_BYTES:
                    raise HTTPException(
                        status_code=413,
                        detail="Target response exceeds maximum allowed size (5 MB).",
                    )
            except ValueError:
                pass

        # Stream bounded response body (even on redirects, read nothing or small cap)
        if resp.status in (301, 302, 303, 307, 308):
            return resp.status, resp_headers, b""

        content_type = resp_headers.get("content-type", "").split(";")[0].strip().lower()
        if content_type and not any(content_type == ct or content_type.startswith(ct) for ct in ALLOWED_CONTENT_TYPES):
            raise HTTPException(
                status_code=415,
                detail=f"Unsupported content type '{content_type}'. Only HTML/text pages can be analyzed.",
            )

        chunks: List[bytes] = []
        total = 0
        stream_iter = iter(resp.stream(65536))
        while True:
            _apply_remaining_socket_timeout(resp, active_deadline)
            try:
                chunk = next(stream_iter)
            except StopIteration:
                break
            if active_deadline is not None and time.monotonic() > active_deadline:
                raise HTTPException(status_code=504, detail="Timed out while fetching target website.")
            total += len(chunk)
            if total > MAX_HTML_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail="Target response exceeds maximum allowed size (5 MB).",
                )
            chunks.append(chunk)
        return resp.status, resp_headers, b"".join(chunks)
    finally:
        if resp is not None:
            try:
                resp.close()
            except Exception:
                pass
            try:
                resp.release_conn()
            except Exception:
                pass
        try:
            pool.close()
        except Exception:
            pass


_BOT_CHALLENGE_TITLE_OR_BODY_MARKERS = (
    "just a moment...",
    "checking your browser before accessing",
    "attention required! | cloudflare",
    "cf-browser-verification",
    "_cf_chl_opt",
    "__cf_chl",
    "challenge-platform",
    "aws-waf",
    "awswaf",
    "gokuprops",
    "challenge-form",
    "_incapsula_resource",
    "px-captcha",
    "perimeterx",
    "datadome",
    "pardon our interruption",
    "verify you are human",
    "are you a robot",
    "enter the characters you see below",
    "enable javascript and cookies to continue",
    "ddos protection by",
)


def _detect_bot_challenge(
    status_code: int,
    resp_headers: Dict[str, str],
    html_text: str,
) -> Optional[str]:
    """
    Identify explicit WAF / CDN / anti-bot challenge responses from HTTP headers or
    short interstitial HTML without attempting to bypass access controls.
    """
    hdrs = {str(k).lower(): str(v) for k, v in (resp_headers or {}).items()}
    waf_action = hdrs.get("x-amzn-waf-action", "").strip()
    if waf_action:
        return f"Target site returned an AWS WAF challenge (HTTP {status_code}, x-amzn-waf-action={waf_action})."

    cf_mitigated = hdrs.get("cf-mitigated", "").strip()
    if cf_mitigated:
        return f"Target site returned a Cloudflare bot challenge (HTTP {status_code}, cf-mitigated={cf_mitigated})."

    stripped = (html_text or "").strip()
    if status_code == 202 and not stripped:
        server = hdrs.get("server", "").strip()
        via = hdrs.get("via", "").strip()
        cdn_hint = server or via or "edge CDN/WAF"
        return f"Target site returned HTTP 202 with a 0-byte deferred/challenge response ({cdn_hint})."

    lower = stripped.lower()
    if lower:
        word_estimate = len(re.sub(r"<[^>]+>", " ", stripped).split())
        matched = next((m for m in _BOT_CHALLENGE_TITLE_OR_BODY_MARKERS if m in lower), None)
        if matched and (status_code in (202, 403, 429, 503) or word_estimate < 160):
            return f"Target site served a bot-protection / JavaScript challenge interstitial (HTTP {status_code})."
        if status_code in (403, 429, 503) and any(
            tok in lower for tok in ("access denied", "automated access", "bot protection", "captcha")
        ):
            return f"Target site blocked automated access / presented a challenge (HTTP {status_code})."

    return None


def _fetch_html_sync(url: str, total_timeout: Optional[float] = None) -> dict:
    """SSRF-safe synchronous HTML fetch with per-hop redirect validation, total deadline, and size limits."""
    headers = {"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9"}
    current_url = url
    redirects: List[Dict[str, Any]] = []
    start = time.monotonic()
    wall_budget = float(TOTAL_FETCH_TIMEOUT_SECONDS if total_timeout is None else total_timeout)
    deadline = start + wall_budget
    deadline_token = _current_fetch_deadline.set(deadline)

    try:
        for hop in range(MAX_REDIRECTS + 1):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise HTTPException(status_code=504, detail="Timed out while fetching target website.")

            scheme, hostname, port, resolved_ip, request_target = _validate_and_resolve_url(current_url)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise HTTPException(status_code=504, detail="Timed out while fetching target website.")

            hop_timeout = min(float(REQUEST_TIMEOUT_SECONDS), remaining)
            try:
                status_code, resp_headers, raw_body = _perform_pinned_get(
                    scheme,
                    resolved_ip,
                    port,
                    hostname,
                    request_target,
                    headers,
                    hop_timeout,
                )
            except HTTPException:
                raise
            except (urllib3.exceptions.TimeoutError, TimeoutError, socket.timeout):
                logger.warning("Timeout fetching target URL")
                raise HTTPException(status_code=504, detail="Timed out while fetching target website.")
            except urllib3.exceptions.SSLError:
                raise HTTPException(status_code=502, detail="TLS/SSL verification failed for target website.")
            except urllib3.exceptions.HTTPError:
                raise HTTPException(
                    status_code=502,
                    detail="Could not connect to target website. The site may be down or blocking requests.",
                )
            except Exception:
                raise HTTPException(status_code=502, detail="Failed to fetch target website.")

            if status_code in (301, 302, 303, 307, 308):
                location = (resp_headers.get("location") or "").strip()
                if not location:
                    raise HTTPException(
                        status_code=502,
                        detail=f"Target website returned an invalid redirect response (HTTP {status_code}) without a Location header.",
                    )
                if hop >= MAX_REDIRECTS:
                    raise HTTPException(status_code=502, detail="Target website exceeded maximum redirect limit.")
                next_url = urljoin(current_url, location)
                redirects.append({"hop": hop + 1, "from": current_url, "to": next_url, "status": status_code})
                current_url = next_url
                continue

            elapsed = time.monotonic() - start
            content_type = (resp_headers.get("content-type") or "").split(";")[0].strip().lower()
            byte_size = len(raw_body)

            if status_code in (403, 999):
                raise HTTPException(
                    status_code=403,
                    detail=f"Target site is blocking automated requests (HTTP {status_code}).",
                )
            if status_code == 404:
                raise HTTPException(status_code=404, detail="Target URL returned 404 Not Found.")
            if status_code == 503:
                raise HTTPException(
                    status_code=503,
                    detail="Target site returned 503 Service Unavailable (overloaded or anti-bot gate).",
                )
            if status_code >= 500:
                raise HTTPException(
                    status_code=502, detail=f"Target site returned a server error (HTTP {status_code})."
                )
            if status_code >= 400:
                raise HTTPException(status_code=502, detail=f"Target site returned HTTP {status_code}.")

            html_text = raw_body.decode("utf-8", errors="replace")
            challenge_reason = _detect_bot_challenge(status_code, resp_headers, html_text)
            if challenge_reason:
                logger.warning("HTML fetch challenged: status=%s url=%s reason=%s", status_code, current_url, challenge_reason)
                return {
                    "html": "",
                    "status_code": status_code,
                    "final_url": current_url,
                    "content_type": content_type,
                    "byte_size": byte_size,
                    "redirect_count": len(redirects),
                    "redirects": redirects,
                    "response_time": elapsed,
                    "html_inspection_status": "bot_challenge",
                    "html_inspection_reason": challenge_reason,
                }

            if not html_text.strip():
                return {
                    "html": html_text,
                    "status_code": status_code,
                    "final_url": current_url,
                    "content_type": content_type,
                    "byte_size": byte_size,
                    "redirect_count": len(redirects),
                    "redirects": redirects,
                    "response_time": elapsed,
                    "html_inspection_status": "empty_body",
                    "html_inspection_reason": f"Target returned HTTP {status_code} with an empty response body ({byte_size} bytes).",
                }

            return {
                "html": html_text,
                "status_code": status_code,
                "final_url": current_url,
                "content_type": content_type,
                "byte_size": byte_size,
                "redirect_count": len(redirects),
                "redirects": redirects,
                "response_time": elapsed,
                "html_inspection_status": "ok",
                "html_inspection_reason": None,
            }

        raise HTTPException(status_code=502, detail="Target website exceeded maximum redirect limit.")
    finally:
        _current_fetch_deadline.reset(deadline_token)


# ──────────────────────────────────────────────────────────────────────────────
# 2. Google PageSpeed Insights API  (async)
# ──────────────────────────────────────────────────────────────────────────────

async def _call_pagespeed(client: httpx.AsyncClient, url: str, strategy: str) -> dict:
    """Call PSI API for a single strategy. Returns raw JSON or {}."""
    params: dict = {
        "url": url,
        "strategy": strategy,
        "category": ["performance", "seo", "accessibility", "best-practices"],
    }
    if is_valid_key(PAGESPEED_API_KEY):
        params["key"] = PAGESPEED_API_KEY

    try:
        r = await client.get(
            PAGESPEED_API_URL,
            params=params,
            timeout=PAGESPEED_TIMEOUT_SECONDS,
        )
        r.raise_for_status()
        return r.json()
    except httpx.HTTPStatusError as exc:
        logger.warning(
            "PageSpeed %s call failed for %s: HTTP %s",
            strategy,
            url,
            exc.response.status_code,
        )
        return {}
    except Exception as exc:
        logger.warning(
            "PageSpeed %s call failed for %s: %s",
            strategy,
            url,
            type(exc).__name__,
        )
        return {}


def _extract_metric_display(audits: dict, audit_id: str) -> Optional[str]:
    """Safely extract a display string for a given Lighthouse audit."""
    if not isinstance(audits, dict):
        return None
    audit = audits.get(audit_id)
    if not isinstance(audit, dict):
        return None
    disp = audit.get("displayValue")
    if disp is not None and str(disp).strip() != "":
        return str(disp)
    num = audit.get("numericValue")
    if isinstance(num, (int, float)) and not isinstance(num, bool):
        if isinstance(num, float) and not num.is_integer() and abs(num) < 10:
            return f"{num:.2f}"
        return f"{num:.0f}"
    return None


def _extract_inp(mobile_data: dict, desktop_data: dict, audits_list: List[dict]) -> Optional[str]:
    """Extract INP from Lighthouse audits or CrUX field data when available."""
    for audits in audits_list:
        for audit_id in ("interaction-to-next-paint", "experimental-interaction-to-next-paint"):
            val = _extract_metric_display(audits, audit_id)
            if val is not None:
                return val

    for payload in (mobile_data, desktop_data):
        if not isinstance(payload, dict):
            continue
        for exp_key in ("loadingExperience", "originLoadingExperience"):
            exp = payload.get(exp_key)
            if not isinstance(exp, dict):
                continue
            inp_metric = (exp.get("metrics") or {}).get("INTERACTION_TO_NEXT_PAINT")
            if isinstance(inp_metric, dict):
                pct = inp_metric.get("percentile")
                if isinstance(pct, (int, float)) and not isinstance(pct, bool):
                    return f"{round(pct)} ms"
    return None


def _parse_psi_response(mobile_data: dict, desktop_data: dict) -> dict:
    """
    Parse both PSI responses and return a unified dict with:
    - scores: performance, seo, accessibility, best_practices (0-100)
    - core_web_vitals: lcp, fcp, cls, tbt, inp, ttfb, speed_index
    Averages mobile + desktop for a balanced score.
    """
    result: Dict[str, Any] = {
        "performance": None,
        "seo": None,
        "accessibility": None,
        "best_practices": None,
        "core_web_vitals": {},
        "available": False,
    }

    def _extract_scores(data: dict) -> dict:
        if not isinstance(data, dict):
            return {}
        lr = data.get("lighthouseResult")
        if not isinstance(lr, dict):
            return {}
        cats = lr.get("categories")
        if not isinstance(cats, dict) or not cats:
            return {}
        mapping = {
            "performance": "performance",
            "seo": "seo",
            "accessibility": "accessibility",
            "best-practices": "best_practices",
        }
        extracted: Dict[str, Optional[int]] = {}
        for psi_key, out_key in mapping.items():
            cat_obj = cats.get(psi_key)
            raw = cat_obj.get("score") if isinstance(cat_obj, dict) else None
            if isinstance(raw, (int, float)) and not isinstance(raw, bool):
                extracted[out_key] = _clamp(raw * 100)
            else:
                extracted[out_key] = None
        if not any(v is not None for v in extracted.values()):
            return {}
        return extracted

    mobile_scores = _extract_scores(mobile_data) if mobile_data else {}
    desktop_scores = _extract_scores(desktop_data) if desktop_data else {}

    if not mobile_scores and not desktop_scores:
        return result

    result["available"] = True

    # Average mobile + desktop (mobile weighted slightly more: 60/40)
    def _avg(key: str) -> Optional[int]:
        m = mobile_scores.get(key)
        d = desktop_scores.get(key)
        if m is not None and d is not None:
            return round(m * 0.6 + d * 0.4)
        return m if m is not None else d

    result["performance"] = _avg("performance")
    result["seo"] = _avg("seo")
    result["accessibility"] = _avg("accessibility")
    result["best_practices"] = _avg("best_practices")

    # Core Web Vitals from mobile (primary) or desktop fallback
    audits_mobile = (
        mobile_data.get("lighthouseResult", {}).get("audits", {})
        if isinstance(mobile_data, dict)
        else {}
    )
    audits_desktop = (
        desktop_data.get("lighthouseResult", {}).get("audits", {})
        if isinstance(desktop_data, dict)
        else {}
    )
    audits = audits_mobile or audits_desktop

    result["core_web_vitals"] = {
        "lcp": _extract_metric_display(audits, "largest-contentful-paint"),
        "fcp": _extract_metric_display(audits, "first-contentful-paint"),
        "cls": _extract_metric_display(audits, "cumulative-layout-shift"),
        "tbt": _extract_metric_display(audits, "total-blocking-time"),
        "inp": _extract_inp(mobile_data, desktop_data, [audits_mobile, audits_desktop]),
        "ttfb": _extract_metric_display(audits, "server-response-time"),
        "speed_index": _extract_metric_display(audits, "speed-index"),
    }

    return result


async def fetch_pagespeed(url: str) -> dict:
    """
    Fetch PageSpeed Insights for both mobile and desktop concurrently.
    Validates target URL against SSRF restrictions (off the event loop) before making external PSI calls.
    Results are cached for 5 minutes per URL with lock protection and in-flight deduplication.
    Returns parsed result dict (or dict with available=False on failure).
    """
    await _validate_and_resolve_url_async(url)

    cache_key = f"psi:{url}"
    with _psi_cache_lock:
        cached = _psi_cache.get(cache_key)
    if cached is not None:
        logger.info("PSI cache hit for %s", url)
        return cached

    loop = asyncio.get_running_loop()
    inflight_map = _psi_inflight.setdefault(loop, {})
    existing_fut = inflight_map.get(cache_key)
    if existing_fut is not None:
        return await asyncio.shield(existing_fut)

    leader_fut: asyncio.Future = loop.create_future()
    inflight_map[cache_key] = leader_fut
    try:
        with _psi_cache_lock:
            cached = _psi_cache.get(cache_key)
        if cached is not None:
            if not leader_fut.done():
                leader_fut.set_result(cached)
            return cached

        if not is_valid_key(PAGESPEED_API_KEY):
            logger.warning(
                "PAGESPEED_API_KEY not set — attempting unauthenticated PSI or falling back to HTML-only mode."
            )

        async with httpx.AsyncClient(follow_redirects=False) as client:
            mobile_task = _call_pagespeed(client, url, "mobile")
            desktop_task = _call_pagespeed(client, url, "desktop")
            mobile_data, desktop_data = await asyncio.gather(mobile_task, desktop_task)

        parsed = _parse_psi_response(mobile_data, desktop_data)
        if parsed["available"]:
            with _psi_cache_lock:
                _psi_cache[cache_key] = parsed
        if not leader_fut.done():
            leader_fut.set_result(parsed)
        return parsed
    except BaseException as exc:
        if not leader_fut.done():
            leader_fut.set_exception(exc)
            leader_fut.exception()
        raise
    finally:
        if inflight_map.get(cache_key) is leader_fut:
            inflight_map.pop(cache_key, None)


# ──────────────────────────────────────────────────────────────────────────────
# 3. HTML Parsing
# ──────────────────────────────────────────────────────────────────────────────

_GENERIC_LINK_TEXTS = {
    "click here", "here", "read more", "learn more", "more", "link", "this link",
}


def _find_meta_content(soup: BeautifulSoup, meta_name: str, *, use_property: bool = False) -> str:
    """Case-insensitive lookup for <meta name='...'> or <meta property='...'>."""
    pattern = re.compile(rf"^{re.escape(meta_name)}$", re.I)
    attr_key = "property" if use_property else "name"
    tag = soup.find("meta", attrs={attr_key: pattern})
    if tag is None and use_property:
        tag = soup.find("meta", attrs={"name": pattern})
    return str(tag.get("content") or "").strip() if tag else ""


def _extract_body_word_counts(soup: BeautifulSoup) -> Tuple[int, int]:
    """
    Count visible words in <body> excluding <script>/<style>/<noscript>/<template>/<svg>.
    Returns (visible_word_count, main_content_word_count) where main_content_word_count
    excludes navigation/header/footer chrome and boilerplate link dumps.
    """
    root = soup.find("body") or soup
    visible_tokens: List[str] = []
    main_tokens: List[str] = []
    skip_tags = {"script", "style", "noscript", "template", "svg"}
    chrome_tags = {"nav", "header", "footer"}

    for node in root.descendants:
        if not isinstance(node, NavigableString) or isinstance(node, Comment):
            continue
        text = str(node).strip()
        if not text:
            continue
        parent_names = {p.name.lower() for p in node.parents if getattr(p, "name", None)}
        if parent_names & skip_tags:
            continue
        words = text.split()
        visible_tokens.extend(words)
        if not (parent_names & chrome_tags):
            # Exclude bare link text outside prose/heading tags so nav dumps do not inflate word counts
            if "a" in parent_names and not (parent_names & {"p", "h1", "h2", "h3", "h4", "h5", "h6"}):
                continue
            main_tokens.extend(words)

    return len(visible_tokens), len(main_tokens)


def _is_element_html_hidden(el: Any) -> bool:
    """
    Detect explicit HTML-level hiding markers on an element or its ancestors.
    External stylesheet rules (e.g. CSS utility classes or media queries) cannot be
    computed from static HTML alone and remain unverified without browser rendering.
    """
    nodes = [el] + list(getattr(el, "parents", []) or [])
    for node in nodes:
        if not getattr(node, "name", None):
            continue
        if node.has_attr("hidden") or node.has_attr("inert"):
            return True
        if str(node.get("aria-hidden") or "").strip().lower() == "true":
            return True
        if node.name == "input" and str(node.get("type") or "").strip().lower() == "hidden":
            return True
        style_attr = str(node.get("style") or "")
        if style_attr:
            for decl in style_attr.split(";"):
                if ":" not in decl:
                    continue
                prop, val = decl.split(":", 1)
                prop = prop.strip().lower()
                val = val.strip().lower()
                if (prop == "display" and val == "none") or (prop == "visibility" and val == "hidden"):
                    return True
    return False


def _has_accessible_form_label(soup: BeautifulSoup, control: Any) -> bool:
    """Check explicit <label for>, wrapped <label>, aria-label, aria-labelledby, or title."""
    if (control.get("aria-label") or "").strip():
        return True

    labelledby = (control.get("aria-labelledby") or "").strip()
    if labelledby:
        for ref_id in labelledby.split():
            target = soup.find(id=ref_id)
            if target is not None and target.get_text(strip=True):
                return True
        return True  # explicit aria-labelledby attribute references an external/dynamic region

    wrapped_label = control.find_parent("label")
    if wrapped_label is not None and wrapped_label.get_text(strip=True):
        return True

    control_id = (control.get("id") or "").strip()
    if control_id:
        for lbl in soup.find_all("label", attrs={"for": control_id}):
            if lbl.get_text(strip=True):
                return True

    if (control.get("title") or "").strip():
        return True

    return False


def _button_has_accessible_name(soup: BeautifulSoup, btn: Any) -> bool:
    """Check whether a <button> or role='button' has a readable accessible name."""
    if btn.get_text(strip=True):
        return True
    if (btn.get("aria-label") or "").strip():
        return True
    if (btn.get("title") or "").strip():
        return True
    labelledby = (btn.get("aria-labelledby") or "").strip()
    if labelledby:
        for ref_id in labelledby.split():
            target = soup.find(id=ref_id)
            if target is not None and target.get_text(strip=True):
                return True
        return True
    for img in btn.find_all("img"):
        if (img.get("alt") or "").strip():
            return True
    for svg in btn.find_all("svg"):
        if (svg.get("aria-label") or "").strip():
            return True
        title_el = svg.find("title")
        if title_el is not None and title_el.get_text(strip=True):
            return True
    return False


def _empty_parsed_page_data(
    *,
    inspection_status: str = "empty_body",
    inspection_reason: Optional[str] = None,
    raw_bytes: int = 0,
    parse_failed: bool = False,
) -> dict:
    return {
        "title": "",
        "title_length": 0,
        "meta_description": "",
        "meta_description_length": 0,
        "has_meta_description": False,
        "has_og_tags": False,
        "has_og_image": False,
        "has_canonical": False,
        "canonical_url": "",
        "has_robots_meta": False,
        "robots_content": "",
        "is_noindex": False,
        "is_nofollow": False,
        "has_schema": False,
        "has_lang_attr": False,
        "num_images": 0,
        "num_images_missing_alt": 0,
        "num_images_empty_alt": 0,
        "num_links": 0,
        "internal_link_count": 0,
        "external_link_count": 0,
        "empty_or_placeholder_links": 0,
        "generic_anchor_links": 0,
        "num_buttons": 0,
        "buttons_missing_name": 0,
        "buttons_missing_name_hidden": 0,
        "num_cta_elements": 0,
        "h1_count": 0,
        "h2_count": 0,
        "h3_count": 0,
        "h4_count": 0,
        "skipped_heading_levels": [],
        "has_viewport_meta": False,
        "word_count": 0,
        "main_content_word_count": 0,
        "html_size_bytes": raw_bytes,
        "nav_elements": 0,
        "has_main_landmark": False,
        "has_footer": False,
        "has_header": False,
        "has_skip_links": False,
        "num_forms": 0,
        "total_form_controls": 0,
        "inputs_missing_label": 0,
        "inputs_missing_label_hidden": 0,
        "num_paragraphs": 0,
        "external_script_count": 0,
        "is_empty_html": True,
        "is_likely_csr": False,
        "parse_failed": parse_failed,
        "html_available": False,
        "html_inspection_status": inspection_status,
        "html_inspection_reason": inspection_reason,
        "_internal_link_candidates": [],
        "_asset_candidates": [],
    }


def parse_html(
    html: str,
    base_url: str = "",
    inspection_status: Optional[str] = None,
    inspection_reason: Optional[str] = None,
) -> dict:
    raw_bytes = len((html or "").encode("utf-8"))
    if inspection_status and inspection_status != "ok":
        return _empty_parsed_page_data(
            inspection_status=inspection_status,
            inspection_reason=inspection_reason or "Target HTML markup could not be inspected.",
            raw_bytes=raw_bytes,
            parse_failed=(inspection_status == "parse_error"),
        )

    try:
        soup = BeautifulSoup(html or "", "lxml")
    except Exception as exc:
        logger.warning("HTML parse failure for %s: %s", base_url, type(exc).__name__)
        return _empty_parsed_page_data(
            inspection_status="parse_error",
            inspection_reason=f"HTML parser failed ({type(exc).__name__}).",
            raw_bytes=raw_bytes,
            parse_failed=True,
        )

    title_tag = soup.find("title")
    title = title_tag.get_text(strip=True) if title_tag else ""

    meta_description = _find_meta_content(soup, "description")
    og_title = _find_meta_content(soup, "og:title", use_property=True)
    og_description = _find_meta_content(soup, "og:description", use_property=True)
    og_image = _find_meta_content(soup, "og:image", use_property=True)

    canonical_tag = None
    for link_tag in soup.find_all("link"):
        rels = link_tag.get("rel") or []
        if isinstance(rels, str):
            rels = rels.split()
        if any(str(r).strip().lower() == "canonical" for r in rels):
            canonical_tag = link_tag
            break
    canonical_url = str(canonical_tag.get("href") or "").strip() if canonical_tag else ""
    canonical_valid = bool(
        canonical_url
        and not canonical_url.lower().startswith(("javascript:", "data:", "vbscript:"))
        and (canonical_url.startswith(("http://", "https://", "/")) or "://" not in canonical_url)
    )

    robots_content = _find_meta_content(soup, "robots")
    googlebot_content = _find_meta_content(soup, "googlebot")
    combined_robots = f"{robots_content} {googlebot_content}".strip()
    robots_directives = [
        tok.strip().lower() for tok in re.split(r"[\s,]+", combined_robots) if tok.strip()
    ]
    is_noindex = "noindex" in robots_directives or "none" in robots_directives
    is_nofollow = "nofollow" in robots_directives or "none" in robots_directives

    viewport_content = _find_meta_content(soup, "viewport")
    viewport_tag = soup.find("meta", attrs={"name": re.compile(r"^viewport$", re.I)})

    html_tag = soup.find("html")
    has_lang_attr = bool(
        html_tag and ((html_tag.get("lang") or html_tag.get("xml:lang") or "").strip())
    )

    images = soup.find_all("img")
    num_images = len(images)
    # WCAG: missing `alt` attribute altogether is a failure; `alt=""` is valid decorative markup
    num_images_missing_alt = sum(1 for img in images if not img.has_attr("alt"))
    num_images_empty_alt = sum(
        1 for img in images if img.has_attr("alt") and not (img.get("alt") or "").strip()
    )

    links = soup.find_all("a")
    buttons = soup.find_all("button")
    visible_html_buttons = [btn for btn in buttons if not _is_element_html_hidden(btn)]
    input_action_btns = [
        inp
        for inp in soup.find_all("input")
        if str(inp.get("type") or "").strip().lower() in ("submit", "button")
        and not _is_element_html_hidden(inp)
    ]

    cta_count = 0
    for el in list(links) + list(visible_html_buttons):
        if _is_element_html_hidden(el):
            continue
        text = (el.get_text(" ", strip=True) or el.get("aria-label") or "").lower()
        if any(kw in text for kw in CTA_KEYWORDS):
            cta_count += 1
    for inp_btn in input_action_btns:
        btn_val = (inp_btn.get("value") or inp_btn.get("aria-label") or "").strip().lower()
        if any(kw in btn_val for kw in CTA_KEYWORDS):
            cta_count += 1

    word_count, main_content_word_count = _extract_body_word_counts(soup)

    # Heading hierarchy & order validation
    heading_tags = soup.find_all(["h1", "h2", "h3", "h4", "h5", "h6"])
    headings = {f"h{i}": 0 for i in range(1, 7)}
    heading_levels: List[int] = []
    for h in heading_tags:
        lvl = int(h.name[1])
        headings[h.name] += 1
        heading_levels.append(lvl)

    skipped_heading_levels: List[str] = []
    for prev_lvl, next_lvl in zip(heading_levels, heading_levels[1:]):
        if next_lvl > prev_lvl + 1:
            skipped_heading_levels.append(f"h{prev_lvl}->h{next_lvl}")

    # Semantic landmarks
    nav_elements = len(soup.find_all("nav")) + len(soup.find_all(attrs={"role": re.compile(r"^navigation$", re.I)}))
    has_main_landmark = bool(
        soup.find("main") or soup.find(attrs={"role": re.compile(r"^main$", re.I)})
    )
    has_footer = bool(
        soup.find("footer") or soup.find(attrs={"role": re.compile(r"^contentinfo$", re.I)})
    )
    has_header = bool(
        soup.find("header") or soup.find(attrs={"role": re.compile(r"^banner$", re.I)})
    )

    skip_links = [
        a for a in links
        if "skip" in ((a.get("href") or "") + " " + a.get_text(" ", strip=True)).lower()
    ]

    # Form control labels (input, select, textarea) — exclude HTML-hidden controls from definite failures
    forms = soup.find_all("form")
    total_form_controls = 0
    inputs_missing_label = 0
    inputs_missing_label_hidden = 0
    for ctrl in soup.find_all(["input", "select", "textarea"]):
        if ctrl.name == "input":
            inp_type = str(ctrl.get("type") or "text").strip().lower()
            if inp_type in ("submit", "button", "hidden", "image", "reset"):
                continue
        if _is_element_html_hidden(ctrl):
            if not _has_accessible_form_label(soup, ctrl):
                inputs_missing_label_hidden += 1
            continue
        total_form_controls += 1
        if not _has_accessible_form_label(soup, ctrl):
            inputs_missing_label += 1

    # Interactive button accessible name check — exclude HTML-hidden buttons from definite failures
    buttons_missing_name = sum(
        1 for btn in visible_html_buttons if not _button_has_accessible_name(soup, btn)
    )
    buttons_missing_name_hidden = sum(
        1
        for btn in buttons
        if _is_element_html_hidden(btn) and not _button_has_accessible_name(soup, btn)
    )

    # Link quality & internal/external classification
    parsed_base = urlsplit(base_url) if base_url else None
    base_host = (parsed_base.netloc or "").lower() if parsed_base else ""

    empty_or_placeholder_links = 0
    generic_anchor_links = 0
    internal_link_count = 0
    external_link_count = 0
    internal_link_candidates: List[str] = []
    seen_probe_urls = set()

    for a in links:
        href = str(a.get("href") or "").strip()
        href_lower = href.lower()
        link_text = a.get_text(" ", strip=True).lower()
        has_img_alt = any((img.get("alt") or "").strip() for img in a.find_all("img"))
        if not link_text and not has_img_alt and not (a.get("aria-label") or "").strip():
            # empty accessible anchor text without alt/aria-label
            generic_anchor_links += 1
        elif link_text in _GENERIC_LINK_TEXTS:
            generic_anchor_links += 1

        if not href or href_lower in ("#", "javascript:void(0)", "javascript:;", "javascript:void(0);"):
            if str(a.get("role") or "").lower() != "button":
                empty_or_placeholder_links += 1
            continue
        if href.startswith("#") or href_lower.startswith(("mailto:", "tel:", "data:", "javascript:")):
            continue

        if base_url:
            resolved = urljoin(base_url, href)
            p_res = urlsplit(resolved)
            if p_res.scheme in ("http", "https"):
                if p_res.netloc.lower() == base_host:
                    internal_link_count += 1
                    clean_url = resolved.split("#", 1)[0]
                    if clean_url != base_url.split("#", 1)[0] and clean_url not in seen_probe_urls:
                        seen_probe_urls.add(clean_url)
                        internal_link_candidates.append(clean_url)
                else:
                    external_link_count += 1

    # Asset URL extraction (same-origin stylesheets, scripts, images)
    asset_candidates: List[Tuple[str, str]] = []
    seen_assets = set()
    if base_url:
        asset_refs: List[Tuple[str, str]] = []
        for img in images:
            src = str(img.get("src") or "").strip()
            if src:
                asset_refs.append((src, "image"))
        for sc in soup.find_all("script"):
            src = str(sc.get("src") or "").strip()
            if src:
                asset_refs.append((src, "script"))
        for lk in soup.find_all("link"):
            rels = lk.get("rel") or []
            if isinstance(rels, str):
                rels = rels.split()
            if any(str(r).strip().lower() == "stylesheet" for r in rels):
                href = str(lk.get("href") or "").strip()
                if href:
                    asset_refs.append((href, "stylesheet"))

        for raw_ref, kind in asset_refs:
            if raw_ref.lower().startswith(("data:", "blob:", "javascript:")):
                continue
            resolved = urljoin(base_url, raw_ref).split("#", 1)[0]
            p_asset = urlsplit(resolved)
            if p_asset.scheme in ("http", "https") and p_asset.netloc.lower() == base_host:
                if resolved not in seen_assets:
                    seen_assets.add(resolved)
                    asset_candidates.append((resolved, kind))

    # Schema / structured data
    has_schema = bool(
        soup.find("script", attrs={"type": re.compile(r"^application/ld\+json$", re.I)})
    )
    paragraphs = soup.find_all("p")

    # Empty / CSR JS-rendered shell detection
    script_tags = soup.find_all("script")
    exec_scripts = [
        s for s in script_tags
        if str(s.get("type") or "").strip().lower() != "application/ld+json"
    ]
    external_scripts = sum(1 for s in exec_scripts if (s.get("src") or "").strip())
    mount_containers = [
        el
        for el in soup.find_all(id=re.compile(r"^(root|app|__next|__nuxt|svelte|mount)$", re.I))
        if len(el.get_text(strip=True)) == 0
    ]
    noscript_text = " ".join(ns.get_text(" ", strip=True).lower() for ns in soup.find_all("noscript"))
    noscript_requires_js = any(
        kw in noscript_text
        for kw in ("enable javascript", "requires javascript", "javascript is disabled", "turn on javascript")
    )

    body_challenge = _detect_bot_challenge(200, {}, html or "")
    if body_challenge:
        return _empty_parsed_page_data(
            inspection_status="bot_challenge",
            inspection_reason=body_challenge,
            raw_bytes=raw_bytes,
            parse_failed=False,
        )

    raw_non_empty = bool((html or "").strip())
    is_likely_csr = bool(
        raw_non_empty
        and (
            (len(mount_containers) > 0 and word_count < 40 and len(exec_scripts) >= 1)
            or (noscript_requires_js and word_count < 60)
            or (external_scripts >= 2 and word_count < 25 and headings["h1"] == 0 and len(paragraphs) == 0)
        )
    )
    has_zero_visible_dom = (
        word_count == 0
        and headings["h1"] == 0
        and headings["h2"] == 0
        and num_images == 0
        and len(forms) == 0
        and len(buttons) == 0
        and len(links) == 0
    )
    is_empty_html = (not raw_non_empty) or (has_zero_visible_dom and not is_likely_csr)

    resolved_status = "empty_body" if is_empty_html else "ok"
    resolved_reason = (
        inspection_reason
        or (
            "Target returned an empty or minimal HTML document with no inspectable visible body markup."
            if is_empty_html
            else None
        )
    )

    return {
        "title": title,
        "title_length": len(title),
        "meta_description": meta_description,
        "meta_description_length": len(meta_description),
        "has_meta_description": bool(meta_description),
        "has_og_tags": bool(og_title or og_description),
        "has_og_image": bool(og_image),
        "has_canonical": canonical_valid,
        "canonical_url": canonical_url,
        "has_robots_meta": bool(combined_robots),
        "robots_content": combined_robots,
        "is_noindex": is_noindex,
        "is_nofollow": is_nofollow,
        "has_schema": has_schema,
        "has_lang_attr": has_lang_attr,
        "num_images": num_images,
        "num_images_missing_alt": num_images_missing_alt,
        "num_images_empty_alt": num_images_empty_alt,
        "num_links": len(links),
        "internal_link_count": internal_link_count,
        "external_link_count": external_link_count,
        "empty_or_placeholder_links": empty_or_placeholder_links,
        "generic_anchor_links": generic_anchor_links,
        "num_buttons": len(visible_html_buttons) + len(input_action_btns),
        "buttons_missing_name": buttons_missing_name,
        "buttons_missing_name_hidden": buttons_missing_name_hidden,
        "num_cta_elements": cta_count,
        "h1_count": headings["h1"],
        "h2_count": headings["h2"],
        "h3_count": headings["h3"],
        "h4_count": headings["h4"],
        "skipped_heading_levels": skipped_heading_levels,
        "has_viewport_meta": bool(viewport_tag and viewport_content),
        "word_count": word_count,
        "main_content_word_count": main_content_word_count,
        "html_size_bytes": raw_bytes,
        "nav_elements": nav_elements,
        "has_main_landmark": has_main_landmark,
        "has_footer": has_footer,
        "has_header": has_header,
        "has_skip_links": len(skip_links) > 0,
        "num_forms": len(forms),
        "total_form_controls": total_form_controls,
        "inputs_missing_label": inputs_missing_label,
        "inputs_missing_label_hidden": inputs_missing_label_hidden,
        "num_paragraphs": len(paragraphs),
        "external_script_count": external_scripts,
        "is_empty_html": is_empty_html,
        "is_likely_csr": is_likely_csr,
        "parse_failed": False,
        "html_available": not is_empty_html,
        "html_inspection_status": resolved_status,
        "html_inspection_reason": resolved_reason,
        "_internal_link_candidates": internal_link_candidates,
        "_asset_candidates": asset_candidates,
    }


def _probe_single_resource_sync(url: str, deadline: float) -> Optional[int]:
    """
    SSRF-safe pinned HEAD (fallback Range GET on 405/501) returning HTTP status code
    or None if probe failed/timed out/blocked before a conclusive HTTP response.
    """
    current_url = url
    headers = {"User-Agent": USER_AGENT}
    for _hop in range(4):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        try:
            scheme, hostname, port, resolved_ip, request_target = _validate_and_resolve_url(current_url)
        except HTTPException:
            return None

        hop_timeout = min(RESOURCE_PROBE_TIMEOUT_SECONDS, max(0.2, deadline - time.monotonic()))
        default_port = 443 if scheme == "https" else 80
        req_headers = dict(headers)
        req_headers["Host"] = _format_host_header(hostname, port, default_port)

        pool: urllib3.HTTPConnectionPool
        if scheme == "https":
            pool = urllib3.HTTPSConnectionPool(
                host=resolved_ip,
                port=port,
                server_hostname=hostname,
                assert_hostname=hostname,
                cert_reqs="CERT_REQUIRED",
                ca_certs=certifi.where(),
                retries=False,
            )
        else:
            pool = urllib3.HTTPConnectionPool(host=resolved_ip, port=port, retries=False)

        resp = None
        try:
            resp = pool.urlopen(
                method="HEAD",
                url=request_target,
                headers=req_headers,
                redirect=False,
                preload_content=False,
                timeout=hop_timeout,
            )
            if resp.status in (405, 501):
                try:
                    resp.close()
                    resp.release_conn()
                except Exception:
                    pass
                range_headers = dict(req_headers)
                range_headers["Range"] = "bytes=0-0"
                resp = pool.urlopen(
                    method="GET",
                    url=request_target,
                    headers=range_headers,
                    redirect=False,
                    preload_content=False,
                    timeout=hop_timeout,
                )

            if resp.status in (301, 302, 303, 307, 308):
                loc = str(resp.headers.get("location") or "").strip()
                if not loc:
                    return 502
                current_url = urljoin(current_url, loc)
                continue
            return int(resp.status)
        except Exception:
            return None
        finally:
            if resp is not None:
                try:
                    resp.close()
                except Exception:
                    pass
                try:
                    resp.release_conn()
                except Exception:
                    pass
            try:
                pool.close()
            except Exception:
                pass
    return None


def _probe_internal_resources_sync(base_url: str, page_data: dict) -> Dict[str, Any]:
    """
    Probe a bounded sample of same-origin assets and internal links using SSRF-safe requests.
    Only definitive HTTP 404/410/5xx (or non-auth 4xx) errors count as broken.
    """
    assets = list(page_data.get("_asset_candidates") or [])[:4]
    links = [(u, "internal_link") for u in list(page_data.get("_internal_link_candidates") or [])[:4]]
    queue: List[Tuple[str, str]] = (assets + links)[:MAX_RESOURCE_PROBES]

    summary: Dict[str, Any] = {
        "checked_count": 0,
        "broken_internal_links": [],
        "missing_assets": [],
        "unverified_count": 0,
    }
    if not queue:
        return summary

    deadline = time.monotonic() + RESOURCE_PROBE_TOTAL_BUDGET_SECONDS
    for target_url, kind in queue:
        if time.monotonic() >= deadline:
            summary["unverified_count"] += 1
            continue
        status = _probe_single_resource_sync(target_url, deadline)
        if status is None:
            summary["unverified_count"] += 1
            continue
        summary["checked_count"] += 1
        if status == 404 or status == 410 or status >= 500:
            item = {"url": target_url, "kind": kind, "status": status}
            if kind == "internal_link":
                summary["broken_internal_links"].append(item)
            else:
                summary["missing_assets"].append(item)
        elif status >= 400 and status not in (401, 403, 405, 429):
            item = {"url": target_url, "kind": kind, "status": status}
            if kind == "internal_link":
                summary["broken_internal_links"].append(item)
            else:
                summary["missing_assets"].append(item)

    return summary


# ──────────────────────────────────────────────────────────────────────────────
# 4. HTML/SEO Score
# ──────────────────────────────────────────────────────────────────────────────

def _score_html_seo(data: dict, resource_summary: Optional[dict] = None) -> int:
    """Score SEO signals from HTML accurately (0-100), handling noindex, empty HTML, and broken internal links."""
    if data.get("is_empty_html"):
        return 0

    score = 100

    # Title (25 pts)
    title_len = data.get("title_length", 0)
    if title_len == 0:
        score -= 25
    elif not (IDEAL_TITLE_MIN <= title_len <= IDEAL_TITLE_MAX):
        score -= 4 if (30 <= title_len <= 65) else 8

    # Meta description (20 pts)
    if not data.get("has_meta_description"):
        score -= 20
    else:
        meta_len = data.get("meta_description_length", 0)
        if meta_len > 160 or meta_len < 40:
            score -= 5

    # Robots indexing directive (35 pts — critical SEO blocker)
    if data.get("is_noindex"):
        score -= 35

    # H1 (15 pts)
    h1_count = data.get("h1_count", 0)
    if h1_count == 0:
        score -= 15
    elif h1_count > 1:
        score -= 5

    # Open Graph & image preview
    if not data.get("has_og_tags"):
        score -= 5
    elif not data.get("has_og_image", True):
        score -= 2

    # Valid non-empty canonical URL (5 pts)
    if not data.get("has_canonical"):
        score -= 5

    # Schema markup (5 pts)
    if not data.get("has_schema"):
        score -= 5

    # Missing image alt attributes (excludes valid decorative alt="")
    num_images = data.get("num_images", 0)
    if num_images > 0:
        missing_ratio = data.get("num_images_missing_alt", 0) / num_images
        score -= round(missing_ratio * 10)

    # Viewport meta (10 pts)
    if not data.get("has_viewport_meta"):
        score -= 10

    # Anchor hygiene & confirmed broken internal links
    if data.get("empty_or_placeholder_links", 0) >= 3:
        score -= 3
    if data.get("generic_anchor_links", 0) >= 5:
        score -= 3

    broken_links = (resource_summary or {}).get("broken_internal_links") or []
    if broken_links:
        score -= min(10, len(broken_links) * 5)

    # Thin content penalty for non-CSR pages
    if not data.get("is_likely_csr") and data.get("main_content_word_count", data.get("word_count", 0)) < 100:
        score -= 5

    return _clamp(score)


# ──────────────────────────────────────────────────────────────────────────────
# 5. UX Heuristic Score
# ──────────────────────────────────────────────────────────────────────────────

def _compute_ux_subscores(
    data: dict,
    response_time: float,
    resource_summary: Optional[dict] = None,
) -> Dict[str, Any]:
    """Compute interpretable 0-100 UX heuristics and sub-bucket breakdowns."""
    if data.get("is_empty_html"):
        return {
            "total": 0,
            "cta": 0,
            "navigation": 0,
            "headings": 0,
            "content": 0,
            "readability": 0,
        }

    # CTA Presence (0-25)
    cta = data.get("num_cta_elements", 0)
    if cta >= 3:
        cta_score = 25
    elif cta == 2:
        cta_score = 20
    elif cta == 1:
        cta_score = 13
    else:
        cta_score = 0

    # Navigation Clarity & Link Integrity (0-20)
    nav_score = 0
    total_clickable = data.get("num_links", 0) + data.get("num_buttons", 0)
    if data.get("nav_elements", 0) >= 1:
        nav_score += 8
    if data.get("has_main_landmark"):
        nav_score += 4
    if data.get("has_header"):
        nav_score += 4
    if data.get("has_footer"):
        nav_score += 4
    if total_clickable > EXCESSIVE_LINKS:
        nav_score = max(0, nav_score - 10)
    elif total_clickable > TOO_MANY_LINKS:
        nav_score = max(0, nav_score - 5)

    res_broken = (resource_summary or {}).get("broken_internal_links") or []
    res_missing = (resource_summary or {}).get("missing_assets") or []
    if res_broken:
        nav_score = max(0, nav_score - min(6, len(res_broken) * 3))
    nav_score = min(20, nav_score)

    # Heading Hierarchy & Order (0-20)
    heading_score = 0
    h1_count = data.get("h1_count", 0)
    h2_count = data.get("h2_count", 0)
    h3_count = data.get("h3_count", 0)
    if h1_count == 1:
        heading_score += 10
    elif h1_count > 1:
        heading_score += 3
    if h2_count >= 2:
        heading_score += 6
    elif h2_count == 1:
        heading_score += 4
    if h3_count >= 1:
        heading_score += 4
    skipped = data.get("skipped_heading_levels") or []
    if skipped:
        heading_score = max(0, heading_score - min(6, len(skipped) * 3))
    heading_score = min(20, heading_score)

    # Content Structure (0-20) — excludes nav/chrome & link farms
    content_score = 0
    main_words = data.get("main_content_word_count", data.get("word_count", 0))
    if main_words >= 300:
        content_score += 10
    elif main_words >= 100:
        content_score += 6
    elif main_words >= 50:
        content_score += 2
    paragraphs = data.get("num_paragraphs", 0)
    if paragraphs >= 5:
        content_score += 5
    elif paragraphs >= 2:
        content_score += 3
    if data.get("num_images", 0) >= 1 and not res_missing:
        content_score += 5
    elif data.get("num_images", 0) >= 1:
        content_score += 2
    content_score = min(20, content_score)

    # Readability, Interactive Hygiene & Responsiveness (0-15) — no free points on blank shells
    read_score = 0
    if not data.get("is_likely_csr"):
        if data.get("has_lang_attr"):
            read_score += 3
        if data.get("has_skip_links"):
            read_score += 4
        if data.get("num_buttons", 0) > 0 and data.get("buttons_missing_name", 0) == 0:
            read_score += 3
        form_controls = data.get("total_form_controls", data.get("inputs_missing_label", 0))
        if form_controls > 0 and data.get("inputs_missing_label", 0) == 0:
            read_score += 3
        elif form_controls == 0 and main_words >= 50:
            read_score += 2
        if response_time <= SLOW_RESPONSE_THRESHOLD:
            read_score += 2
        elif response_time <= VERY_SLOW_RESPONSE_THRESHOLD:
            read_score += 1
    if res_missing:
        read_score = max(0, read_score - min(4, len(res_missing) * 2))
    read_score = min(15, read_score)

    total = _clamp(cta_score + nav_score + heading_score + content_score + read_score)
    if data.get("is_likely_csr"):
        total = min(total, 30)

    return {
        "total": total,
        "cta": cta_score,
        "navigation": nav_score,
        "headings": heading_score,
        "content": content_score,
        "readability": read_score,
    }


def _score_ux_heuristics(
    data: dict, response_time: float, resource_summary: Optional[dict] = None
) -> int:
    """Smart UX scoring based on real HTML signals. Returns 0-100."""
    return _compute_ux_subscores(data, response_time, resource_summary)["total"]


# ──────────────────────────────────────────────────────────────────────────────
# 6. HTML-only Accessibility Score  (static DOM checks when Lighthouse unavailable)
# ──────────────────────────────────────────────────────────────────────────────

def _score_html_accessibility(data: dict) -> int:
    if data.get("is_empty_html"):
        return 0

    score = 100
    num_images = data.get("num_images", 0)
    if num_images > 0:
        missing_ratio = data.get("num_images_missing_alt", 0) / num_images
        score -= round(missing_ratio * 35)
    if not data.get("has_viewport_meta"):
        score -= 15
    if not data.get("has_lang_attr", False):
        score -= 10
    if data.get("h1_count", 0) == 0 and data.get("h2_count", 0) == 0:
        score -= 10
    elif data.get("h1_count", 0) == 0:
        score -= 5
    skipped = data.get("skipped_heading_levels") or []
    if skipped:
        score -= min(10, len(skipped) * 5)
    if data.get("inputs_missing_label", 0) > 0:
        score -= min(20, data["inputs_missing_label"] * 5)
    if data.get("buttons_missing_name", 0) > 0:
        score -= min(15, data["buttons_missing_name"] * 5)
    if not data.get("has_skip_links") and data.get("nav_elements", 0) > 0:
        score -= 5
    if not data.get("has_main_landmark") and data.get("word_count", 0) > 30:
        score -= 5

    result = _clamp(score)
    if data.get("is_likely_csr"):
        result = min(result, 45)
    return result


# ──────────────────────────────────────────────────────────────────────────────
# 7. Final Score Computation & Transparent Breakdown
# ──────────────────────────────────────────────────────────────────────────────

def _is_html_inspection_ok(page_data: dict) -> bool:
    status = page_data.get("html_inspection_status")
    if status is not None:
        return status == "ok" and not page_data.get("is_empty_html") and not page_data.get("parse_failed")
    return bool(page_data.get("html_available", not page_data.get("is_empty_html")))


def _build_limitations(page_data: dict, psi: dict, resource_summary: Optional[dict] = None) -> List[str]:
    psi_available = bool(psi and psi.get("available"))
    html_ok = _is_html_inspection_ok(page_data)
    html_status = page_data.get("html_inspection_status") or ("ok" if html_ok else "empty_body")
    html_reason = page_data.get("html_inspection_reason")
    limits: List[str] = []

    if not html_ok:
        if html_status == "bot_challenge":
            limits.append(
                f"Direct HTML inspection was blocked or challenged ({html_reason or 'WAF / bot protection'}). "
                "Structural HTML elements were marked unavailable rather than missing, and missing-HTML penalties were withheld."
            )
        elif html_status in ("http_error", "fetch_error", "parse_error"):
            limits.append(
                f"HTML inspection could not complete ({html_reason or html_status}). "
                "Structural HTML elements were marked unavailable rather than missing, and missing-HTML penalties were withheld."
            )
        else:
            limits.append(
                "Target returned an empty or minimal HTML document; scores reflect absence of inspectable markup."
            )
    if page_data.get("is_likely_csr"):
        limits.append(
            "Page appears JavaScript-rendered (CSR SPA shell with minimal initial HTML). Static HTML inspection cannot observe post-hydration content, CTAs, headings, or links."
        )

    if not psi_available:
        limits.append(
            "Google PageSpeed Insights did not run; Performance is estimated from HTML download speed and payload size only, and Core Web Vitals (LCP, FCP, CLS, TBT, INP, TTFB) were not measured."
        )
        limits.append(
            "Rendered visual contrast, computed CSS layout, mobile tap-target spacing, and client-side JS runtime errors could not be measured in HTML-only mode."
        )
    else:
        cwv = psi.get("core_web_vitals") or {}
        missing_cwvs = [k.upper() for k in ("lcp", "fcp", "cls", "tbt", "inp", "ttfb") if not cwv.get(k)]
        if missing_cwvs:
            limits.append(
                f"Lighthouse/CrUX did not report some Core Web Vitals for this URL ({', '.join(missing_cwvs)}); missing metrics are omitted rather than estimated."
            )

    limits.append(
        "UX, heading, landmark, and form-label checks inspect static HTML only and do not verify live keyboard navigation, focus rings, or runtime JS event behavior."
    )

    hidden_inputs = page_data.get("inputs_missing_label_hidden", 0)
    hidden_buttons = page_data.get("buttons_missing_name_hidden", 0)
    if hidden_inputs > 0 or hidden_buttons > 0:
        limits.append(
            f"Static HTML inspection excluded {hidden_inputs} HTML-hidden form control(s) and {hidden_buttons} HTML-hidden button(s) from accessibility failures; remaining non-hidden controls without explicit HTML hiding cannot have CSS display/visibility verified without a browser."
        )
    elif page_data.get("inputs_missing_label", 0) > 0 or page_data.get("buttons_missing_name", 0) > 0:
        limits.append(
            "Static HTML inspection flags non-hidden controls lacking labels/names as visibility-unverified because external stylesheet rules (e.g., collapsed menus or display:none classes) are not computed."
        )

    if psi_available:
        limits.append(
            "Google PageSpeed / Lighthouse scores measure automated load performance and audit checks for this tested URL run only — high scores do not guarantee the entire website is defect-free."
        )

    checked = (resource_summary or {}).get("checked_count", 0)
    unverified = (resource_summary or {}).get("unverified_count", 0)
    if checked or unverified:
        limits.append(
            f"Link/asset verification checked a bounded sample of up to {MAX_RESOURCE_PROBES} same-origin resources ({checked} verified, {unverified} timed out/blocked/unverified), not a full-site crawl."
        )
    else:
        limits.append(
            "External links and off-origin resources were not crawled; only static link attributes on this single URL were inspected."
        )

    return limits


def _build_analysis_metadata(
    page_data: dict,
    psi: dict,
    scores: dict,
    resource_summary: Optional[dict] = None,
) -> Dict[str, Any]:
    response_time = float(page_data.get("response_time", 0.0) or 0.0)
    psi_available = bool(psi and psi.get("available"))
    html_ok = _is_html_inspection_ok(page_data)
    html_status = page_data.get("html_inspection_status") or ("ok" if html_ok else "empty_body")
    html_reason = page_data.get("html_inspection_reason")

    ux_subs = _compute_ux_subscores(page_data, response_time, resource_summary) if html_ok else None
    html_seo = _score_html_seo(page_data, resource_summary) if html_ok else None
    res_summary = resource_summary or {
        "checked_count": 0,
        "broken_internal_links": [],
        "missing_assets": [],
        "unverified_count": 0,
    }

    if psi_available and psi.get("performance") is not None:
        perf_basis = "measured_lighthouse"
        perf_note = (
            "Measured by Google PageSpeed Insights / Lighthouse (60% mobile, 40% desktop) on this tested URL run "
            "— reflects automated load/audit signals, not proof the entire site is defect-free."
        )
    elif not html_ok:
        perf_basis = "empty_document"
        perf_note = html_reason or "HTML markup could not be inspected; real browser performance cannot be verified."
    elif page_data.get("is_likely_csr"):
        perf_basis = "csr_static_shell_estimate"
        perf_note = "Estimated from initial HTML shell transfer only and capped because JS bundle execution was not measured."
    else:
        perf_basis = "html_response_estimate"
        perf_note = f"Estimated from static HTML fetch time ({response_time:.2f}s) and payload ({page_data.get('html_size_bytes', 0)} bytes); does not measure browser rendering or JS execution."

    a11y_basis = (
        "measured_lighthouse"
        if (psi_available and psi.get("accessibility") is not None)
        else ("html_unavailable" if not html_ok else "html_static_audit")
    )
    if psi_available and psi.get("seo") is not None:
        seo_basis = "blended_lighthouse_and_html" if html_ok else "measured_lighthouse_html_unavailable"
    else:
        seo_basis = "html_unavailable" if not html_ok else "html_static_audit"

    if not html_ok:
        page_type = "empty_html" if html_status == "empty_body" else html_status
        render_note = html_reason or "Target HTML markup could not be inspected cleanly."
    elif page_data.get("is_likely_csr"):
        page_type = "csr_js_shell"
        render_note = "Client-side JavaScript SPA shell detected; static HTML contains minimal rendered content."
    else:
        page_type = "static_or_ssr_html"
        render_note = "Server-rendered or static HTML markup detected."

    if not html_ok and psi_available:
        ux_basis = "measured_only_html_unavailable"
        ux_formula = "(0.25*accessibility + 0.20*performance + 0.10*seo) / 0.55"
        ux_note = (
            "HTML UX heuristics unavailable because HTML inspection failed or returned no inspectable markup; "
            "composite re-weighted over measured PageSpeed categories without applying a false 0 HTML penalty."
        )
    elif not html_ok:
        ux_basis = "html_unavailable"
        ux_formula = "0.45*ux_heuristics + 0.25*accessibility + 0.20*performance + 0.10*seo"
        ux_note = html_reason or "Both HTML inspection and PageSpeed measurements were unavailable."
    else:
        ux_basis = "measured_plus_html_heuristics" if psi_available else "html_heuristics_estimate"
        ux_formula = "0.45*ux_heuristics + 0.25*accessibility + 0.20*performance + 0.10*seo"
        ux_note = None

    score_breakdown = {
        "ux_score": {
            "score": scores["ux_score"],
            "available": html_ok or psi_available,
            "basis": ux_basis,
            "formula": ux_formula,
            "ux_heuristics": ux_subs["total"] if ux_subs else None,
            "subscores": ux_subs,
            "note": ux_note,
        },
        "performance": {
            "score": scores["performance"],
            "available": bool(psi_available and psi.get("performance") is not None) or html_ok,
            "basis": perf_basis,
            "note": perf_note,
        },
        "accessibility": {
            "score": scores["accessibility"],
            "available": a11y_basis != "html_unavailable",
            "basis": a11y_basis,
            "note": (
                "Measured by Google Lighthouse accessibility audit."
                if a11y_basis == "measured_lighthouse"
                else (
                    "HTML inspection unavailable; Accessibility could not be audited from static HTML."
                    if a11y_basis == "html_unavailable"
                    else "Static HTML audit (alt attributes, form/button labels, lang, headings, landmarks); contrast and keyboard focus require browser rendering."
                )
            ),
        },
        "seo": {
            "score": scores["seo"],
            "available": seo_basis != "html_unavailable",
            "basis": seo_basis,
            "html_seo_score": html_seo,
            "psi_seo_score": psi.get("seo") if psi_available else None,
            "note": (
                "50% Google Lighthouse SEO + 50% static HTML SEO audit (title, meta, robots/noindex, canonical, headings, links)."
                if seo_basis == "blended_lighthouse_and_html"
                else (
                    "Measured by Google Lighthouse SEO audit only; HTML SEO elements were not inspectable and were not penalized as 0."
                    if seo_basis == "measured_lighthouse_html_unavailable"
                    else (
                        "HTML inspection unavailable; static HTML SEO audit could not run."
                        if seo_basis == "html_unavailable"
                        else "Static HTML SEO audit (title, meta description, robots/noindex, canonical URL, headings, OG, schema, internal links)."
                    )
                )
            ),
        },
    }

    diagnostics = {
        "page_type": page_type,
        "render_mode_note": render_note,
        "html_available": html_ok,
        "html_inspection_status": html_status,
        "html_inspection_reason": html_reason,
        "http_status": page_data.get("http_status"),
        "final_url": page_data.get("final_url"),
        "content_type": page_data.get("content_type"),
        "byte_size": page_data.get("byte_size", page_data.get("html_size_bytes", 0)),
        "redirect_count": page_data.get("redirect_count", 0),
        "is_empty_html": bool(page_data.get("is_empty_html")),
        "is_likely_csr": bool(page_data.get("is_likely_csr")),
        "response_time_seconds": round(response_time, 3),
        "html_size_bytes": page_data.get("html_size_bytes", 0),
        "title_length": page_data.get("title_length", 0),
        "meta_description_length": page_data.get("meta_description_length", 0),
        "has_meta_description": bool(page_data.get("has_meta_description")),
        "has_canonical": bool(page_data.get("has_canonical")),
        "canonical_url": page_data.get("canonical_url") or None,
        "robots_content": page_data.get("robots_content") or None,
        "is_noindex": bool(page_data.get("is_noindex")),
        "is_nofollow": bool(page_data.get("is_nofollow")),
        "has_og_tags": bool(page_data.get("has_og_tags")),
        "has_og_image": bool(page_data.get("has_og_image")),
        "has_schema": bool(page_data.get("has_schema")),
        "has_viewport_meta": bool(page_data.get("has_viewport_meta")),
        "has_lang_attr": bool(page_data.get("has_lang_attr")),
        "h1_count": page_data.get("h1_count", 0),
        "h2_count": page_data.get("h2_count", 0),
        "skipped_heading_levels": list(page_data.get("skipped_heading_levels") or []),
        "word_count": page_data.get("word_count", 0),
        "main_content_word_count": page_data.get("main_content_word_count", 0),
        "num_images": page_data.get("num_images", 0),
        "num_images_missing_alt": page_data.get("num_images_missing_alt", 0),
        "num_images_empty_alt": page_data.get("num_images_empty_alt", 0),
        "total_form_controls": page_data.get("total_form_controls", 0),
        "inputs_missing_label": page_data.get("inputs_missing_label", 0),
        "inputs_missing_label_hidden": page_data.get("inputs_missing_label_hidden", 0),
        "buttons_missing_name": page_data.get("buttons_missing_name", 0),
        "buttons_missing_name_hidden": page_data.get("buttons_missing_name_hidden", 0),
        "control_visibility_unverified": bool(
            page_data.get("inputs_missing_label", 0) > 0
            or page_data.get("buttons_missing_name", 0) > 0
            or page_data.get("inputs_missing_label_hidden", 0) > 0
            or page_data.get("buttons_missing_name_hidden", 0) > 0
        ),
        "num_cta_elements": page_data.get("num_cta_elements", 0),
        "nav_elements": page_data.get("nav_elements", 0),
        "has_main_landmark": bool(page_data.get("has_main_landmark")),
        "has_skip_links": bool(page_data.get("has_skip_links")),
        "internal_link_count": page_data.get("internal_link_count", 0),
        "external_link_count": page_data.get("external_link_count", 0),
        "empty_or_placeholder_links": page_data.get("empty_or_placeholder_links", 0),
        "generic_anchor_links": page_data.get("generic_anchor_links", 0),
        "external_script_count": page_data.get("external_script_count", 0),
        "resources_checked": res_summary.get("checked_count", 0),
        "resources_unverified": res_summary.get("unverified_count", 0),
        "broken_internal_links": list(res_summary.get("broken_internal_links") or []),
        "missing_assets": list(res_summary.get("missing_assets") or []),
    }

    limitations = _build_limitations(page_data, psi, res_summary)
    return {
        "score_breakdown": score_breakdown,
        "diagnostics": diagnostics,
        "limitations": limitations,
    }


def calculate_scores(
    page_data: dict,
    psi: dict,
    resource_summary: Optional[dict] = None,
) -> dict:
    """
    Rebalanced transparent scoring:
      - UX heuristics act as primary UX driver (45%) alongside Accessibility (25%),
        Performance (20%), and SEO (10%) consistently across PSI and HTML-only modes.
      - When direct HTML inspection is unavailable (e.g., WAF/bot challenge, 403/503,
        parse error) while PageSpeed Insights telemetry succeeded, PageSpeed scores are
        preserved cleanly and unavailable HTML subscores are excluded rather than treated
        as 0% failures.
    """
    response_time = float(page_data.get("response_time", 0) or 0)
    psi_available = bool(psi and psi.get("available"))
    html_ok = _is_html_inspection_ok(page_data)

    if not html_ok and not psi_available:
        return {"ux_score": 0, "accessibility": 0, "performance": 0, "seo": 0}

    if not html_ok and psi_available:
        performance = _clamp(psi["performance"]) if psi.get("performance") is not None else 0
        accessibility = _clamp(psi["accessibility"]) if psi.get("accessibility") is not None else 0
        seo = _clamp(psi["seo"]) if psi.get("seo") is not None else 0
        # Re-normalize remaining telemetry weights (0.25 + 0.20 + 0.10 = 0.55) cleanly without 0-HTML penalty
        ux_score = _clamp(round((0.25 * accessibility + 0.20 * performance + 0.10 * seo) / 0.55))
        return {
            "ux_score": ux_score,
            "accessibility": accessibility,
            "performance": performance,
            "seo": seo,
        }

    html_seo = _score_html_seo(page_data, resource_summary)
    ux_heuristics = _score_ux_heuristics(page_data, response_time, resource_summary)
    html_accessibility = _score_html_accessibility(page_data)

    # Compute HTML-only fallback performance estimate
    if page_data.get("is_empty_html"):
        html_performance = 0
    else:
        size_penalty = 15 if page_data.get("html_size_bytes", 0) > 500_000 else 0
        missing_assets = (resource_summary or {}).get("missing_assets") or []
        asset_penalty = min(10, len(missing_assets) * 5)
        if response_time > VERY_SLOW_RESPONSE_THRESHOLD:
            html_performance = _clamp(100 - 40 - size_penalty - asset_penalty)
        elif response_time > SLOW_RESPONSE_THRESHOLD:
            html_performance = _clamp(100 - 20 - size_penalty - asset_penalty)
        else:
            html_performance = _clamp(100 - size_penalty - asset_penalty)
        if page_data.get("is_likely_csr"):
            html_performance = min(html_performance, 55)

    if psi_available:
        performance = (
            _clamp(psi["performance"])
            if psi.get("performance") is not None
            else html_performance
        )
        seo = (
            _clamp(round(psi["seo"] * 0.5 + html_seo * 0.5))
            if psi.get("seo") is not None
            else html_seo
        )
        accessibility = (
            _clamp(psi["accessibility"])
            if psi.get("accessibility") is not None
            else html_accessibility
        )
    else:
        performance = html_performance
        seo = html_seo
        accessibility = html_accessibility

    ux_score = _clamp(
        round(0.45 * ux_heuristics + 0.25 * accessibility + 0.20 * performance + 0.10 * seo)
    )

    return {
        "ux_score": ux_score,
        "accessibility": accessibility,
        "performance": performance,
        "seo": seo,
    }


# ──────────────────────────────────────────────────────────────────────────────
# 8. AI Suggestions via Claude  (async, falls back to rule-based)
# ──────────────────────────────────────────────────────────────────────────────

def _log_ai_event(level: int, event: str, **fields: Any) -> None:
    """Emit a structured JSON log event for AI suggestion provenance and failures."""
    payload = {"event": event, **fields}
    logger.log(level, "AI_EVENT %s", json.dumps(payload, default=str))


async def generate_ai_suggestions(
    url: str,
    page_data: dict,
    psi: dict,
    scores: dict,
    resource_summary: Optional[dict] = None,
) -> Tuple[List[Suggestion], str]:
    """
    Use Claude to generate contextual, actionable suggestions.
    Returns (suggestions, suggestion_source) where suggestion_source is one of:
      - "claude_ai"
      - "rule_based_unconfigured"
      - "rule_based_fallback"
    """
    if not _is_html_inspection_ok(page_data):
        # Never send empty/0-byte HTML counts (title=0, h1=0, cta=0) to Claude when HTML inspection failed/blocked
        rule_source = "rule_based_fallback" if is_valid_key(ANTHROPIC_API_KEY) else "rule_based_unconfigured"
        return _rule_based_suggestions(page_data, psi, scores, resource_summary), rule_source

    if not is_valid_key(ANTHROPIC_API_KEY):
        _log_ai_event(
            logging.INFO,
            "ai.suggestions.fallback_unconfigured",
            url=url,
            reason="ANTHROPIC_API_KEY missing or placeholder",
        )
        return _rule_based_suggestions(page_data, psi, scores, resource_summary), "rule_based_unconfigured"

    cwv = psi.get("core_web_vitals", {}) if psi else {}
    psi_available = bool(psi and psi.get("available"))
    res = resource_summary or {}
    broken_links = res.get("broken_internal_links") or []
    missing_assets = res.get("missing_assets") or []
    prompt = f"""You are an expert UX engineer and web performance specialist.
Analyze the following inspected data for: {url}

DATA PROVENANCE:
- Performance & CWV basis: {'Measured by Google PageSpeed Insights' if psi_available else 'HTML-only estimate (no real browser CWV measurement)'}
- Empty HTML detected: {page_data.get('is_empty_html', False)}
- Client-side JS-rendered shell suspected: {page_data.get('is_likely_csr', False)}

SCORES:
- Performance: {scores['performance']}/100
- SEO: {scores['seo']}/100
- Accessibility: {scores['accessibility']}/100
- UX Score: {scores['ux_score']}/100

CORE WEB VITALS (N/A = Not measured):
- LCP (Largest Contentful Paint): {cwv.get('lcp') or 'N/A'}
- FCP (First Contentful Paint): {cwv.get('fcp') or 'N/A'}
- CLS (Cumulative Layout Shift): {cwv.get('cls') or 'N/A'}
- TBT (Total Blocking Time): {cwv.get('tbt') or 'N/A'}
- INP (Interaction to Next Paint): {cwv.get('inp') or 'N/A'}
- TTFB (Time to First Byte): {cwv.get('ttfb') or 'N/A'}

HTML STRUCTURE SIGNALS:
- Page title length: {page_data.get('title_length', 0)} characters (ideal: 50-60)
- Has meta description: {page_data.get('has_meta_description', False)} (length: {page_data.get('meta_description_length', 0)})
- Robots noindex detected: {page_data.get('is_noindex', False)}
- H1 count: {page_data.get('h1_count', 0)} (should be exactly 1)
- H2 count: {page_data.get('h2_count', 0)}
- Skipped heading levels: {page_data.get('skipped_heading_levels', [])}
- Has <html lang>: {page_data.get('has_lang_attr', False)}
- Images total: {page_data.get('num_images', 0)}, missing alt attribute: {page_data.get('num_images_missing_alt', 0)}
- CTA elements found: {page_data.get('num_cta_elements', 0)}
- Navigation elements: {page_data.get('nav_elements', 0)}
- Has valid canonical URL: {page_data.get('has_canonical', False)}
- Has OG tags: {page_data.get('has_og_tags', False)}, has og:image: {page_data.get('has_og_image', False)}
- Has structured data (schema): {page_data.get('has_schema', False)}
- Word count: {page_data.get('word_count', 0)} (main content words excluding nav chrome: {page_data.get('main_content_word_count', page_data.get('word_count', 0))})
- Forms: {page_data.get('num_forms', 0)}, non-hidden unlabeled form controls (visibility unverified without CSS): {page_data.get('inputs_missing_label', 0)} (HTML-hidden excluded: {page_data.get('inputs_missing_label_hidden', 0)}), non-hidden buttons missing accessible name (visibility unverified without CSS): {page_data.get('buttons_missing_name', 0)} (HTML-hidden excluded: {page_data.get('buttons_missing_name_hidden', 0)})
- Has skip navigation links: {page_data.get('has_skip_links', False)}
- Broken internal links confirmed (sample): {len(broken_links)}
- Missing assets confirmed (sample): {len(missing_assets)}

Generate up to 6 specific, actionable improvement suggestions.
Do NOT invent or assume measurements that show N/A above.
Return ONLY a valid JSON array (no other text) in this format:
[
  {{
    "title": "Short action title (max 8 words)",
    "description": "Specific, detailed explanation of the issue and how to fix it. Reference actual data above where relevant.",
    "priority": "High"
  }}
]
Priority must be exactly "High", "Medium", or "Low".
Order by priority: High first, then Medium, then Low.
Do NOT include generic advice. Base every suggestion on the actual data provided."""

    model_name = "claude-3-haiku-20240307"
    started = time.perf_counter()

    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                "https://api.anthropic.com/v1/messages",
                headers={
                    "x-api-key": ANTHROPIC_API_KEY,
                    "anthropic-version": "2023-06-01",
                    "content-type": "application/json",
                },
                json={
                    "model": model_name,
                    "max_tokens": 1024,
                    "messages": [{"role": "user", "content": prompt}],
                },
                timeout=30,
            )
    except httpx.TimeoutException as exc:
        elapsed_ms = round((time.perf_counter() - started) * 1000)
        _log_ai_event(
            logging.WARNING,
            "ai.suggestions.provider_error",
            url=url,
            model=model_name,
            error_kind="timeout",
            latency_ms=elapsed_ms,
            detail=str(exc),
        )
        return _rule_based_suggestions(page_data, psi, scores, resource_summary), "rule_based_fallback"
    except httpx.RequestError as exc:
        elapsed_ms = round((time.perf_counter() - started) * 1000)
        _log_ai_event(
            logging.WARNING,
            "ai.suggestions.provider_error",
            url=url,
            model=model_name,
            error_kind="network_error",
            latency_ms=elapsed_ms,
            detail=str(exc),
        )
        return _rule_based_suggestions(page_data, psi, scores, resource_summary), "rule_based_fallback"

    elapsed_ms = round((time.perf_counter() - started) * 1000)

    if response.is_error:
        err_type = None
        err_msg = None
        req_id = None
        try:
            err_json = response.json()
            err_obj = err_json.get("error") if isinstance(err_json, dict) else None
            if isinstance(err_obj, dict):
                err_type = err_obj.get("type")
                err_msg = err_obj.get("message")
            req_id = err_json.get("request_id") if isinstance(err_json, dict) else None
        except Exception:
            err_msg = response.text[:300]
        _log_ai_event(
            logging.WARNING,
            "ai.suggestions.provider_error",
            url=url,
            model=model_name,
            error_kind="http_status",
            http_status=response.status_code,
            anthropic_error_type=err_type,
            anthropic_error_message=err_msg,
            request_id=req_id,
            latency_ms=elapsed_ms,
        )
        return _rule_based_suggestions(page_data, psi, scores, resource_summary), "rule_based_fallback"

    try:
        resp_json = response.json()
        content_blocks = resp_json.get("content") or []
        text_parts = [
            b.get("text", "")
            for b in content_blocks
            if isinstance(b, dict) and b.get("type") == "text"
        ]
        content = "\n".join(text_parts).strip()
        if not content:
            raise ValueError("Empty text content in Claude response")

        # Parse JSON array from Claude's response
        start_idx = content.find("[")
        end_idx = content.rfind("]") + 1
        if start_idx == -1 or end_idx == 0:
            raise ValueError("No JSON array found in Claude response")

        suggestions_raw = json.loads(content[start_idx:end_idx])
        if not isinstance(suggestions_raw, list) or not suggestions_raw:
            raise ValueError("Parsed Claude response is not a non-empty JSON list")

        suggestions: List[Suggestion] = []
        for s in suggestions_raw[:8]:
            if not isinstance(s, dict):
                continue
            title = str(s.get("title") or "").strip()
            description = str(s.get("description") or "").strip()
            if not title:
                continue
            priority = s.get("priority", "Medium")
            if priority not in ("High", "Medium", "Low"):
                priority = "Medium"
            suggestions.append(Suggestion(
                title=title,
                description=description,
                priority=priority,
            ))

        if not suggestions:
            raise ValueError("No valid Suggestion items extracted from Claude response")

        usage = resp_json.get("usage") if isinstance(resp_json, dict) else {}
        _log_ai_event(
            logging.INFO,
            "ai.suggestions.success",
            url=url,
            model=resp_json.get("model", model_name),
            latency_ms=elapsed_ms,
            input_tokens=usage.get("input_tokens") if isinstance(usage, dict) else None,
            output_tokens=usage.get("output_tokens") if isinstance(usage, dict) else None,
            suggestions_count=len(suggestions),
        )
        return suggestions, "claude_ai"

    except Exception as exc:
        _log_ai_event(
            logging.WARNING,
            "ai.suggestions.invalid_response",
            url=url,
            model=model_name,
            latency_ms=elapsed_ms,
            error_type=type(exc).__name__,
            detail=str(exc),
        )
        return _rule_based_suggestions(page_data, psi, scores, resource_summary), "rule_based_fallback"


def _rule_based_suggestions(
    page_data: dict,
    psi: dict,
    scores: dict,
    resource_summary: Optional[dict] = None,
) -> List[Suggestion]:
    """
    Deterministic rule-based diagnostics — contextual, honest about static HTML limits,
    and aligned with Phase 3 SEO, Accessibility, Performance, and UX checks.
    """
    suggestions: List[Suggestion] = []
    psi_available = bool(psi and psi.get("available"))
    cwv = psi.get("core_web_vitals", {}) if psi_available else {}
    res = resource_summary or {}
    html_ok = _is_html_inspection_ok(page_data)
    html_status = page_data.get("html_inspection_status") or ("ok" if html_ok else "empty_body")
    html_reason = page_data.get("html_inspection_reason")

    if not html_ok:
        if html_status == "bot_challenge":
            suggestions.append(Suggestion(
                title="HTML inspection blocked by bot protection or challenge",
                description=(
                    f"{html_reason or 'Target server returned an anti-bot or JavaScript challenge page.'} "
                    "HTML elements (title, headings, navigation, CTAs, metadata) could not be inspected and were not flagged as missing."
                ),
                priority="High",
            ))
        elif html_status == "parse_error":
            suggestions.append(Suggestion(
                title="HTML document could not be parsed",
                description=(
                    f"{html_reason or 'Static HTML parser encountered invalid or corrupted markup.'} "
                    "Structural HTML recommendations were suppressed until valid markup can be inspected."
                ),
                priority="High",
            ))
        elif html_status in ("http_error", "fetch_error"):
            suggestions.append(Suggestion(
                title="HTML inspection failed (target markup unavailable)",
                description=(
                    f"{html_reason or 'Failed to retrieve HTML markup from the target server.'} "
                    "Missing-element recommendations were suppressed; PageSpeed telemetry below reflects measured browser runs where available."
                ),
                priority="High",
            ))
        else:
            suggestions.append(Suggestion(
                title="Empty or minimal HTML returned",
                description=(
                    "The target returned an empty or minimal HTML document with no inspectable content. "
                    "Verify the endpoint serves complete HTML and does not block requests or rely solely on a blank error shell."
                ),
                priority="High",
            ))

        # Only append verified PageSpeed / CWV recommendations; NEVER infer missing title/H1/canonical/CTA/images
        if psi_available:
            if scores["performance"] < 50:
                lcp_val = cwv.get("lcp")
                perf_desc = (
                    f"Performance score is {scores['performance']}/100. LCP is {lcp_val} — aim for under 2.5s. Optimize images, enable compression, and defer non-critical JS."
                    if lcp_val
                    else f"Performance score is {scores['performance']}/100 (measured via PageSpeed Insights). Optimize images, enable compression, and defer non-critical JS."
                )
                suggestions.append(Suggestion(
                    title="Fix poor page performance",
                    description=perf_desc,
                    priority="High",
                ))
            elif scores["performance"] < 75:
                suggestions.append(Suggestion(
                    title="Improve page load performance",
                    description=(
                        f"Performance score is {scores['performance']}/100. Use lazy loading, minify CSS/JS, "
                        "and consider a CDN to improve Core Web Vitals."
                    ),
                    priority="Medium",
                ))
            cls_val = _parse_float(cwv.get("cls"))
            if cls_val is not None and cls_val > 0.1:
                suggestions.append(Suggestion(
                    title="Fix layout shift (CLS)",
                    description=(
                        f"Cumulative Layout Shift is {cwv['cls']} — above the 0.1 threshold. "
                        "Reserve explicit width/height space for images, ads, and embeds to prevent content jumping."
                    ),
                    priority="High" if cls_val > 0.25 else "Medium",
                ))
            tbt_ms = _parse_ms(cwv.get("tbt"))
            if tbt_ms is not None and tbt_ms > 200:
                suggestions.append(Suggestion(
                    title="Reduce Total Blocking Time",
                    description=(
                        f"Total Blocking Time is {cwv['tbt']} (target: <= 200 ms). "
                        "Break up long JavaScript tasks, use Web Workers, and defer third-party scripts to improve interactivity."
                    ),
                    priority="High" if tbt_ms > 600 else "Medium",
                ))
            inp_ms = _parse_ms(cwv.get("inp"))
            if inp_ms is not None and inp_ms > 200:
                suggestions.append(Suggestion(
                    title="Improve Interaction to Next Paint (INP)",
                    description=(
                        f"INP is {cwv['inp']} (target: <= 200 ms). "
                        "Reduce main-thread event handler work, yield during long tasks, and simplify DOM updates."
                    ),
                    priority="High" if inp_ms > 500 else "Medium",
                ))
        return suggestions[:10]

    if page_data.get("is_likely_csr"):
        suggestions.append(Suggestion(
            title="JavaScript-rendered SPA limits static inspection",
            description=(
                "Initial HTML appears to be a client-side JavaScript app shell (minimal DOM content before hydration). "
                "Static HTML analysis cannot observe post-JS content; consider SSR or pre-rendering for faster first paint and reliable search indexing."
            ),
            priority="High",
        ))

    if page_data.get("is_noindex"):
        suggestions.append(Suggestion(
            title="Remove noindex directive if page should rank",
            description=(
                f"Detected a noindex/none robots meta directive ({page_data.get('robots_content')}). "
                "Search engines will exclude this page from search results unless intentional."
            ),
            priority="High",
        ))

    broken_links = res.get("broken_internal_links") or []
    if broken_links:
        sample = ", ".join(f"{b['url']} (HTTP {b['status']})" for b in broken_links[:2])
        suggestions.append(Suggestion(
            title="Fix broken internal links",
            description=(
                f"Confirmed {len(broken_links)} broken internal link(s) in the inspected sample: {sample}. "
                "Update or redirect broken targets to preserve navigation trust and crawlability."
            ),
            priority="High",
        ))

    missing_assets = res.get("missing_assets") or []
    if missing_assets:
        sample = ", ".join(f"{a['url']} (HTTP {a['status']})" for a in missing_assets[:2])
        suggestions.append(Suggestion(
            title="Restore missing CSS, JS, or image assets",
            description=(
                f"Confirmed {len(missing_assets)} missing same-origin asset(s) in the inspected sample: {sample}. "
                "Broken sub-resources degrade layout, interactivity, and visual polish."
            ),
            priority="High",
        ))

    # Performance / Core Web Vitals
    if scores["performance"] < 50:
        lcp_val = cwv.get("lcp")
        if lcp_val:
            perf_desc = (
                f"Performance score is {scores['performance']}/100. LCP is {lcp_val} — aim for under 2.5s. "
                "Optimize images (use WebP/AVIF), enable compression, and defer non-critical JS."
            )
        elif psi_available:
            perf_desc = (
                f"Performance score is {scores['performance']}/100 (LCP measurement was unavailable from PageSpeed Insights). "
                "Optimize images (use WebP/AVIF), enable compression, and defer non-critical JS."
            )
        else:
            perf_desc = (
                f"Estimated HTML performance score is {scores['performance']}/100 (PageSpeed Insights unavailable). "
                "Reduce server response time, compress HTML/assets, and defer non-critical JS."
            )
        suggestions.append(Suggestion(
            title="Fix poor page performance",
            description=perf_desc,
            priority="High",
        ))
    elif scores["performance"] < 75:
        if psi_available:
            med_desc = (
                f"Performance score is {scores['performance']}/100. Use lazy loading, minify CSS/JS, "
                "and consider a CDN to improve Core Web Vitals."
            )
        else:
            med_desc = (
                f"Estimated HTML performance score is {scores['performance']}/100 (PageSpeed Insights unavailable). "
                "Reduce server response time, enable compression, and use a CDN."
            )
        suggestions.append(Suggestion(
            title="Improve page load performance",
            description=med_desc,
            priority="Medium",
        ))

    cls_val = _parse_float(cwv.get("cls"))
    if cls_val is not None and cls_val > 0.1:
        suggestions.append(Suggestion(
            title="Fix layout shift (CLS)",
            description=(
                f"Cumulative Layout Shift is {cwv['cls']} — above the 0.1 threshold. "
                "Reserve explicit width/height space for images, ads, and embeds to prevent content jumping."
            ),
            priority="High" if cls_val > 0.25 else "Medium",
        ))

    tbt_ms = _parse_ms(cwv.get("tbt"))
    if tbt_ms is not None and tbt_ms > 200:
        suggestions.append(Suggestion(
            title="Reduce Total Blocking Time",
            description=(
                f"Total Blocking Time is {cwv['tbt']} (target: <= 200 ms). "
                "Break up long JavaScript tasks, use Web Workers, and defer third-party scripts to improve interactivity."
            ),
            priority="High" if tbt_ms > 600 else "Medium",
        ))

    inp_ms = _parse_ms(cwv.get("inp"))
    if inp_ms is not None and inp_ms > 200:
        suggestions.append(Suggestion(
            title="Improve Interaction to Next Paint (INP)",
            description=(
                f"INP is {cwv['inp']} (target: <= 200 ms). "
                "Reduce main-thread event handler work, yield during long tasks, and simplify DOM updates."
            ),
            priority="High" if inp_ms > 500 else "Medium",
        ))

    # SEO issues
    title_len = page_data.get("title_length", 0)
    if title_len == 0:
        suggestions.append(Suggestion(
            title="Add a page title",
            description="No <title> tag was found. This is critical for SEO and browser tab display. Add a descriptive 50-60 character title.",
            priority="High",
        ))
    elif not (IDEAL_TITLE_MIN <= title_len <= IDEAL_TITLE_MAX):
        suggestions.append(Suggestion(
            title="Optimize page title length",
            description=f"Title is {title_len} chars (ideal: {IDEAL_TITLE_MIN}-{IDEAL_TITLE_MAX}). {'Shorten' if title_len > IDEAL_TITLE_MAX else 'Lengthen'} it for better search result display.",
            priority="Medium",
        ))

    if not page_data.get("has_meta_description"):
        suggestions.append(Suggestion(
            title="Add a meta description",
            description="No meta description found. This directly impacts click-through rates in search results. Write a compelling 120-160 character description.",
            priority="High",
        ))

    h1_count = page_data.get("h1_count", 0)
    if h1_count == 0:
        suggestions.append(Suggestion(
            title="Add a single H1 heading",
            description="No H1 tag found. The H1 is the primary signal for both users and search engines about the page topic. Every page needs exactly one.",
            priority="High",
        ))
    elif h1_count > 1:
        suggestions.append(Suggestion(
            title="Use exactly one H1 per page",
            description=f"Found {h1_count} H1 tags. Multiple H1s dilute SEO signals. Keep one primary H1 and use H2-H3 for sub-sections.",
            priority="Medium",
        ))

    if not page_data.get("has_canonical"):
        suggestions.append(Suggestion(
            title="Add canonical URL tag",
            description="No valid canonical link tag found. Add <link rel='canonical' href='...'> with a non-empty URL to prevent duplicate content issues.",
            priority="Medium",
        ))

    if not page_data.get("has_og_tags") or not page_data.get("has_og_image", True):
        suggestions.append(Suggestion(
            title="Complete Open Graph meta tags",
            description="Missing og:title, og:description, or og:image tags. Add full Open Graph metadata for clean social link previews.",
            priority="Medium",
        ))

    if not page_data.get("has_schema"):
        suggestions.append(Suggestion(
            title="Add structured data (Schema.org)",
            description="No JSON-LD structured data found. Schema markup helps search engines understand your content and enables rich snippets in search results.",
            priority="Low",
        ))

    # Accessibility issues
    num_images = page_data.get("num_images", 0)
    missing_alt = page_data.get("num_images_missing_alt", 0)
    if num_images > 0 and missing_alt > 0:
        ratio = missing_alt / num_images
        suggestions.append(Suggestion(
            title="Add alt text to images",
            description=f"{missing_alt} of {num_images} images are missing an alt attribute. Add descriptive alt text for informational images or alt='' for decorative graphics.",
            priority="High" if ratio > 0.5 else "Medium",
        ))

    hidden_inputs = page_data.get("inputs_missing_label_hidden", 0)
    if page_data.get("inputs_missing_label", 0) > 0:
        hidden_note = f" ({hidden_inputs} HTML-hidden input(s) excluded)" if hidden_inputs > 0 else ""
        suggestions.append(Suggestion(
            title="Label all form inputs",
            description=(
                f"Static HTML detected {page_data['inputs_missing_label']} non-hidden form control(s) lacking associated labels"
                f"{hidden_note}; visual visibility could not be verified without computed CSS. "
                "Add <label for='...'>, wrapped <label>, or aria-label for each user-visible field."
            ),
            priority="High",
        ))

    hidden_buttons = page_data.get("buttons_missing_name_hidden", 0)
    if page_data.get("buttons_missing_name", 0) > 0:
        hidden_note = f" ({hidden_buttons} HTML-hidden button(s) excluded)" if hidden_buttons > 0 else ""
        suggestions.append(Suggestion(
            title="Add accessible names to buttons",
            description=(
                f"Static HTML detected {page_data['buttons_missing_name']} non-hidden button(s) without readable text or aria-label"
                f"{hidden_note}; visual visibility could not be verified without computed CSS. "
                "Declare aria-label or descriptive text on every user-visible button."
            ),
            priority="High",
        ))

    if not page_data.get("has_lang_attr", True) and not page_data.get("is_empty_html"):
        suggestions.append(Suggestion(
            title="Declare document language",
            description="Missing lang attribute on the <html> element. Screen readers rely on <html lang='en'> (or appropriate locale) for accurate pronunciation.",
            priority="Medium",
        ))

    skipped = page_data.get("skipped_heading_levels") or []
    if skipped:
        suggestions.append(Suggestion(
            title="Fix skipped heading levels",
            description=f"Detected skipped heading transitions ({', '.join(skipped[:3])}). Avoid jumping levels (e.g., h1 to h4) so keyboard/screen-reader outlines remain clear.",
            priority="Medium",
        ))

    # UX issues
    if page_data.get("num_cta_elements", 0) == 0:
        suggestions.append(Suggestion(
            title="Add clear call-to-action buttons",
            description="No CTA elements detected (e.g., 'Get Started', 'Buy Now', 'Sign Up'). CTAs guide users toward conversion goals and anchor primary actions.",
            priority="High",
        ))

    total_clickable = page_data.get("num_links", 0) + page_data.get("num_buttons", 0)
    if total_clickable > EXCESSIVE_LINKS:
        suggestions.append(Suggestion(
            title="Reduce navigation clutter",
            description=f"Page has {total_clickable} clickable elements — overwhelming for users. Apply progressive disclosure: surface primary actions and trim excess links.",
            priority="Medium",
        ))

    # Sort and limit
    priority_rank = {"High": 0, "Medium": 1, "Low": 2}
    suggestions.sort(key=lambda s: priority_rank[s.priority])
    return suggestions[:10]


# ──────────────────────────────────────────────────────────────────────────────
# 9. PDF Report Generation
# ──────────────────────────────────────────────────────────────────────────────

# Accessible high-contrast colors tuned for crisp white/light-neutral print & screen PDFs
SCORE_COLORS = {
    "excellent":   colors.HexColor("#047857"),  # emerald-700
    "good":        colors.HexColor("#4338ca"),  # indigo-700
    "fair":        colors.HexColor("#b45309"),  # amber-700
    "poor":        colors.HexColor("#b91c1c"),  # red-700
    "unavailable": colors.HexColor("#475569"),  # slate-600
}

PRIORITY_STYLES = {
    "High": {
        "text": colors.HexColor("#991b1b"),
        "bg":   colors.HexColor("#fee2e2"),
        "rank": 0,
    },
    "Medium": {
        "text": colors.HexColor("#92400e"),
        "bg":   colors.HexColor("#fef3c7"),
        "rank": 1,
    },
    "Low": {
        "text": colors.HexColor("#3730a3"),
        "bg":   colors.HexColor("#e0e7ff"),
        "rank": 2,
    },
}

# Kept for backwards compatibility with any caller inspecting PRIORITY_COLORS
PRIORITY_COLORS = {k: v["text"] for k, v in PRIORITY_STYLES.items()}

PDF_BRAND_PRIMARY = colors.HexColor("#6d28d9")
PDF_BRAND_HEADER  = colors.HexColor("#4c1d95")
PDF_BRAND_TINT    = colors.HexColor("#f5f3ff")
PDF_BRAND_BORDER  = colors.HexColor("#ddd6fe")
PDF_INK_PRIMARY   = colors.HexColor("#0f172a")
PDF_INK_SECONDARY = colors.HexColor("#334155")
PDF_INK_MUTED     = colors.HexColor("#475569")
PDF_SURFACE_LIGHT = colors.HexColor("#f8fafc")
PDF_BORDER_LIGHT  = colors.HexColor("#cbd5e1")

_PDF_UNICODE_REPLACEMENTS = {
    "\u2192": "->",
    "\u2190": "<-",
    "\u21d2": "=>",
    "\u2264": "<=",
    "\u2265": ">=",
    "\u2260": "!=",
    "\u2014": "--",
    "\u2013": "-",
    "\u2018": "'",
    "\u2019": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u2026": "...",
    "\u2713": "[OK]",
    "\u2714": "[OK]",
    "\u2717": "[X]",
    "\u2718": "[X]",
    "\u26a0": "[!]",
    "\u00a0": " ",
}


def _clean_pdf_text(value: Any) -> str:
    """Normalize unsupported glyphs for ReportLab Type1 Helvetica and XML-escape safely."""
    raw = "" if value is None else str(value)
    for src, dst in _PDF_UNICODE_REPLACEMENTS.items():
        if src in raw:
            raw = raw.replace(src, dst)
    cleaned_chars = []
    for ch in raw:
        code = ord(ch)
        if ch in ("\n", "\r", "\t"):
            cleaned_chars.append(" ")
        elif code < 32:
            continue
        elif code <= 255 or ch in ("\u2022", "\u2013", "\u2014", "\u2026"):
            cleaned_chars.append(ch)
        else:
            # Replace rare non-WinAnsi characters so Type1 Helvetica never renders missing-glyph boxes
            cleaned_chars.append(" ")
    normalized = " ".join("".join(cleaned_chars).split())
    return _xml_escape(normalized)


def _score_color(score: Optional[int], available: bool = True):
    if not available or score is None:
        return SCORE_COLORS["unavailable"]
    if score >= 90:
        return SCORE_COLORS["excellent"]
    if score >= 75:
        return SCORE_COLORS["good"]
    if score >= 60:
        return SCORE_COLORS["fair"]
    return SCORE_COLORS["poor"]


def _score_label(score: Optional[int], available: bool = True) -> str:
    if not available or score is None:
        return "Unavailable"
    if score >= 90:
        return "Excellent"
    if score >= 75:
        return "Good"
    if score >= 60:
        return "Fair"
    return "Poor"


def _format_data_source_label(data_source: Optional[str]) -> str:
    if data_source == "pagespeed":
        return "Google PageSpeed Insights + HTML"
    return "HTML-Only Estimate"


def _format_suggestion_source_label(suggestion_source: Optional[str]) -> str:
    if suggestion_source == "claude_ai":
        return "Claude AI"
    if suggestion_source == "rule_based_unconfigured":
        return "Rule-Based Diagnostics (AI Not Configured)"
    return "Rule-Based Fallback (AI Provider Unavailable)"


_PDF_ACTION_STARTER_RE = re.compile(
    r"^(?:Add|Apply|Avoid|Break|Complete|Consider|Declare|Defer|Enable|Ensure|Fix|Improve|Keep|Lengthen|Minimize|Optimize|Prevent|Reduce|Remove|Reserve|Restore|Run|Shorten|Simplify|Update|Use|Verify|Write)\b",
    re.IGNORECASE,
)


def _infer_pdf_category(title: str, description: str, explicit_category: Optional[str] = None) -> str:
    if isinstance(explicit_category, str) and explicit_category.strip():
        clean = explicit_category.strip().lower()
        if clean == "ux":
            return "UX"
        if clean in ("accessibility", "a11y"):
            return "Accessibility"
        if clean == "seo":
            return "SEO"
        if clean in ("performance", "perf"):
            return "Performance"

    text = f"{title} {description}".lower()
    if any(k in text for k in (
        "call-to-action", "cta", "navigation clutter", "broken internal link",
        "spa limits static", "empty or minimal html", "waf", "bot challenge",
        "html inspection",
    )):
        return "UX"
    if any(k in text for k in (
        "alt text", "alt attribute", "label all form", "form control",
        "accessible name", "screen reader", "aria", "lang attribute",
        "document language", "heading level", "contrast",
    )):
        return "Accessibility"
    if any(k in text for k in (
        "seo", "title", "meta description", "canonical", "open graph",
        "og:", "schema", "structured data", "noindex", "h1", "viewport",
    )):
        return "SEO"
    if any(k in text for k in (
        "performance", "lcp", "cls", "tbt", "inp", "core web vitals",
        "load speed", "total blocking time", "layout shift", "compression",
        "missing css, js",
    )):
        return "Performance"
    return "UX"


def _normalize_pdf_recommendation(
    raw: Any,
    suggestion_source: str,
    data_source: str,
) -> Dict[str, str]:
    """Normalize suggestion fields consistently so priority, title, reason, and action align."""
    if isinstance(raw, dict):
        raw_pri = str(raw.get("priority") or "Medium").strip()
        raw_title = str(raw.get("title") or "Recommendation").strip()
        raw_desc = str(raw.get("description") or "").strip()
        explicit_cat = raw.get("category")
        explicit_expl = str(raw.get("explanation") or "").strip()
        explicit_act = str(raw.get("suggested_improvement") or raw.get("improvement") or "").strip()
    else:
        raw_pri = str(getattr(raw, "priority", "Medium") or "Medium").strip()
        raw_title = str(getattr(raw, "title", "Recommendation") or "Recommendation").strip()
        raw_desc = str(getattr(raw, "description", "") or "").strip()
        explicit_cat = getattr(raw, "category", None)
        explicit_expl = str(getattr(raw, "explanation", "") or "").strip()
        explicit_act = str(getattr(raw, "suggested_improvement", "") or getattr(raw, "improvement", "") or "").strip()

    # Preserve unrecognized priority tokens only if explicitly custom, normalize standard casings
    pri_lower = raw_pri.lower()
    if pri_lower == "high":
        priority = "High"
    elif pri_lower == "medium":
        priority = "Medium"
    elif pri_lower == "low":
        priority = "Low"
    else:
        priority = raw_pri or "Medium"

    # Reconcile legacy "Critical: ..." title wording when priority badge is "High"
    title = raw_title
    if priority == "High" and re.match(r"^critical:\s*", title, re.IGNORECASE):
        stripped = re.sub(r"^critical:\s*", "", title, flags=re.IGNORECASE).strip()
        if stripped:
            title = stripped[0].upper() + stripped[1:]

    category = _infer_pdf_category(title, raw_desc, explicit_cat if isinstance(explicit_cat, str) else None)

    explanation = explicit_expl
    suggested_action = explicit_act
    if not (explanation and suggested_action):
        if raw_desc:
            sentences = [
                s.strip()
                for s in re.split(r"(?<!e\.g)(?<!i\.e)(?<=[.!?])\s+", raw_desc)
                if s.strip()
            ]
            action_idx = next(
                (idx for idx, sent in enumerate(sentences) if idx > 0 and _PDF_ACTION_STARTER_RE.match(sent)),
                -1,
            )
            if len(sentences) >= 2 and action_idx > 0:
                explanation = explanation or " ".join(sentences[:action_idx])
                suggested_action = suggested_action or " ".join(sentences[action_idx:])
            else:
                explanation = explanation or raw_desc
                if suggested_action:
                    pass
                elif "bot protection" in title.lower() or "html inspection" in title.lower():
                    suggested_action = (
                        "Verify site reachability from an unblocked origin or rely on measured PageSpeed telemetry while static HTML cannot be inspected."
                    )
                elif title and title.lower() != raw_desc.lower():
                    suggested_action = f"{title}."
                else:
                    suggested_action = "Verify this finding in the inspected markup and apply the recommended fix."
        else:
            explanation = explanation or "No detailed diagnostic explanation was recorded for this finding."
            suggested_action = suggested_action or f"Review and remediate: {title}."

    if suggestion_source == "claude_ai":
        finding_source = "Claude AI + Audit Data"
    elif category == "Performance" and data_source == "pagespeed":
        finding_source = "Lighthouse / Core Web Vitals"
    else:
        finding_source = "Static HTML Inspection"

    return {
        "priority": priority,
        "title": title,
        "category": category,
        "explanation": explanation,
        "suggested_action": suggested_action,
        "finding_source": finding_source,
    }


def _evaluate_cwv_status(key: str, raw_val: Any) -> str:
    """Return factual threshold context for measured Core Web Vitals; never invent missing values."""
    if not raw_val:
        return "Not reported by PageSpeed/CrUX"
    text = str(raw_val).strip()
    if key == "lcp":
        num = _parse_float(text)
        if num is not None:
            secs = num / 1000.0 if "ms" in text.lower() and num > 20 else num
            return f"Good (<= 2.5s)" if secs <= 2.5 else ("Needs Improvement (2.5-4.0s)" if secs <= 4.0 else "Poor (> 4.0s; target <= 2.5s)")
        return "Target: <= 2.5s"
    if key == "fcp":
        num = _parse_float(text)
        if num is not None:
            secs = num / 1000.0 if "ms" in text.lower() and num > 20 else num
            return "Good (<= 1.8s)" if secs <= 1.8 else ("Needs Improvement (1.8-3.0s)" if secs <= 3.0 else "Poor (> 3.0s; target <= 1.8s)")
        return "Target: <= 1.8s"
    if key == "cls":
        num = _parse_float(text)
        if num is not None:
            return "Good (<= 0.1)" if num <= 0.1 else ("Needs Improvement (0.1-0.25)" if num <= 0.25 else "Poor (> 0.25; target <= 0.1)")
        return "Target: <= 0.1"
    if key == "tbt":
        ms = _parse_ms(text)
        if ms is not None:
            return "Good (<= 200 ms)" if ms <= 200 else ("Needs Improvement (200-600 ms)" if ms <= 600 else "High Blocking (> 600 ms; target <= 200 ms)")
        return "Target: <= 200 ms"
    if key == "inp":
        ms = _parse_ms(text)
        if ms is not None:
            return "Good (<= 200 ms)" if ms <= 200 else ("Needs Improvement (200-500 ms)" if ms <= 500 else "Poor (> 500 ms; target <= 200 ms)")
        return "Target: <= 200 ms"
    if key == "speed_index":
        num = _parse_float(text)
        if num is not None:
            secs = num / 1000.0 if "ms" in text.lower() and num > 20 else num
            return "Good (<= 3.4s)" if secs <= 3.4 else ("Moderate (3.4-5.8s)" if secs <= 5.8 else "Slow (> 5.8s)")
        return "Target: <= 3.4s"
    if key == "ttfb":
        return "Server response diagnostic"
    return "Measured signal"


def _build_executive_summary(
    report: dict,
    score_breakdown: dict,
    diagnostics: dict,
    cwv: dict,
    norm_suggestions: List[Dict[str, str]],
) -> str:
    data_source = report.get("data_source", "html_only")
    html_available = diagnostics.get("html_available")
    html_status = diagnostics.get("html_inspection_status")
    ux_entry = score_breakdown.get("ux_score") if isinstance(score_breakdown.get("ux_score"), dict) else {}
    perf_entry = score_breakdown.get("performance") if isinstance(score_breakdown.get("performance"), dict) else {}
    a11y_entry = score_breakdown.get("accessibility") if isinstance(score_breakdown.get("accessibility"), dict) else {}
    seo_entry = score_breakdown.get("seo") if isinstance(score_breakdown.get("seo"), dict) else {}

    ux_avail = ux_entry.get("available", True)
    perf_avail = perf_entry.get("available", True)
    a11y_avail = a11y_entry.get("available", True)
    seo_avail = seo_entry.get("available", True)

    parts = []
    if html_available is False:
        reason = diagnostics.get("html_inspection_reason") or f"HTML status: {html_status or 'unavailable'}"
        if data_source == "pagespeed":
            parts.append(
                f"Direct HTML inspection was unavailable ({reason}). "
                f"This report preserves measured Google PageSpeed Insights scores "
                f"(Performance {report.get('performance', 0)}/100, Accessibility {report.get('accessibility', 0)}/100, SEO {report.get('seo', 0)}/100) "
                f"and re-weights the composite UX score ({report.get('ux_score', 0)}/100) without applying a false missing-HTML penalty."
            )
        else:
            parts.append(
                f"Direct HTML inspection was unavailable ({reason}) and PageSpeed Insights telemetry was not available. "
                "Structural findings are marked unverified rather than treated as site defects."
            )
    else:
        score_bits = []
        if ux_avail:
            score_bits.append(f"UX {report.get('ux_score', 0)}/100 ({_score_label(report.get('ux_score', 0))})")
        if a11y_avail:
            score_bits.append(f"Accessibility {report.get('accessibility', 0)}/100")
        if perf_avail:
            score_bits.append(f"Performance {report.get('performance', 0)}/100")
        if seo_avail:
            score_bits.append(f"SEO {report.get('seo', 0)}/100")
        mode_desc = (
            "combining measured Google PageSpeed Insights telemetry with static HTML inspection"
            if data_source == "pagespeed"
            else "using static HTML heuristics (PageSpeed Insights unavailable)"
        )
        parts.append(
            f"Audit completed {mode_desc}. Scores: {', '.join(score_bits)}."
        )

    if data_source == "pagespeed" and (cwv.get("lcp") or cwv.get("cls") or cwv.get("tbt")):
        cwv_bits = []
        if cwv.get("lcp"):
            cwv_bits.append(f"LCP {cwv['lcp']}")
        if cwv.get("tbt"):
            cwv_bits.append(f"TBT {cwv['tbt']}")
        if cwv.get("cls") is not None and cwv.get("cls") != "":
            cwv_bits.append(f"CLS {cwv['cls']}")
        if cwv_bits:
            parts.append(f"Key measured Core Web Vitals: {', '.join(cwv_bits)}.")

    total = len(norm_suggestions)
    high_cnt = sum(1 for item in norm_suggestions if item["priority"] == "High")
    med_cnt = sum(1 for item in norm_suggestions if item["priority"] == "Medium")
    low_cnt = sum(1 for item in norm_suggestions if item["priority"] == "Low")
    if total > 0:
        parts.append(
            f"Identified {total} recommendation(s): {high_cnt} High, {med_cnt} Medium, and {low_cnt} Low priority."
        )
    else:
        parts.append("No actionable defects were flagged within the verified checks of this audit.")

    return " ".join(parts)


def _extract_strengths_and_findings(
    report: dict,
    diagnostics: dict,
    cwv: dict,
) -> Tuple[List[str], List[str]]:
    """Build strictly evidence-backed strength bullets and technical finding bullets."""
    strengths: List[str] = []
    findings: List[str] = []
    if not isinstance(diagnostics, dict):
        diagnostics = {}

    html_ok = diagnostics.get("html_available") is not False and not diagnostics.get("is_empty_html")

    if html_ok and diagnostics:
        title_len = diagnostics.get("title_length", 0)
        if IDEAL_TITLE_MIN <= title_len <= IDEAL_TITLE_MAX:
            strengths.append(f"Page <title> length is well-sized ({title_len} characters).")
        elif title_len > 0:
            strengths.append(f"Page <title> is present ({title_len} characters).")
        if diagnostics.get("has_meta_description"):
            strengths.append(f"Meta description is present ({diagnostics.get('meta_description_length', 0)} characters).")
        if diagnostics.get("h1_count") == 1:
            strengths.append("Single primary <h1> heading establishes clear document hierarchy.")
        if diagnostics.get("has_viewport_meta"):
            strengths.append("Responsive <meta name='viewport'> configuration detected.")
        if diagnostics.get("has_lang_attr"):
            strengths.append("HTML document declares a <html lang> attribute for assistive technology.")
        if diagnostics.get("has_main_landmark"):
            strengths.append("Semantic <main> landmark is present.")
        if diagnostics.get("num_cta_elements", 0) > 0:
            strengths.append(f"Detected {diagnostics['num_cta_elements']} call-to-action control(s) in inspected HTML.")
        if diagnostics.get("has_canonical"):
            strengths.append("Canonical <link rel='canonical'> tag is configured.")
        if diagnostics.get("has_og_tags") and diagnostics.get("has_og_image", True):
            strengths.append("Open Graph metadata (including og:image) is present.")
        if diagnostics.get("has_schema"):
            strengths.append("JSON-LD structured data (Schema.org) detected.")
        if diagnostics.get("num_images", 0) > 0 and diagnostics.get("num_images_missing_alt", 0) == 0:
            strengths.append(f"All {diagnostics['num_images']} inspected image(s) include alt attributes.")

    cls_val = _parse_float(cwv.get("cls"))
    if cls_val is not None and cls_val <= 0.1:
        strengths.append(f"Visual stability is strong (CLS {cwv.get('cls')}, within <= 0.1 target).")
    lcp_num = _parse_float(cwv.get("lcp"))
    if lcp_num is not None:
        lcp_secs = lcp_num / 1000.0 if "ms" in str(cwv.get("lcp", "")).lower() and lcp_num > 20 else lcp_num
        if lcp_secs <= 2.5:
            strengths.append(f"Fast largest content paint measured (LCP {cwv.get('lcp')}, within <= 2.5s target).")

    # Technical Findings & Inspection Telemetry
    if diagnostics:
        http_status = diagnostics.get("http_status")
        byte_size = diagnostics.get("byte_size", diagnostics.get("html_size_bytes"))
        if diagnostics.get("html_available") is False or (
            diagnostics.get("html_inspection_status") and diagnostics.get("html_inspection_status") != "ok"
        ):
            reason = diagnostics.get("html_inspection_reason") or "Target HTML markup could not be inspected."
            status_lbl = diagnostics.get("html_inspection_status") or "unavailable"
            meta_info = []
            if http_status is not None:
                meta_info.append(f"HTTP {http_status}")
            if byte_size is not None:
                meta_info.append(f"{byte_size} bytes")
            if diagnostics.get("content_type"):
                meta_info.append(str(diagnostics["content_type"]))
            suffix = f" ({', '.join(meta_info)})" if meta_info else ""
            findings.append(
                f"HTML inspection unavailable ({status_lbl}){suffix}: {reason} Missing-HTML element claims were suppressed."
            )
        else:
            if http_status is not None or byte_size is not None:
                findings.append(
                    f"Inspected HTML response: HTTP {http_status or 200}, "
                    f"{byte_size or 0:,} bytes, response time {diagnostics.get('response_time_seconds', 0)}s, "
                    f"{diagnostics.get('main_content_word_count', diagnostics.get('word_count', 0))} main words."
                )
            if diagnostics.get("is_likely_csr"):
                findings.append(
                    "Client-side rendered (CSR) SPA shell detected; post-hydration DOM elements may not appear in static HTML."
                )
            if diagnostics.get("is_noindex"):
                findings.append("Meta robots 'noindex' directive detected in HTML head.")
        broken_links = diagnostics.get("broken_internal_links") or []
        missing_assets = diagnostics.get("missing_assets") or []
        if broken_links:
            findings.append(f"Confirmed {len(broken_links)} broken internal link(s) in sampled same-origin URLs.")
        if missing_assets:
            findings.append(f"Confirmed {len(missing_assets)} missing same-origin asset(s) in sampled resources.")
        checked_cnt = diagnostics.get("resources_checked", 0)
        unverified_cnt = diagnostics.get("resources_unverified", 0)
        if checked_cnt or unverified_cnt:
            findings.append(
                f"Same-origin resource sample: {checked_cnt} checked, {unverified_cnt} timed out/blocked/unverified."
            )

    return strengths[:6], findings[:6]


class _NumberedReportCanvas(rl_canvas.Canvas):
    """Draw running page headers (from page 2) and footers with accurate 'Page X of Y'."""

    def __init__(self, *args, report_url: str = "", footer_text: str = "", **kwargs):
        super().__init__(*args, **kwargs)
        self._saved_page_states: List[dict] = []
        self._report_url = report_url
        self._footer_text = footer_text

    def showPage(self):
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total_pages = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self._draw_chrome(total_pages)
            super().showPage()
        super().save()

    def _draw_chrome(self, total_pages: int) -> None:
        page_w, page_h = A4
        left_x = 1.8 * cm
        right_x = page_w - 1.8 * cm
        page_num = self._pageNumber

        self.saveState()
        # Running subtle header from Page 2 onward
        if page_num > 1:
            self.setFont("Helvetica-Bold", 8)
            self.setFillColor(PDF_BRAND_PRIMARY)
            self.drawString(left_x, page_h - 1.25 * cm, "Smart UX Analyzer")

            short_url = self._report_url if len(self._report_url) <= 68 else f"{self._report_url[:65]}..."
            self.setFont("Helvetica", 8)
            self.setFillColor(PDF_INK_MUTED)
            self.drawRightString(right_x, page_h - 1.25 * cm, short_url)

            self.setStrokeColor(PDF_BORDER_LIGHT)
            self.setLineWidth(0.5)
            self.line(left_x, page_h - 1.42 * cm, right_x, page_h - 1.42 * cm)

        # Crisp running footer on every page (width-measured so labels never truncate unnecessarily)
        self.setStrokeColor(PDF_BORDER_LIGHT)
        self.setLineWidth(0.5)
        self.line(left_x, 1.35 * cm, right_x, 1.35 * cm)

        page_label = f"Page {page_num} of {total_pages}"
        self.setFont("Helvetica-Bold", 7.8)
        self.setFillColor(PDF_INK_SECONDARY)
        self.drawRightString(right_x, 0.98 * cm, page_label)

        max_footer_w = (right_x - left_x) - self.stringWidth(page_label, "Helvetica-Bold", 7.8) - 0.5 * cm
        self.setFont("Helvetica", 7.6)
        self.setFillColor(PDF_INK_MUTED)
        footer_left = self._footer_text
        if self.stringWidth(footer_left, "Helvetica", 7.6) > max_footer_w:
            while len(footer_left) > 20 and self.stringWidth(f"{footer_left}...", "Helvetica", 7.6) > max_footer_w:
                footer_left = footer_left[:-1]
            footer_left = f"{footer_left.rstrip()}..."
        self.drawString(left_x, 0.98 * cm, footer_left)
        self.restoreState()


def generate_pdf_report(report: dict) -> bytes:
    buffer = BytesIO()
    margin_x = 1.7 * cm
    content_width = A4[0] - (2 * margin_x)  # 17.6 cm exact usable width

    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=margin_x,
        leftMargin=margin_x,
        topMargin=1.65 * cm,
        bottomMargin=1.65 * cm,
        title=f"Smart UX Analyzer Report - {str(report.get('url', ''))[:80]}",
        author="Smart UX Analyzer",
    )

    styles = getSampleStyleSheet()
    story: List[Any] = []

    # ── Typography Styles (dark ink on white/light neutral surfaces) ──────────
    title_style = ParagraphStyle(
        "PDFTitle", parent=styles["Heading1"],
        fontName="Helvetica-Bold", fontSize=20, leading=24,
        textColor=PDF_BRAND_PRIMARY, spaceBefore=0, spaceAfter=2,
    )
    subtitle_style = ParagraphStyle(
        "PDFSubtitle", parent=styles["Normal"],
        fontName="Helvetica", fontSize=10, leading=13,
        textColor=PDF_INK_MUTED, spaceAfter=6,
    )
    section_hdr_style = ParagraphStyle(
        "PDFSectionHeader", parent=styles["Heading2"],
        fontName="Helvetica-Bold", fontSize=12.0, leading=15,
        textColor=PDF_BRAND_PRIMARY, spaceBefore=7, spaceAfter=4,
        keepWithNext=True,
    )
    body_style = ParagraphStyle(
        "PDFBody", parent=styles["Normal"],
        fontName="Helvetica", fontSize=9.2, leading=13,
        textColor=PDF_INK_PRIMARY, spaceAfter=3,
    )
    body_wrap_style = ParagraphStyle(
        "PDFBodyWrap", parent=body_style,
        wordWrap="CJK",
    )
    bullet_style = ParagraphStyle(
        "PDFBullet", parent=styles["Normal"],
        fontName="Helvetica", fontSize=8.8, leading=12.5,
        textColor=PDF_INK_SECONDARY, leftIndent=10, firstLineIndent=-8,
        spaceAfter=3,
    )
    meta_lbl_style = ParagraphStyle(
        "PDFMetaLbl", parent=styles["Normal"],
        fontName="Helvetica-Bold", fontSize=8.5, leading=11.5,
        textColor=PDF_INK_SECONDARY,
    )
    meta_val_style = ParagraphStyle(
        "PDFMetaVal", parent=styles["Normal"],
        fontName="Helvetica", fontSize=8.8, leading=12,
        textColor=PDF_INK_PRIMARY, wordWrap="CJK",
    )
    tbl_hdr_style = ParagraphStyle(
        "PDFTblHdr", parent=styles["Normal"],
        fontName="Helvetica-Bold", fontSize=8.8, leading=11.5,
        textColor=colors.white,
    )
    tbl_cell_style = ParagraphStyle(
        "PDFTblCell", parent=styles["Normal"],
        fontName="Helvetica", fontSize=8.6, leading=12,
        textColor=PDF_INK_PRIMARY,
    )
    tbl_cell_muted_style = ParagraphStyle(
        "PDFTblCellMuted", parent=styles["Normal"],
        fontName="Helvetica", fontSize=8.3, leading=11.5,
        textColor=PDF_INK_SECONDARY,
    )
    scope_caption_style = ParagraphStyle(
        "PDFScopeCaption", parent=styles["Normal"],
        fontName="Helvetica", fontSize=8.2, leading=11.5,
        textColor=PDF_INK_MUTED, spaceAfter=4,
    )

    # ── Normalize Report Inputs ───────────────────────────────────────────────
    report_url = str(report.get("url") or "Unknown URL")
    created_at = str(report.get("created_at") or "Unknown")
    report_id = report.get("id")
    data_source = str(report.get("data_source") or "html_only")
    suggestion_source = str(report.get("suggestion_source") or "rule_based_fallback")
    data_source_label = _format_data_source_label(data_source)
    suggestion_source_label = _format_suggestion_source_label(suggestion_source)

    cwv = report.get("core_web_vitals") or {}
    if isinstance(cwv, str):
        try:
            cwv = json.loads(cwv)
        except Exception:
            cwv = {}
    if not isinstance(cwv, dict):
        cwv = {}

    score_breakdown = report.get("score_breakdown") or {}
    if not isinstance(score_breakdown, dict):
        score_breakdown = {}
    diagnostics = report.get("diagnostics") or {}
    if not isinstance(diagnostics, dict):
        diagnostics = {}
    limitations = report.get("limitations") or []
    if not isinstance(limitations, list):
        limitations = []

    raw_suggestions = report.get("suggestions") or []
    norm_suggestions = [
        _normalize_pdf_recommendation(item, suggestion_source, data_source)
        for item in raw_suggestions
    ]
    norm_suggestions.sort(
        key=lambda item: PRIORITY_STYLES.get(item["priority"], {"rank": 3})["rank"]
    )

    # ── 1. Report Title & Header Divider ──────────────────────────────────────
    story.append(Paragraph("Smart UX Analyzer", title_style))
    story.append(Paragraph("Website UX, Accessibility, SEO &amp; Performance Audit Report", subtitle_style))
    story.append(HRFlowable(width="100%", thickness=1.5, color=PDF_BRAND_PRIMARY, spaceAfter=8))

    # ── 2. Audit Target & Metadata Card ───────────────────────────────────────
    html_avail_flag = diagnostics.get("html_available")
    html_status_val = diagnostics.get("html_inspection_status")
    if diagnostics:
        if html_avail_flag is False:
            html_status_text = (
                f"Unavailable ({html_status_val or 'blocked'}) -- "
                f"{diagnostics.get('html_inspection_reason') or 'HTML markup could not be inspected'}"
            )
        elif diagnostics.get("is_likely_csr"):
            html_status_text = (
                f"Static Shell / CSR Detected (HTTP {diagnostics.get('http_status') or 200}, "
                f"{diagnostics.get('byte_size', diagnostics.get('html_size_bytes', 0)):,} bytes)"
            )
        else:
            html_status_text = (
                f"Inspected (HTTP {diagnostics.get('http_status') or 200}, "
                f"{diagnostics.get('byte_size', diagnostics.get('html_size_bytes', 0)):,} bytes)"
            )
    else:
        html_status_text = "Legacy report (detailed HTML telemetry not recorded)"

    meta_rows = [
        [Paragraph("Target URL", meta_lbl_style), Paragraph(_clean_pdf_text(report_url), meta_val_style)],
        [Paragraph("Analyzed", meta_lbl_style), Paragraph(
            _clean_pdf_text(f"{created_at}" + (f"  |  Report #{report_id}" if report_id is not None else "")),
            meta_val_style,
        )],
        [Paragraph("Data Source", meta_lbl_style), Paragraph(_clean_pdf_text(data_source_label), meta_val_style)],
        [Paragraph("Recommendations Source", meta_lbl_style), Paragraph(_clean_pdf_text(suggestion_source_label), meta_val_style)],
        [Paragraph("HTML Inspection", meta_lbl_style), Paragraph(_clean_pdf_text(html_status_text), meta_val_style)],
    ]
    meta_table = Table(meta_rows, colWidths=[4.2 * cm, content_width - 4.2 * cm])
    meta_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), PDF_SURFACE_LIGHT),
        ("BOX", (0, 0), (-1, -1), 0.75, PDF_BORDER_LIGHT),
        ("INNERGRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#e2e8f0")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
    ]))
    story.append(meta_table)
    story.append(Spacer(1, 0.18 * cm))

    # ── 3. Executive Summary ──────────────────────────────────────────────────
    exec_text = _build_executive_summary(report, score_breakdown, diagnostics, cwv, norm_suggestions)
    exec_box = Table(
        [[
            Paragraph(
                f"<b>Executive Summary:</b> {_clean_pdf_text(exec_text)}",
                ParagraphStyle("PDFExec", parent=body_style, fontSize=8.8, leading=12.2, textColor=PDF_INK_PRIMARY),
            )
        ]],
        colWidths=[content_width],
    )
    exec_box.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), PDF_BRAND_TINT),
        ("BOX", (0, 0), (-1, -1), 0.75, PDF_BRAND_BORDER),
        ("LINEBEFORE", (0, 0), (0, -1), 3, PDF_BRAND_PRIMARY),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 9),
        ("RIGHTPADDING", (0, 0), (-1, -1), 9),
    ]))
    story.append(exec_box)
    story.append(Spacer(1, 0.2 * cm))

    # ── 4. Four Score Cards (UX, Accessibility, Performance, SEO) ─────────────
    def _basis_badge(key: str, available: bool) -> str:
        if not available:
            return "No HTML or PSI data" if html_avail_flag is False and data_source != "pagespeed" else "Not verified"
        entry = score_breakdown.get(key)
        basis = entry.get("basis") if isinstance(entry, dict) else None
        if basis == "measured_lighthouse":
            return "Measured (Lighthouse)"
        if basis == "measured_plus_html_heuristics":
            return "Combined (PSI + HTML)"
        if basis == "measured_only_html_unavailable":
            return "Measured Only"
        if basis == "measured_lighthouse_html_unavailable":
            return "Measured Only (No HTML)"
        if basis == "blended_lighthouse_and_html":
            return "Blended (PSI + HTML)"
        if basis in ("html_static_audit", "html_heuristics_estimate", "html_response_estimate"):
            return "Static HTML Audit"
        if basis == "csr_static_shell_estimate":
            return "CSR Shell Estimate"
        if basis == "empty_document":
            return "Unavailable"
        if data_source == "pagespeed":
            return "Combined" if key in ("ux_score", "seo") else "Measured"
        return "HTML Estimate"

    card_title_style = ParagraphStyle(
        "ScoreCardTitle", parent=styles["Normal"],
        fontName="Helvetica-Bold", fontSize=8.8, leading=11,
        textColor=PDF_INK_SECONDARY, alignment=TA_CENTER, spaceAfter=4,
    )
    card_value_style = ParagraphStyle(
        "ScoreCardValue", parent=styles["Normal"],
        fontName="Helvetica-Bold", fontSize=24, leading=28,
        alignment=TA_CENTER, spaceAfter=3,
    )
    card_rating_style = ParagraphStyle(
        "ScoreCardRating", parent=styles["Normal"],
        fontName="Helvetica-Bold", fontSize=8.8, leading=11,
        alignment=TA_CENTER, spaceAfter=2,
    )
    card_basis_style = ParagraphStyle(
        "ScoreCardBasis", parent=styles["Normal"],
        fontName="Helvetica", fontSize=7.8, leading=10,
        textColor=PDF_INK_MUTED, alignment=TA_CENTER,
    )

    def _build_score_card(label: str, key: str, raw_score: Any):
        entry = score_breakdown.get(key) if isinstance(score_breakdown.get(key), dict) else {}
        available = bool(entry.get("available", True))
        score_val = None if not available or raw_score is None else int(raw_score)
        c = _score_color(score_val, available=available)
        display_num = "N/A" if not available or score_val is None else str(score_val)
        rating = _score_label(score_val, available=available)
        basis_txt = _basis_badge(key, available)
        return [
            Paragraph(_clean_pdf_text(label), card_title_style),
            Paragraph(f'<font color="{c.hexval()}"><b>{display_num}</b></font>', card_value_style),
            Paragraph(f'<font color="{c.hexval()}"><b>{_clean_pdf_text(rating)}</b></font>', card_rating_style),
            Paragraph(_clean_pdf_text(basis_txt), card_basis_style),
        ]

    card_col_w = content_width / 4.0
    score_table = Table(
        [[
            _build_score_card("UX Score", "ux_score", report.get("ux_score")),
            _build_score_card("Accessibility", "accessibility", report.get("accessibility")),
            _build_score_card("Performance", "performance", report.get("performance")),
            _build_score_card("SEO", "seo", report.get("seo")),
        ]],
        colWidths=[card_col_w] * 4,
    )
    score_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), PDF_SURFACE_LIGHT),
        ("BOX", (0, 0), (-1, -1), 0.9, PDF_BRAND_BORDER),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, PDF_BORDER_LIGHT),
        ("LINEABOVE", (0, 0), (-1, 0), 2.5, PDF_BRAND_PRIMARY),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("TOPPADDING", (0, 0), (-1, -1), 6.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(score_table)
    story.append(Spacer(1, 0.15 * cm))
    story.append(Paragraph(
        _clean_pdf_text(
            "Performance & Audit Scope: Google PageSpeed / Lighthouse scores measure automated load and audit checks on "
            "this tested URL run only -- even a 100/100 score does not verify every interactive state or prove an entire site is defect-free."
        ),
        scope_caption_style,
    ))

    # ── 5. Core Web Vitals Table ──────────────────────────────────────────────
    story.append(Paragraph("Core Web Vitals &amp; Load Telemetry", section_hdr_style))
    cwv_specs = [
        ("lcp", "LCP (Largest Contentful Paint)"),
        ("fcp", "FCP (First Contentful Paint)"),
        ("cls", "CLS (Cumulative Layout Shift)"),
        ("tbt", "TBT (Total Blocking Time)"),
        ("inp", "INP (Interaction to Next Paint)"),
        ("ttfb", "TTFB (Time to First Byte)"),
        ("speed_index", "Speed Index"),
    ]
    cwv_present_count = sum(1 for k, _ in cwv_specs if cwv.get(k) not in (None, ""))
    if cwv_present_count > 0:
        cwv_rows: List[List[Any]] = [[
            Paragraph("Metric", tbl_hdr_style),
            Paragraph("Measured Value", tbl_hdr_style),
            Paragraph("Benchmark / Status", tbl_hdr_style),
            Paragraph("Source", tbl_hdr_style),
        ]]
        for key, label in cwv_specs:
            val = cwv.get(key)
            has_val = val not in (None, "")
            val_str = str(val) if has_val else "Not measured"
            status_str = _evaluate_cwv_status(key, val if has_val else None)
            src_str = "Lighthouse / PSI" if has_val else "Unavailable"
            cwv_rows.append([
                Paragraph(f"<b>{_clean_pdf_text(label)}</b>", tbl_cell_style),
                Paragraph(
                    _clean_pdf_text(val_str),
                    tbl_cell_style if has_val else tbl_cell_muted_style,
                ),
                Paragraph(_clean_pdf_text(status_str), tbl_cell_muted_style),
                Paragraph(_clean_pdf_text(src_str), tbl_cell_muted_style),
            ])

        cwv_table = Table(
            cwv_rows,
            colWidths=[5.1 * cm, 3.6 * cm, 5.5 * cm, content_width - 14.2 * cm],
            repeatRows=1,
            splitByRow=1,
        )
        cwv_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), PDF_BRAND_HEADER),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, PDF_SURFACE_LIGHT]),
            ("BOX", (0, 0), (-1, -1), 0.75, PDF_BORDER_LIGHT),
            ("INNERGRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#e2e8f0")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 3.8),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3.8),
            ("LEFTPADDING", (0, 0), (-1, -1), 7),
            ("RIGHTPADDING", (0, 0), (-1, -1), 7),
        ]))
        story.append(cwv_table)
    else:
        no_cwv_msg = (
            "Core Web Vitals were not measured because Google PageSpeed Insights did not return Lighthouse telemetry for this audit. "
            "Missing metrics are reported as unmeasured rather than zero."
        )
        story.append(Paragraph(_clean_pdf_text(no_cwv_msg), body_style))

    # ── 6. Score Methodology & Component Basis ────────────────────────────────
    story.append(Paragraph("Score Methodology &amp; Data Basis", section_hdr_style))
    method_rows: List[List[Any]] = [[
        Paragraph("Category", tbl_hdr_style),
        Paragraph("Score", tbl_hdr_style),
        Paragraph("Basis", tbl_hdr_style),
        Paragraph("Calculation &amp; Component Details", tbl_hdr_style),
    ]]

    for metric_key, metric_label in (
        ("ux_score", "UX Score"),
        ("accessibility", "Accessibility"),
        ("performance", "Performance"),
        ("seo", "SEO"),
    ):
        entry = score_breakdown.get(metric_key) if isinstance(score_breakdown.get(metric_key), dict) else {}
        available = bool(entry.get("available", True))
        raw_val = report.get(metric_key)
        score_text = "N/A" if not available or raw_val is None else f"{int(raw_val)}/100"
        basis_label = _basis_badge(metric_key, available)

        details_parts: List[str] = []
        if metric_key == "ux_score":
            formula = entry.get("formula")
            ux_heur = entry.get("ux_heuristics")
            subscores = entry.get("subscores") if isinstance(entry.get("subscores"), dict) else None
            if ux_heur is not None:
                if subscores:
                    details_parts.append(
                        f"UX Heuristics Component: {ux_heur}/100 "
                        f"(CTA {subscores.get('cta', 0)}/25, Nav {subscores.get('navigation', 0)}/20, "
                        f"Headings {subscores.get('headings', 0)}/20, Content {subscores.get('content', 0)}/20, "
                        f"Readability {subscores.get('readability', 0)}/15)."
                    )
                else:
                    details_parts.append(f"UX Heuristics Component: {ux_heur}/100 (static HTML structure).")
            elif entry.get("basis") in ("measured_only_html_unavailable", "html_unavailable") or diagnostics.get("html_available") is False:
                details_parts.append("UX Heuristics Component: Unavailable (HTML markup could not be inspected).")
            elif not score_breakdown:
                details_parts.append(
                    "Legacy report: detailed component subscores were not persisted in database."
                )

            if formula:
                details_parts.append(f"Formula: {formula}.")
            if entry.get("note"):
                details_parts.append(str(entry["note"]))
        elif metric_key == "seo":
            psi_seo = entry.get("psi_seo_score")
            html_seo = entry.get("html_seo_score")
            if psi_seo is not None and html_seo is not None:
                details_parts.append(
                    f"Component split: Lighthouse SEO {psi_seo}/100 (50%) + Static HTML SEO {html_seo}/100 (50%)."
                )
            if entry.get("note"):
                details_parts.append(str(entry["note"]))
        else:
            if entry.get("note"):
                details_parts.append(str(entry["note"]))

        if not details_parts:
            if data_source == "pagespeed":
                details_parts.append("Derived from measured Google PageSpeed Insights / Lighthouse audit.")
            else:
                details_parts.append("Derived from static HTML inspection heuristics (PageSpeed unavailable).")

        method_rows.append([
            Paragraph(f"<b>{_clean_pdf_text(metric_label)}</b>", tbl_cell_style),
            Paragraph(f"<b>{_clean_pdf_text(score_text)}</b>", tbl_cell_style),
            Paragraph(_clean_pdf_text(basis_label), tbl_cell_muted_style),
            Paragraph(_clean_pdf_text(" ".join(details_parts)), tbl_cell_muted_style),
        ])

    method_table = Table(
        method_rows,
        colWidths=[2.8 * cm, 1.8 * cm, 3.6 * cm, content_width - 8.2 * cm],
        repeatRows=1,
        splitByRow=1,
    )
    method_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), PDF_BRAND_HEADER),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, PDF_SURFACE_LIGHT]),
        ("BOX", (0, 0), (-1, -1), 0.75, PDF_BORDER_LIGHT),
        ("INNERGRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#e2e8f0")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
    ]))
    story.append(method_table)

    # ── 7. Strengths & Key Technical Diagnostics ──────────────────────────────
    strengths, key_findings = _extract_strengths_and_findings(report, diagnostics, cwv)
    if strengths:
        strength_items = [Paragraph("Strengths Observed", section_hdr_style)]
        for st in strengths:
            strength_items.append(Paragraph(f"\u2022 {_clean_pdf_text(st)}", bullet_style))
        story.append(KeepTogether(strength_items[:3]))
        for extra in strength_items[3:]:
            story.append(extra)

    if key_findings:
        finding_items = [Paragraph("Key Technical Findings", section_hdr_style)]
        for kf in key_findings:
            finding_items.append(Paragraph(f"\u2022 {_clean_pdf_text(kf)}", bullet_style))
        story.append(KeepTogether(finding_items[:3]))
        for extra in finding_items[3:]:
            story.append(extra)

    # ── 8. Analysis Scope & Limitations ───────────────────────────────────────
    if not limitations:
        if html_avail_flag is False:
            limitations = [
                f"Direct HTML inspection could not be completed ({html_status_val or 'unavailable'}); structural HTML elements and heuristics are unavailable.",
                (
                    "Google PageSpeed Insights telemetry was preserved without applying a false missing-HTML penalty."
                    if data_source == "pagespeed"
                    else "Google PageSpeed Insights did not run; Core Web Vitals and measured browser scores were unavailable."
                ),
            ]
        else:
            limitations = (
                [
                    "Static HTML elements were inspected directly alongside Google PageSpeed Insights metrics where returned.",
                    "Live user keyboard navigation and full-site multi-page crawling were not performed.",
                ]
                if data_source == "pagespeed"
                else [
                    "PageSpeed Insights did not run; Performance is estimated from raw HTML transfer time/size only (real browser Core Web Vitals not measured).",
                    "Only static HTML was inspected; rendered contrast, JS hydration, and live keyboard focus were not tested.",
                ]
            )
    limit_lead = [
        Paragraph("Analysis Scope &amp; Limitations", section_hdr_style),
        Paragraph(f"\u2022 {_clean_pdf_text(limitations[0])}", bullet_style),
    ]
    story.append(KeepTogether(limit_lead))
    for lim in limitations[1:6]:
        story.append(Paragraph(f"\u2022 {_clean_pdf_text(lim)}", bullet_style))

    # ── 9. Recommendations Section ────────────────────────────────────────────
    sug_heading = (
        "Recommendations (Claude AI)"
        if suggestion_source == "claude_ai"
        else "Recommendations (Rule-Based Diagnostics)"
    )

    total_recs = len(norm_suggestions)
    high_cnt = sum(1 for item in norm_suggestions if item["priority"] == "High")
    med_cnt = sum(1 for item in norm_suggestions if item["priority"] == "Medium")
    low_cnt = sum(1 for item in norm_suggestions if item["priority"] == "Low")

    rec_summary_text = (
        f"<b>Findings Overview:</b> {total_recs} total "
        f"(<b>High:</b> {high_cnt}, <b>Medium:</b> {med_cnt}, <b>Low:</b> {low_cnt})  |  "
        f"<b>Source:</b> {_clean_pdf_text(suggestion_source_label)}"
    )
    rec_summary_box = Table(
        [[Paragraph(rec_summary_text, ParagraphStyle("RecSum", parent=body_style, fontSize=8.8, leading=12))]],
        colWidths=[content_width],
    )
    rec_summary_box.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), PDF_BRAND_TINT),
        ("BOX", (0, 0), (-1, -1), 0.75, PDF_BRAND_BORDER),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
    ]))
    story.append(CondPageBreak(5.2 * cm))
    story.append(KeepTogether([
        Paragraph(sug_heading, section_hdr_style),
        rec_summary_box,
        Spacer(1, 0.22 * cm),
    ]))

    if norm_suggestions:
        pri_col_w = 2.4 * cm
        rec_col_w = 4.9 * cm
        exp_col_w = content_width - pri_col_w - rec_col_w  # 10.1 cm wide for explanation & action

        sug_rows: List[List[Any]] = [[
            Paragraph("Priority", ParagraphStyle("HdrC", parent=tbl_hdr_style, alignment=TA_CENTER)),
            Paragraph("Recommendation", tbl_hdr_style),
            Paragraph("Explanation &amp; Suggested Action", tbl_hdr_style),
        ]]

        table_style_cmds: List[Any] = [
            ("BACKGROUND", (0, 0), (-1, 0), PDF_BRAND_HEADER),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, PDF_SURFACE_LIGHT]),
            ("BOX", (0, 0), (-1, -1), 0.75, PDF_BORDER_LIGHT),
            ("INNERGRID", (0, 0), (-1, -1), 0.4, PDF_BORDER_LIGHT),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 7),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ("LEFTPADDING", (0, 0), (-1, -1), 7),
            ("RIGHTPADDING", (0, 0), (-1, -1), 7),
        ]

        rec_title_style = ParagraphStyle(
            "RecTitleCell", parent=styles["Normal"],
            fontName="Helvetica-Bold", fontSize=9.0, leading=12.5,
            textColor=PDF_INK_PRIMARY, spaceAfter=3, wordWrap="CJK",
        )
        rec_meta_style = ParagraphStyle(
            "RecMetaCell", parent=styles["Normal"],
            fontName="Helvetica", fontSize=7.8, leading=10.5,
            textColor=PDF_INK_MUTED,
        )
        exp_cell_style = ParagraphStyle(
            "ExpCell", parent=styles["Normal"],
            fontName="Helvetica", fontSize=8.6, leading=12.2,
            textColor=PDF_INK_PRIMARY, spaceAfter=3, wordWrap="CJK",
        )
        act_cell_style = ParagraphStyle(
            "ActCell", parent=styles["Normal"],
            fontName="Helvetica", fontSize=8.6, leading=12.2,
            textColor=PDF_INK_SECONDARY, wordWrap="CJK",
        )

        for row_idx, item in enumerate(norm_suggestions, start=1):
            p_cfg = PRIORITY_STYLES.get(item["priority"], PRIORITY_STYLES["Low"])
            pri_badge = Paragraph(
                f'<font color="{p_cfg["text"].hexval()}"><b>{_clean_pdf_text(item["priority"])}</b></font>',
                ParagraphStyle("PriCell", parent=styles["Normal"], fontSize=8.6, leading=12, alignment=TA_CENTER, wordWrap="CJK"),
            )
            table_style_cmds.append(("BACKGROUND", (0, row_idx), (0, row_idx), p_cfg["bg"]))

            rec_cell = [
                Paragraph(_clean_pdf_text(item["title"]), rec_title_style),
                Paragraph(
                    f"<b>Category:</b> {_clean_pdf_text(item['category'])}<br/>"
                    f"<b>Source:</b> {_clean_pdf_text(item['finding_source'])}",
                    rec_meta_style,
                ),
            ]
            exp_cell = [
                Paragraph(
                    f"<b>Why it matters / Evidence:</b> {_clean_pdf_text(item['explanation'])}",
                    exp_cell_style,
                ),
                Paragraph(
                    f"<b>Suggested action:</b> {_clean_pdf_text(item['suggested_action'])}",
                    act_cell_style,
                ),
            ]
            sug_rows.append([pri_badge, rec_cell, exp_cell])

        sug_table = Table(
            sug_rows,
            colWidths=[pri_col_w, rec_col_w, exp_col_w],
            repeatRows=1,
            splitByRow=1,
        )
        sug_table.setStyle(TableStyle(table_style_cmds))
        story.append(sug_table)
    else:
        empty_box = Table(
            [[
                Paragraph(
                    "<b>No actionable issues were identified in this category.</b> "
                    "Evaluated checks passed for the inspected scope; review Analysis Scope &amp; Limitations above for coverage boundaries.",
                    ParagraphStyle("EmptyRec", parent=body_style, fontSize=9.0, leading=13, textColor=PDF_INK_SECONDARY),
                )
            ]],
            colWidths=[content_width],
        )
        empty_box.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), PDF_SURFACE_LIGHT),
            ("BOX", (0, 0), (-1, -1), 0.75, PDF_BORDER_LIGHT),
            ("TOPPADDING", (0, 0), (-1, -1), 8),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ("LEFTPADDING", (0, 0), (-1, -1), 10),
            ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ]))
        story.append(empty_box)

    footer_summary = f"Smart UX Analyzer · Metrics: {data_source_label} · Suggestions: {suggestion_source_label}"
    doc.build(
        story,
        canvasmaker=lambda *args, **kwargs: _NumberedReportCanvas(
            *args,
            report_url=report_url,
            footer_text=footer_summary,
            **kwargs,
        ),
    )
    return buffer.getvalue()


# ──────────────────────────────────────────────────────────────────────────────
# Rate Limiter, Google ID Token Verification & Reset Email Helpers
# ──────────────────────────────────────────────────────────────────────────────


class _SlidingWindowRateLimiter:
    """Thread-safe bounded in-memory sliding-window rate limiter keyed by bucket+identity."""

    _PRUNE_INTERVAL = 64

    def __init__(self, max_keys: int = RATE_LIMIT_MAX_KEYS) -> None:
        self._lock = threading.Lock()
        self._max_keys = max(1, int(max_keys))
        self._hits: "OrderedDict[str, Tuple[deque, int]]" = OrderedDict()
        self._ops = 0

    def _prune_expired_locked(self, now: float) -> None:
        stale_keys = []
        for k, (q, win) in self._hits.items():
            cutoff = now - win
            while q and q[0] <= cutoff:
                q.popleft()
            if not q:
                stale_keys.append(k)
        for k in stale_keys:
            del self._hits[k]

    def check(self, key: str, limit: int, window_seconds: int) -> Tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            self._ops += 1
            if self._ops >= self._PRUNE_INTERVAL:
                self._ops = 0
                self._prune_expired_locked(now)

            entry = self._hits.get(key)
            if entry is not None:
                q, _ = entry
                while q and q[0] <= cutoff:
                    q.popleft()
                self._hits[key] = (q, window_seconds)
                self._hits.move_to_end(key)
            else:
                if len(self._hits) >= self._max_keys:
                    self._prune_expired_locked(now)
                    while len(self._hits) >= self._max_keys:
                        self._hits.popitem(last=False)
                q = deque()
                self._hits[key] = (q, window_seconds)

            if len(q) >= limit:
                retry_after = max(1, int(window_seconds - (now - q[0])) + 1)
                return False, retry_after

            q.append(now)
            return True, 0

    def prune_expired(self) -> int:
        now = time.monotonic()
        with self._lock:
            before = len(self._hits)
            self._prune_expired_locked(now)
            return before - len(self._hits)

    def size(self) -> int:
        with self._lock:
            return len(self._hits)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()
            self._ops = 0


_rate_limiter = _SlidingWindowRateLimiter()


def _normalize_ip_str(raw: str) -> Optional[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    cleaned = raw.strip().split("%")[0]
    if not cleaned:
        return None
    try:
        ip_obj = ipaddress.ip_address(cleaned)
    except ValueError:
        return None
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped:
        return ip_obj.ipv4_mapped
    return ip_obj


def _client_ip(
    request: Request,
    trusted_networks: Optional[Tuple[Union[ipaddress.IPv4Network, ipaddress.IPv6Network], ...]] = None,
) -> str:
    nets = TRUSTED_PROXY_NETWORKS if trusted_networks is None else trusted_networks
    direct_host = request.client.host if request.client and request.client.host else ""
    direct_ip = _normalize_ip_str(direct_host)

    if direct_ip is None:
        return direct_host or "unknown"

    if nets and any(direct_ip in net for net in nets):
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            parts = [p.strip() for p in forwarded.split(",") if p.strip()]
            last_valid: Optional[str] = None
            for part in reversed(parts):
                hop_ip = _normalize_ip_str(part)
                if hop_ip is None:
                    break
                last_valid = str(hop_ip)
                if not any(hop_ip in net for net in nets):
                    return str(hop_ip)
            if last_valid is not None:
                return last_valid

    return str(direct_ip)


def rate_limit_ip(bucket: str, limit: int, window_seconds: int = 60):
    def _dep(request: Request) -> None:
        key = f"{bucket}:ip:{_client_ip(request)}"
        allowed, retry_after = _rate_limiter.check(key, limit, window_seconds)
        if not allowed:
            raise HTTPException(
                status_code=429,
                detail=f"Rate limit exceeded. Please retry in {retry_after} seconds.",
            )
    return _dep


def _fetch_google_jwks(force_refresh: bool = False) -> List[Dict[str, Any]]:
    global _google_jwks_last_refresh
    wait_started = time.monotonic()

    with _google_jwks_lock:
        if not force_refresh and "keys" in _google_jwks_cache:
            return _google_jwks_cache["keys"]
        if (
            force_refresh
            and _google_jwks_last_refresh > wait_started
            and "keys" in _google_jwks_cache
        ):
            return _google_jwks_cache["keys"]
        try:
            r = httpx.get(GOOGLE_JWKS_URL, timeout=10)
            r.raise_for_status()
            keys = r.json().get("keys", [])
            if not isinstance(keys, list) or not keys:
                raise ValueError("Empty Google JWKS")
            _google_jwks_cache["keys"] = keys
            _google_jwks_last_refresh = time.monotonic()
            return keys
        except Exception as exc:
            logger.warning("Failed to fetch Google JWKS: %s", type(exc).__name__)
            raise HTTPException(status_code=503, detail="Unable to verify Google Sign-In at this time.")


def _verify_google_id_token(id_token: str) -> Dict[str, Any]:
    if not GOOGLE_CLIENT_ID:
        raise HTTPException(
            status_code=503,
            detail="Google Sign-In is not configured on the server (GOOGLE_CLIENT_ID missing).",
        )
    try:
        header = jose_jwt.get_unverified_header(id_token)
    except JWTError:
        raise HTTPException(status_code=401, detail="Invalid Google ID token format.")

    if header.get("alg") != "RS256" or not header.get("kid"):
        raise HTTPException(status_code=401, detail="Unsupported or malformed Google ID token header.")

    kid = header["kid"]
    keys = _fetch_google_jwks(force_refresh=False)
    matching_key = next((k for k in keys if k.get("kid") == kid), None)
    if matching_key is None:
        keys = _fetch_google_jwks(force_refresh=True)
        matching_key = next((k for k in keys if k.get("kid") == kid), None)

    if matching_key is None:
        raise HTTPException(status_code=401, detail="Google ID token signing key is unrecognized.")

    try:
        claims = jose_jwt.decode(
            id_token,
            matching_key,
            algorithms=["RS256"],
            audience=GOOGLE_CLIENT_ID,
            options={"verify_iss": False},
        )
    except JWTError:
        raise HTTPException(status_code=401, detail="Google ID token signature or audience check failed.")

    if claims.get("iss") not in ("https://accounts.google.com", "accounts.google.com"):
        raise HTTPException(status_code=401, detail="Invalid Google ID token issuer.")

    if claims.get("email_verified") is not True:
        raise HTTPException(status_code=401, detail="Google account email is not verified.")

    email = str(claims.get("email") or "").strip().lower()
    sub = str(claims.get("sub") or "").strip()
    if not email or not sub:
        raise HTTPException(status_code=401, detail="Google ID token is missing required identity claims.")

    return claims


def _is_email_configured() -> bool:
    return bool(SMTP_HOST and (SMTP_FROM or SMTP_USER))


def _send_reset_email(to_email: str, raw_token: str) -> None:
    sender = SMTP_FROM or SMTP_USER
    msg = EmailMessage()
    msg["Subject"] = "Smart UX Analyzer — Password Reset"
    msg["From"] = sender
    msg["To"] = to_email
    msg.set_content(
        "You requested a password reset for Smart UX Analyzer.\n\n"
        f"Use this single-use reset token within {RESET_TOKEN_EXPIRE_MINUTES} minutes:\n\n"
        f"{raw_token}\n\n"
        "If you did not request this, you can safely ignore this email."
    )
    with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=10) as smtp:
        smtp.starttls()
        if SMTP_USER and SMTP_PASS:
            smtp.login(SMTP_USER, SMTP_PASS)
        smtp.send_message(msg)


# ──────────────────────────────────────────────────────────────────────────────
# FastAPI App
# ──────────────────────────────────────────────────────────────────────────────

app = FastAPI(
    title="Smart UX Analyzer",
    description=(
        "Production-grade AI-Powered UI/UX Analysis Engine. "
        "Combines Google PageSpeed Insights v5 + Claude AI + HTML heuristics."
    ),
    version="3.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept"],
)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    logger.info("→ %s %s", request.method, request.url.path)
    start = time.perf_counter()
    response = await call_next(request)
    elapsed = time.perf_counter() - start
    logger.info("← %s %s %s (%.2fs)", request.method, request.url.path, response.status_code, elapsed)
    return response


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    return JSONResponse(status_code=exc.status_code, content={"error": exc.detail})


# ── Health ─────────────────────────────────────────────────────────────────────


@app.get("/health")
@app.get("/healthz")
def health_check():
    psi_key = os.getenv("PAGESPEED_API_KEY", "")
    anthropic_key = os.getenv("ANTHROPIC_API_KEY", "")
    return {
        "status": "ok",
        "version": "3.0.0",
        "pagespeed_enabled": is_valid_key(psi_key),
        "ai_suggestions_enabled": is_valid_key(anthropic_key),
    }


# ── Analyze + Save ────────────────────────────────────────────────────────────

@app.post(
    "/analyze",
    response_model=AnalyzeResponse,
    dependencies=[Depends(rate_limit_ip("analyze_ip", limit=20, window_seconds=60))],
)
async def analyze(
    payload: AnalyzeRequest,
    current_user: dict = Depends(get_current_user),
):
    user_id = str(current_user["id"])
    allowed_u, retry_u = _rate_limiter.check(f"analyze:user:{user_id}", limit=10, window_seconds=60)
    if not allowed_u:
        raise HTTPException(
            status_code=429,
            detail=f"Analysis rate limit exceeded. Please retry in {retry_u} seconds.",
        )

    url = str(payload.url)
    # Validate target URL immediately off the event loop before scheduling concurrent tasks
    await _validate_and_resolve_url_async(url)
    logger.info("🔍 Analyzing target URL for user_id=%s", user_id)

    # Run HTML fetch + PageSpeed API concurrently
    fetch_task = asyncio.to_thread(_fetch_html_sync, url)
    psi_task = fetch_pagespeed(url)

    raw_fetch, raw_psi = await asyncio.gather(fetch_task, psi_task, return_exceptions=True)
    psi = raw_psi if isinstance(raw_psi, dict) else {"available": False, "core_web_vitals": {}}
    psi_available = bool(psi.get("available"))

    if isinstance(raw_fetch, HTTPException):
        detail_l = str(raw_fetch.detail or "").lower()
        is_ssrf_or_not_found = (
            raw_fetch.status_code in (400, 404, 413, 415)
            or "private" in detail_l
            or "internal" in detail_l
            or "not allowed" in detail_l
            or "resolve" in detail_l
        )
        if is_ssrf_or_not_found or not psi_available:
            raise raw_fetch
        inferred_status = "bot_challenge" if raw_fetch.status_code in (403, 429) else "http_error"
        fetch_result = {
            "html": "",
            "status_code": raw_fetch.status_code,
            "final_url": url,
            "content_type": None,
            "byte_size": 0,
            "redirect_count": 0,
            "response_time": 0.0,
            "html_inspection_status": inferred_status,
            "html_inspection_reason": str(raw_fetch.detail),
        }
    elif isinstance(raw_fetch, Exception):
        logger.error("HTML fetch failed for user_id=%s: %s", user_id, type(raw_fetch).__name__)
        if not psi_available:
            raise HTTPException(status_code=502, detail="Analysis failed while contacting target website.")
        fetch_result = {
            "html": "",
            "status_code": None,
            "final_url": url,
            "content_type": None,
            "byte_size": 0,
            "redirect_count": 0,
            "response_time": 0.0,
            "html_inspection_status": "fetch_error",
            "html_inspection_reason": f"HTML fetch failed ({type(raw_fetch).__name__}).",
        }
    else:
        fetch_result = raw_fetch

    fetch_status = fetch_result.get("html_inspection_status")
    if fetch_status in ("bot_challenge", "http_error", "fetch_error") and not psi_available:
        http_err = 403 if fetch_result.get("status_code") in (403, 999) else 503
        raise HTTPException(
            status_code=http_err,
            detail=fetch_result.get("html_inspection_reason")
            or "HTML inspection failed or was blocked, and PageSpeed telemetry was unavailable.",
        )

    page_data = parse_html(
        fetch_result.get("html", ""),
        base_url=url,
        inspection_status=fetch_status,
        inspection_reason=fetch_result.get("html_inspection_reason"),
    )
    page_data["response_time"] = fetch_result.get("response_time", 0.0)
    page_data["http_status"] = fetch_result.get("status_code")
    page_data["final_url"] = fetch_result.get("final_url") or url
    page_data["content_type"] = fetch_result.get("content_type")
    page_data["byte_size"] = fetch_result.get("byte_size", page_data.get("html_size_bytes", 0))
    page_data["redirect_count"] = fetch_result.get("redirect_count", 0)

    if page_data.get("parse_failed") and not psi_available:
        raise HTTPException(
            status_code=502,
            detail=page_data.get("html_inspection_reason")
            or "HTML parsing failed and PageSpeed telemetry was unavailable.",
        )

    if _is_html_inspection_ok(page_data):
        resource_summary = await asyncio.to_thread(_probe_internal_resources_sync, url, page_data)
    else:
        resource_summary = {
            "checked_count": 0,
            "broken_internal_links": [],
            "missing_assets": [],
            "unverified_count": 0,
        }
    scores = calculate_scores(page_data, psi, resource_summary=resource_summary)
    analysis_meta = _build_analysis_metadata(page_data, psi, scores, resource_summary=resource_summary)

    # Generate suggestions (Claude AI or rule-based fallback)
    suggestions, suggestion_source = await generate_ai_suggestions(
        url, page_data, psi, scores, resource_summary=resource_summary
    )

    core_web_vitals = psi.get("core_web_vitals", {}) if psi["available"] else {}
    data_source = "pagespeed" if psi["available"] else "html_only"
    created_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    # Persist to SQLite
    with get_db() as conn:
        cursor = conn.execute(
            """
            INSERT INTO reports
              (user_id, url, ux_score, accessibility, performance, seo,
               suggestions, core_web_vitals, data_source, suggestion_source, analysis_meta, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id, url,
                scores["ux_score"], scores["accessibility"],
                scores["performance"], scores["seo"],
                json.dumps([s.model_dump() for s in suggestions]),
                json.dumps(core_web_vitals),
                data_source,
                suggestion_source,
                json.dumps(analysis_meta),
                created_at,
            ),
        )
        report_id = cursor.lastrowid
        conn.commit()

    logger.info(
        "✅ Report %d | user_id=%s | perf=%s seo=%s access=%s ux=%s | data_source=%s | suggestion_source=%s",
        report_id, user_id, scores["performance"], scores["seo"],
        scores["accessibility"], scores["ux_score"], data_source, suggestion_source,
    )

    cwv_model = CoreWebVitals(**core_web_vitals) if core_web_vitals else CoreWebVitals()

    return AnalyzeResponse(
        id=report_id,
        url=url,
        ux_score=scores["ux_score"],
        accessibility=scores["accessibility"],
        performance=scores["performance"],
        seo=scores["seo"],
        core_web_vitals=cwv_model,
        suggestions=suggestions,
        data_source=data_source,
        suggestion_source=suggestion_source,
        score_breakdown=analysis_meta.get("score_breakdown"),
        diagnostics=analysis_meta.get("diagnostics"),
        limitations=analysis_meta.get("limitations", []),
        created_at=created_at,
    )


# ── Reports CRUD ──────────────────────────────────────────────────────────────

def _row_to_report(row: sqlite3.Row) -> dict:
    keys = row.keys()
    cwv_raw = row["core_web_vitals"] if "core_web_vitals" in keys else "{}"
    try:
        cwv = json.loads(cwv_raw) if cwv_raw else {}
    except Exception:
        cwv = {}
    if not isinstance(cwv, dict):
        cwv = {}

    raw_data_source = (row["data_source"] if "data_source" in keys else "") or ""
    if raw_data_source:
        data_source = raw_data_source
    else:
        data_source = "pagespeed" if any(v for v in cwv.values() if v) else "html_only"

    raw_sug_source = (row["suggestion_source"] if "suggestion_source" in keys else "") or ""
    suggestion_source = raw_sug_source or "rule_based_fallback"

    meta_raw = row["analysis_meta"] if "analysis_meta" in keys else "{}"
    try:
        meta = json.loads(meta_raw) if meta_raw else {}
    except Exception:
        meta = {}
    if not isinstance(meta, dict):
        meta = {}

    limitations = meta.get("limitations")
    diag_meta = meta.get("diagnostics") if isinstance(meta.get("diagnostics"), dict) else {}
    if not isinstance(limitations, list) or not limitations:
        if diag_meta.get("html_available") is False:
            limitations = [
                f"Direct HTML inspection could not complete ({diag_meta.get('html_inspection_status') or 'unavailable'}); structural HTML checks were suppressed.",
                (
                    "Google PageSpeed Insights telemetry was preserved without applying a false missing-HTML penalty."
                    if data_source == "pagespeed"
                    else "Google PageSpeed Insights did not run; Core Web Vitals and measured browser scores were unavailable."
                ),
            ]
        else:
            limitations = (
                [
                    "Static HTML was inspected alongside Google PageSpeed Insights metrics; live browser keyboard navigation and multi-page crawling were not performed.",
                ]
                if data_source == "pagespeed"
                else [
                    "PageSpeed Insights did not run; Performance is estimated from HTML download timing/size only, and browser Core Web Vitals were not measured.",
                ]
            )

    return {
        "id": row["id"],
        "user_id": row["user_id"],
        "url": row["url"],
        "ux_score": row["ux_score"],
        "accessibility": row["accessibility"],
        "performance": row["performance"],
        "seo": row["seo"],
        "suggestions": json.loads(row["suggestions"]),
        "core_web_vitals": cwv,
        "data_source": data_source,
        "suggestion_source": suggestion_source,
        "score_breakdown": meta.get("score_breakdown"),
        "diagnostics": meta.get("diagnostics"),
        "limitations": limitations,
        "created_at": row["created_at"],
    }


def _get_owned_report_or_raise(report_id: int, current_user: dict) -> sqlite3.Row:
    with get_db() as conn:
        row = conn.execute("SELECT * FROM reports WHERE id = ?", (report_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"Report {report_id} not found.")
    if str(row["user_id"]) != str(current_user["id"]):
        raise HTTPException(status_code=403, detail="You do not have permission to access this report.")
    return row


@app.get(
    "/reports",
    dependencies=[Depends(rate_limit_ip("api", limit=60, window_seconds=60))],
)
def list_reports(
    user_id: Optional[str] = Query(default=None),
    current_user: dict = Depends(get_current_user),
):
    auth_uid = str(current_user["id"])
    if user_id is not None and str(user_id) != auth_uid:
        raise HTTPException(status_code=403, detail="Cannot access another user's reports.")
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM reports WHERE user_id = ? ORDER BY id DESC", (auth_uid,)
        ).fetchall()
    return [_row_to_report(r) for r in rows]


@app.get(
    "/reports/{report_id}",
    dependencies=[Depends(rate_limit_ip("api", limit=60, window_seconds=60))],
)
def get_report(report_id: int, current_user: dict = Depends(get_current_user)):
    row = _get_owned_report_or_raise(report_id, current_user)
    return _row_to_report(row)


@app.delete(
    "/reports/{report_id}",
    dependencies=[Depends(rate_limit_ip("api", limit=60, window_seconds=60))],
)
def delete_report(report_id: int, current_user: dict = Depends(get_current_user)):
    _get_owned_report_or_raise(report_id, current_user)
    with get_db() as conn:
        result = conn.execute(
            "DELETE FROM reports WHERE id = ? AND user_id = ?",
            (report_id, str(current_user["id"])),
        )
        conn.commit()
    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail=f"Report {report_id} not found.")
    return {"deleted": report_id}


@app.get(
    "/reports/{report_id}/pdf",
    dependencies=[Depends(rate_limit_ip("api", limit=60, window_seconds=60))],
)
def download_pdf(report_id: int, current_user: dict = Depends(get_current_user)):
    row = _get_owned_report_or_raise(report_id, current_user)
    report = _row_to_report(row)
    pdf_bytes = generate_pdf_report(report)
    safe_url = re.sub(r"[^A-Za-z0-9._-]", "_", report["url"].replace("https://", "").replace("http://", ""))[:40]
    filename = f"ux-report-{report_id}-{safe_url}.pdf"
    return StreamingResponse(
        BytesIO(pdf_bytes),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ── User Profile ──────────────────────────────────────────────────────────────

def _ensure_same_user(target_user_id: str, current_user: dict) -> str:
    auth_uid = str(current_user["id"])
    if str(target_user_id) != auth_uid:
        raise HTTPException(status_code=403, detail="Cannot access or modify another user's account.")
    return auth_uid


@app.get(
    "/profile/{user_id}",
    response_model=UserProfile,
    dependencies=[Depends(rate_limit_ip("api", limit=60, window_seconds=60))],
)
def get_profile(user_id: str, current_user: dict = Depends(get_current_user)):
    auth_uid = _ensure_same_user(user_id, current_user)
    auth_email = str(current_user.get("email") or "")
    with get_db() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (auth_uid,)).fetchone()
    if not row:
        return UserProfile(
            id=auth_uid,
            name=current_user.get("name", ""),
            email=auth_email,
            phone="",
            created_at=current_user.get("created_at", datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")),
        )
    return UserProfile(
        id=row["id"],
        name=row["name"],
        email=auth_email or row["email"],
        phone=row["phone"],
        created_at=row["created_at"],
    )


@app.put(
    "/profile/{user_id}",
    response_model=UserProfile,
    dependencies=[Depends(rate_limit_ip("api", limit=60, window_seconds=60))],
)
def upsert_profile(user_id: str, payload: UserProfileUpdate, current_user: dict = Depends(get_current_user)):
    auth_uid = _ensure_same_user(user_id, current_user)
    auth_email = str(current_user.get("email") or "").strip()
    requested_email = payload.email.strip()
    if requested_email and requested_email.lower() != auth_email.lower():
        raise HTTPException(
            status_code=400,
            detail="Account email cannot be changed without email verification.",
        )

    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO users (id, name, email, phone, created_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name  = excluded.name,
                email = excluded.email,
                phone = excluded.phone
            """,
            (auth_uid, payload.name.strip(), auth_email, payload.phone.strip(), now),
        )
        if payload.name.strip():
            conn.execute(
                "UPDATE auth_users SET name = ? WHERE id = ?",
                (payload.name.strip(), current_user["id"]),
            )
        conn.commit()
        row = conn.execute("SELECT * FROM users WHERE id = ?", (auth_uid,)).fetchone()
    return UserProfile(
        id=row["id"],
        name=row["name"],
        email=auth_email or row["email"],
        phone=row["phone"],
        created_at=row["created_at"],
    )


@app.get(
    "/stats/{user_id}",
    dependencies=[Depends(rate_limit_ip("api", limit=60, window_seconds=60))],
)
def get_user_stats(user_id: str, current_user: dict = Depends(get_current_user)):
    auth_uid = _ensure_same_user(user_id, current_user)
    with get_db() as conn:
        rows = conn.execute(
            "SELECT ux_score, accessibility, performance, seo FROM reports WHERE user_id = ?",
            (auth_uid,),
        ).fetchall()
    if not rows:
        return {"total_analyses": 0, "avg_ux": 0, "avg_accessibility": 0,
                "avg_performance": 0, "avg_seo": 0}
    n = len(rows)
    return {
        "total_analyses": n,
        "avg_ux": round(sum(r["ux_score"] for r in rows) / n),
        "avg_accessibility": round(sum(r["accessibility"] for r in rows) / n),
        "avg_performance": round(sum(r["performance"] for r in rows) / n),
        "avg_seo": round(sum(r["seo"] for r in rows) / n),
    }


# ── User Settings ─────────────────────────────────────────────────────────────

@app.get(
    "/settings/{user_id}",
    response_model=SettingsResponse,
    dependencies=[Depends(rate_limit_ip("api", limit=60, window_seconds=60))],
)
def get_user_settings(user_id: str, current_user: dict = Depends(get_current_user)):
    auth_uid = _ensure_same_user(user_id, current_user)
    with get_db() as conn:
        row = conn.execute(
            "SELECT dark_mode, auto_analysis, data_sharing FROM user_settings WHERE user_id = ?",
            (auth_uid,),
        ).fetchone()
    if not row:
        return SettingsResponse(user_id=auth_uid, dark_mode=True, auto_analysis=False, data_sharing=False)
    return SettingsResponse(
        user_id=auth_uid,
        dark_mode=bool(row["dark_mode"]),
        auto_analysis=bool(row["auto_analysis"]),
        data_sharing=bool(row["data_sharing"]),
    )


@app.post(
    "/settings/update",
    response_model=SettingsResponse,
    dependencies=[Depends(rate_limit_ip("api", limit=60, window_seconds=60))],
)
def update_user_settings(payload: SettingsUpdate, current_user: dict = Depends(get_current_user)):
    auth_uid = str(current_user["id"])
    if payload.user_id is not None and str(payload.user_id) != auth_uid:
        raise HTTPException(status_code=403, detail="Cannot modify another user's settings.")
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO user_settings (user_id, dark_mode, auto_analysis, data_sharing, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                dark_mode = excluded.dark_mode,
                auto_analysis = excluded.auto_analysis,
                data_sharing = excluded.data_sharing,
                updated_at = excluded.updated_at
            """,
            (auth_uid, int(payload.dark_mode), int(payload.auto_analysis),
             int(payload.data_sharing), now, now),
        )
        conn.commit()
    return SettingsResponse(user_id=auth_uid, dark_mode=payload.dark_mode,
                            auto_analysis=payload.auto_analysis, data_sharing=payload.data_sharing)


# ── Authentication ─────────────────────────────────────────────────────────────

@app.post(
    "/auth/register",
    response_model=TokenResponse,
    dependencies=[Depends(rate_limit_ip("auth", limit=10, window_seconds=60))],
)
def register(payload: UserRegister):
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    normalized_email = payload.email.lower().strip()
    with get_db() as conn:
        existing = conn.execute(
            "SELECT id FROM auth_users WHERE email = ?", (normalized_email,)
        ).fetchone()
        if existing:
            raise HTTPException(status_code=409, detail="An account with this email already exists.")
        hashed = hash_password(payload.password)
        cursor = conn.execute(
            "INSERT INTO auth_users (name, email, password_hash, created_at) VALUES (?, ?, ?, ?)",
            (payload.name.strip(), normalized_email, hashed, now),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM auth_users WHERE id = ?", (cursor.lastrowid,)).fetchone()
    token = create_access_token(row["id"], row["email"], int(row["token_version"] or 0))
    logger.info("👤 New user registered: id=%s", row["id"])
    return TokenResponse(
        access_token=token,
        user=AuthUserResponse(id=row["id"], name=row["name"], email=row["email"],
                              profile_image=row["profile_image"], created_at=row["created_at"]),
    )


@app.post(
    "/auth/login",
    response_model=TokenResponse,
    dependencies=[Depends(rate_limit_ip("auth", limit=10, window_seconds=60))],
)
def login(payload: UserLogin):
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM auth_users WHERE email = ?", (payload.email.lower().strip(),)
        ).fetchone()
    if not row or not row["password_hash"]:
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    if not verify_password(payload.password, row["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    token = create_access_token(row["id"], row["email"], int(row["token_version"] or 0))
    logger.info("🔐 User logged in: id=%s", row["id"])
    return TokenResponse(
        access_token=token,
        user=AuthUserResponse(id=row["id"], name=row["name"], email=row["email"],
                              profile_image=row["profile_image"], created_at=row["created_at"]),
    )


@app.post(
    "/auth/social-login",
    response_model=TokenResponse,
    dependencies=[Depends(rate_limit_ip("auth", limit=10, window_seconds=60))],
)
def social_login(payload: SocialLogin):
    claims = _verify_google_id_token(payload.id_token)
    verified_email = str(claims["email"]).lower().strip()
    verified_sub = str(claims["sub"]).strip()
    verified_name = str(claims.get("name") or claims.get("given_name") or verified_email.split("@")[0]).strip()
    verified_picture = claims.get("picture")
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM auth_users WHERE email = ?", (verified_email,)
        ).fetchone()
        if row:
            if row["google_id"] and row["google_id"] != verified_sub:
                raise HTTPException(status_code=401, detail="Google account mismatch for this email.")
            if not row["google_id"] or (verified_picture and row["profile_image"] != verified_picture):
                conn.execute(
                    "UPDATE auth_users SET google_id = ?, profile_image = ? WHERE id = ?",
                    (verified_sub, verified_picture or row["profile_image"], row["id"]),
                )
                conn.commit()
                row = conn.execute("SELECT * FROM auth_users WHERE id = ?", (row["id"],)).fetchone()
        else:
            cursor = conn.execute(
                "INSERT INTO auth_users (name, email, google_id, profile_image, created_at) VALUES (?,?,?,?,?)",
                (verified_name, verified_email, verified_sub, verified_picture, now),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM auth_users WHERE id = ?", (cursor.lastrowid,)).fetchone()
    token = create_access_token(row["id"], row["email"], int(row["token_version"] or 0))
    logger.info("🔐 Social login verified: id=%s", row["id"])
    return TokenResponse(
        access_token=token,
        user=AuthUserResponse(id=row["id"], name=row["name"], email=row["email"],
                              profile_image=row["profile_image"], created_at=row["created_at"]),
    )


@app.get("/auth/me", response_model=AuthUserResponse)
def get_me(current_user: dict = Depends(get_current_user)):
    return AuthUserResponse(
        id=current_user["id"], name=current_user["name"],
        email=current_user["email"], profile_image=current_user.get("profile_image"),
        created_at=current_user["created_at"],
    )


def _process_password_reset_task(normalized_email: str) -> None:
    """Create a reset token and dispatch email out-of-band to avoid HTTP timing side channels."""
    raw_token: Optional[str] = None
    recipient_email: Optional[str] = None

    with get_db() as conn:
        row = conn.execute(
            "SELECT id, email FROM auth_users WHERE email = ?", (normalized_email,)
        ).fetchone()
        if row:
            raw_token = secrets.token_urlsafe(32)
            token_hash = hashlib.sha256(raw_token.encode()).hexdigest()
            now_dt = datetime.now(timezone.utc)
            now_iso = now_dt.isoformat()
            expires_iso = (now_dt + timedelta(minutes=RESET_TOKEN_EXPIRE_MINUTES)).isoformat()

            conn.execute(
                "UPDATE password_reset_tokens SET used_at = ? WHERE user_id = ? AND used_at IS NULL",
                (now_iso, row["id"]),
            )
            conn.execute(
                """
                INSERT INTO password_reset_tokens (user_id, token_hash, expires_at, used_at, created_at)
                VALUES (?, ?, ?, NULL, ?)
                """,
                (row["id"], token_hash, expires_iso, now_iso),
            )
            conn.commit()
            recipient_email = row["email"]

    if raw_token and recipient_email:
        try:
            _send_reset_email(recipient_email, raw_token)
        except Exception as exc:
            logger.warning("Failed to dispatch password reset email: %s", type(exc).__name__)


@app.post(
    "/auth/forgot-password",
    dependencies=[Depends(rate_limit_ip("auth", limit=10, window_seconds=60))],
)
def forgot_password(payload: ForgotPasswordRequest, background_tasks: BackgroundTasks):
    email_configured = _is_email_configured()
    normalized_email = payload.email.lower().strip()

    if not email_configured:
        logger.warning("Password reset requested, but no email delivery provider is configured.")
        return {
            "message": "Password reset email delivery is not configured on this server. Please contact support.",
            "email_delivery_configured": False,
        }

    background_tasks.add_task(_process_password_reset_task, normalized_email)
    return {
        "message": "If an account exists for that email, password reset instructions have been sent.",
        "email_delivery_configured": True,
    }


@app.post(
    "/auth/reset-password",
    dependencies=[Depends(rate_limit_ip("auth", limit=10, window_seconds=60))],
)
def reset_password(payload: ResetPasswordRequest):
    raw_token = payload.token.strip()
    if not raw_token:
        raise HTTPException(status_code=400, detail="Reset token is invalid, expired, or already used.")
    token_hash = hashlib.sha256(raw_token.encode()).hexdigest()
    now_dt = datetime.now(timezone.utc)
    now_iso = now_dt.isoformat()

    with get_db() as conn:
        token_row = conn.execute(
            "SELECT id, user_id, expires_at, used_at FROM password_reset_tokens WHERE token_hash = ?",
            (token_hash,),
        ).fetchone()
        if not token_row or token_row["used_at"] is not None:
            raise HTTPException(status_code=400, detail="Reset token is invalid, expired, or already used.")

        try:
            expires_dt = datetime.fromisoformat(token_row["expires_at"])
        except Exception:
            raise HTTPException(status_code=400, detail="Reset token is invalid, expired, or already used.")

        if expires_dt <= now_dt:
            raise HTTPException(status_code=400, detail="Reset token is invalid, expired, or already used.")

        # Atomically claim single-use token
        upd = conn.execute(
            "UPDATE password_reset_tokens SET used_at = ? WHERE id = ? AND used_at IS NULL",
            (now_iso, token_row["id"]),
        )
        if upd.rowcount == 0:
            raise HTTPException(status_code=400, detail="Reset token is invalid, expired, or already used.")

        conn.execute(
            "UPDATE auth_users SET password_hash = ?, token_version = COALESCE(token_version, 0) + 1 WHERE id = ?",
            (hash_password(payload.new_password), token_row["user_id"]),
        )
        conn.commit()
    return {"message": "Password reset successfully. You may now log in."}


# ──────────────────────────────────────────────────────────────────────────────
# Entrypoint
# ──────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("PORT", 8000))
    logger.info("🚀 Starting Smart UX Analyzer v3.0 on port %d", port)
    logger.info("   PageSpeed API: %s", "✅ Enabled" if PAGESPEED_API_KEY else "⚠️  Not configured (HTML-only mode)")
    logger.info("   Claude AI:     %s", "✅ Enabled" if ANTHROPIC_API_KEY else "⚠️  Not configured (rule-based suggestions)")
    uvicorn.run("main:app", host="0.0.0.0", port=port, reload=False)
