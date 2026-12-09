import asyncio
import hashlib
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient
from jose import jwt as jose_jwt

sys.dont_write_bytecode = True

REPO_ROOT = Path(__file__).resolve().parent.parent
REAL_DB = REPO_ROOT / "backend" / "ux_analyzer.db"
BEFORE_SHA = hashlib.sha256(REAL_DB.read_bytes()).hexdigest() if REAL_DB.exists() else None

tmpdir = Path(tempfile.mkdtemp(prefix="ux_phase2b_test_"))
tmp_db = tmpdir / "phase2b_test.db"
if REAL_DB.exists():
    shutil.copy2(REAL_DB, tmp_db)

os.environ["SMART_UX_DB_PATH"] = str(tmp_db)
sys.path.insert(0, str(REPO_ROOT / "backend"))
import main as backend_main  # noqa: E402


def _make_fake_request(client_host: str, xff: str = ""):
    headers = {}
    if xff:
        headers["x-forwarded-for"] = xff
    return SimpleNamespace(
        client=SimpleNamespace(host=client_host) if client_host is not None else None,
        headers=headers,
    )


def run_phase2b_tests():
    passed = 0
    failed = 0

    def check(name: str, cond: bool, detail=""):
        nonlocal passed, failed
        if cond:
            passed += 1
            print(f"PASS: {name}")
        else:
            failed += 1
            print(f"FAIL: {name} -> {detail}")

    client = TestClient(backend_main.app)
    backend_main._rate_limiter.reset()

    # ── 1. F-01: X-Forwarded-For spoofing, trusted proxy CIDRs & memory bounds ─
    # Default config has empty TRUSTED_PROXY_NETWORKS -> XFF is ignored completely
    check(
        "f01_default_ignores_xff_spoof",
        backend_main._client_ip(_make_fake_request("203.0.113.5", "1.2.3.4")) == "203.0.113.5",
    )

    # Configured trusted proxies: untrusted direct IP still ignored; trusted proxy uses right-most untrusted IP
    trusted = backend_main._parse_trusted_proxy_cidrs("10.0.0.0/8, 127.0.0.1/32, bad-cidr")
    check("f01_parse_trusted_cidrs_skips_invalid", len(trusted) == 2)
    check(
        "f01_untrusted_direct_ip_ignores_xff",
        backend_main._client_ip(_make_fake_request("198.51.100.10", "8.8.8.8"), trusted) == "198.51.100.10",
    )
    check(
        "f01_trusted_proxy_extracts_real_client",
        backend_main._client_ip(_make_fake_request("10.1.2.3", "9.9.9.9, 198.51.100.42, 10.0.0.5"), trusted)
        == "198.51.100.42",
    )
    check(
        "f01_trusted_proxy_malformed_xff_falls_back",
        backend_main._client_ip(_make_fake_request("10.1.2.3", "garbage-header"), trusted) == "10.1.2.3",
    )

    # Integration: spoofed X-Forwarded-For over /auth/login still hits 429 on 11th request
    backend_main._rate_limiter.reset()
    statuses = []
    for i in range(11):
        r = client.post(
            "/auth/login",
            headers={"X-Forwarded-For": f"203.0.113.{i + 1}"},
            json={"email": "nobody.f01@test.local", "password": "wrong"},
        )
        statuses.append(r.status_code)
    check(
        "f01_http_spoofed_xff_rate_limited_429",
        statuses[:10].count(401) == 10 and statuses[10] == 429,
        statuses,
    )

    # Bounded rate limiter memory & expired entry pruning
    small_limiter = backend_main._SlidingWindowRateLimiter(max_keys=5)
    for i in range(12):
        small_limiter.check(f"bucket:ip:{i}", limit=5, window_seconds=60)
    check("f01_limiter_bounded_max_keys", small_limiter.size() <= 5, f"size={small_limiter.size()}")

    short_limiter = backend_main._SlidingWindowRateLimiter(max_keys=10)
    short_limiter.check("expire:1", limit=5, window_seconds=0)
    short_limiter.check("expire:2", limit=5, window_seconds=0)
    time.sleep(0.01)
    pruned = short_limiter.prune_expired()
    check("f01_limiter_prunes_expired", pruned == 2 and short_limiter.size() == 0, (pruned, short_limiter.size()))

    # ── 2. F-02: Non-standard IPv4 forms blocked on direct URL + redirects & IPv6 Host ─
    non_standard_ips = [
        ("octal_0177", "http://0177.0.0.1/"),
        ("short_127_1", "http://127.1/"),
        ("decimal_int", "http://2130706433/"),
        ("hex_int", "http://0x7f000001/"),
    ]
    for label, u in non_standard_ips:
        try:
            backend_main._validate_and_resolve_url(u)
            check(f"f02_direct_{label}_blocked", False, f"unexpectedly allowed {u}")
        except Exception as exc:
            check(f"f02_direct_{label}_blocked", getattr(exc, "status_code", None) == 400, getattr(exc, "detail", str(exc)))

    # Redirect hop to each of the 4 non-standard IPv4 targets must be blocked (400) before connecting
    for label, redirect_target in non_standard_ips:
        hop_targets = []

        def fake_redirect_nonstd(scheme, resolved_ip, port, hostname, request_target, headers, timeout, deadline=None):
            hop_targets.append((hostname, resolved_ip))
            return 302, {"location": redirect_target}, b""

        with patch.object(
            backend_main.socket,
            "getaddrinfo",
            return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.215.14", 443))],
        ):
            with patch.object(backend_main, "_perform_pinned_get", side_effect=fake_redirect_nonstd):
                try:
                    backend_main._fetch_html_sync("https://example.com/start")
                    check(f"f02_redirect_{label}_blocked", False, f"redirect to {redirect_target} succeeded")
                except Exception as exc:
                    check(
                        f"f02_redirect_{label}_blocked",
                        getattr(exc, "status_code", None) == 400 and len(hop_targets) == 1,
                        (getattr(exc, "status_code", None), hop_targets),
                    )

    # Legitimate domain with leading numeric subdomain must still resolve normally
    with patch.object(
        backend_main.socket,
        "getaddrinfo",
        return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.215.14", 443))],
    ):
        scheme, host, port, rip, target = backend_main._validate_and_resolve_url("https://123.example.com/path")
        check("f02_numeric_subdomain_allowed", host == "123.example.com" and rip == "93.184.215.14")

    # IPv6 Host header formatting on default and non-default ports
    check(
        "f02_ipv6_host_default_port",
        backend_main._format_host_header("2001:4860:4860::8888", 443, 443) == "[2001:4860:4860::8888]",
    )
    check(
        "f02_ipv6_host_custom_port",
        backend_main._format_host_header("2001:4860:4860::8888", 8443, 443) == "[2001:4860:4860::8888]:8443",
    )

    # Verify _perform_pinned_get actually sets bracketed Host header & cleans up resources
    captured_host_hdr = {}
    ipv6_resp = MagicMock()
    ipv6_resp.status = 200
    ipv6_resp.headers = {"Content-Type": "text/html"}
    ipv6_resp.stream.return_value = [b"<html><title>IPv6</title></html>"]
    ipv6_pool = MagicMock()

    def capture_urlopen(**kw):
        captured_host_hdr["Host"] = kw["headers"].get("Host")
        return ipv6_resp

    ipv6_pool.urlopen.side_effect = capture_urlopen
    with patch.object(backend_main.urllib3, "HTTPSConnectionPool", return_value=ipv6_pool):
        status, _, body = backend_main._perform_pinned_get(
            "https", "2001:4860:4860::8888", 8443, "2001:4860:4860::8888", "/", {}, 15
        )
    check(
        "f02_pinned_get_ipv6_host_header",
        status == 200 and captured_host_hdr.get("Host") == "[2001:4860:4860::8888]:8443",
        captured_host_hdr,
    )

    # ── 3. F-03: Total request deadline (redirects + slow chunks), resource cleanup & async DNS ─
    # Slow redirect chain exceeding total wall-clock budget
    def slow_redirect(scheme, resolved_ip, port, hostname, request_target, headers, timeout, deadline=None):
        time.sleep(0.08)
        return 302, {"location": "https://example.com/hop2"}, b""

    with patch.object(
        backend_main.socket,
        "getaddrinfo",
        return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.215.14", 443))],
    ):
        with patch.object(backend_main, "_perform_pinned_get", side_effect=slow_redirect):
            try:
                backend_main._fetch_html_sync("https://example.com/start", total_timeout=0.12)
                check("f03_redirect_total_deadline_504", False, "did not timeout")
            except Exception as exc:
                check("f03_redirect_total_deadline_504", getattr(exc, "status_code", None) == 504, str(exc))

    # Slow streamed response chunks hitting deadline + resource cleanup verified
    slow_resp = MagicMock()
    slow_resp.status = 200
    slow_resp.headers = {"Content-Type": "text/html"}

    def slow_chunk_gen(chunk_size):
        yield b"<html>"
        time.sleep(0.18)
        yield b"<body>slow</body></html>"

    slow_resp.stream.side_effect = slow_chunk_gen
    slow_pool = MagicMock()
    slow_pool.urlopen.return_value = slow_resp

    with patch.object(
        backend_main.socket,
        "getaddrinfo",
        return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.215.14", 443))],
    ):
        with patch.object(backend_main.urllib3, "HTTPSConnectionPool", return_value=slow_pool):
            try:
                backend_main._fetch_html_sync("https://example.com/slow-stream", total_timeout=0.10)
                check("f03_slow_stream_deadline_504", False, "did not timeout")
            except Exception as exc:
                check(
                    "f03_slow_stream_deadline_504",
                    getattr(exc, "status_code", None) == 504
                    and slow_resp.close.called
                    and slow_resp.release_conn.called
                    and slow_pool.close.called,
                    (getattr(exc, "status_code", None), slow_resp.close.called, slow_pool.close.called),
                )

    # Non-blocking DNS on asyncio event loop
    async def test_nonblocking_dns():
        ticks = 0

        def blocking_dns(*args, **kwargs):
            time.sleep(0.15)
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.215.14", 443))]

        async def ticker():
            nonlocal ticks
            for _ in range(5):
                await asyncio.sleep(0.02)
                ticks += 1

        with patch.object(backend_main.socket, "getaddrinfo", side_effect=blocking_dns):
            await asyncio.gather(
                backend_main._validate_and_resolve_url_async("https://example.com/"),
                ticker(),
            )
        return ticks

    observed_ticks = asyncio.run(test_nonblocking_dns())
    check("f03_dns_nonblocking_event_loop", observed_ticks == 5, f"ticks={observed_ticks}")

    # ── 4. F-09: Redirect 3xx without Location produces clear invalid-redirect 502 ─
    with patch.object(
        backend_main.socket,
        "getaddrinfo",
        return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.215.14", 443))],
    ):
        with patch.object(
            backend_main,
            "_perform_pinned_get",
            return_value=(302, {}, b""),
        ):
            try:
                backend_main._fetch_html_sync("https://example.com/bad-redir")
                check("f09_302_missing_location_502", False, "succeeded unexpectedly")
            except Exception as exc:
                detail = str(getattr(exc, "detail", ""))
                check(
                    "f09_302_missing_location_502",
                    getattr(exc, "status_code", None) == 502
                    and "Location header" in detail
                    and "maximum redirect limit" not in detail,
                    detail,
                )

    # ── 5. F-04: JWT require_exp, malformed sub 401, & revocation on password reset ─
    backend_main._rate_limiter.reset()
    reg_res = client.post(
        "/auth/register",
        json={"name": "JWT User", "email": "jwt.f04@test.local", "password": "Password123!"},
    )
    check("f04_register_200", reg_res.status_code == 200, reg_res.text)
    uid_f04 = reg_res.json()["user"]["id"]
    old_token = reg_res.json()["access_token"]

    # Missing exp claim rejected (401)
    no_exp_tok = jose_jwt.encode(
        {"sub": str(uid_f04), "email": "jwt.f04@test.local", "tv": 0},
        backend_main.SECRET_KEY,
        algorithm=backend_main.ALGORITHM,
    )
    check(
        "f04_missing_exp_401",
        client.get("/auth/me", headers={"Authorization": f"Bearer {no_exp_tok}"}).status_code == 401,
    )

    # Malformed sub claims must return 401 cleanly (never 500 ValueError)
    exp_future = datetime.now(timezone.utc) + timedelta(hours=1)
    for bad_label, bad_sub in [("alpha", "not-an-int"), ("bool_like", True), ("negative", "-5")]:
        bad_sub_tok = jose_jwt.encode(
            {"sub": bad_sub, "email": "jwt.f04@test.local", "tv": 0, "exp": exp_future},
            backend_main.SECRET_KEY,
            algorithm=backend_main.ALGORITHM,
        )
        r_bad = client.get("/auth/me", headers={"Authorization": f"Bearer {bad_sub_tok}"})
        check(f"f04_malformed_sub_{bad_label}_401", r_bad.status_code == 401, r_bad.status_code)

    # Valid old token works before reset
    check(
        "f04_pre_reset_token_works_200",
        client.get("/auth/me", headers={"Authorization": f"Bearer {old_token}"}).status_code == 200,
    )

    # Perform password reset -> old token must immediately fail 401, new login token works
    captured_reset_toks = []
    with patch.object(backend_main, "_is_email_configured", return_value=True):
        with patch.object(
            backend_main,
            "_send_reset_email",
            side_effect=lambda to_e, tok: captured_reset_toks.append(tok),
        ):
            r_fp = client.post("/auth/forgot-password", json={"email": "jwt.f04@test.local"})
    check("f04_forgot_pw_200", r_fp.status_code == 200 and len(captured_reset_toks) == 1)

    r_rst = client.post(
        "/auth/reset-password",
        json={"token": captured_reset_toks[0], "new_password": "ResetPassword999!"},
    )
    check("f04_reset_pw_200", r_rst.status_code == 200, r_rst.text)
    check(
        "f04_old_jwt_revoked_401",
        client.get("/auth/me", headers={"Authorization": f"Bearer {old_token}"}).status_code == 401,
    )

    r_new_login = client.post(
        "/auth/login",
        json={"email": "jwt.f04@test.local", "password": "ResetPassword999!"},
    )
    new_token = r_new_login.json()["access_token"]
    check(
        "f04_post_reset_login_works_200",
        r_new_login.status_code == 200
        and client.get("/auth/me", headers={"Authorization": f"Bearer {new_token}"}).status_code == 200,
    )

    # ── 6. F-05: Password-reset timing & uniform HTTP response over raw ASGI ────
    async def run_asgi_post(email_val: str):
        body_bytes = f'{{"email": "{email_val}"}}'.encode()
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "path": "/auth/forgot-password",
            "raw_path": b"/auth/forgot-password",
            "query_string": b"",
            "headers": [
                (b"host", b"testserver"),
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body_bytes)).encode()),
            ],
            "client": ("127.0.0.1", 12345),
            "server": ("testserver", 80),
        }
        recv_sent = False

        async def receive():
            nonlocal recv_sent
            if not recv_sent:
                recv_sent = True
                return {"type": "http.request", "body": body_bytes, "more_body": False}
            return {"type": "http.disconnect"}

        resp_chunks = []
        resp_done_at = None

        async def send(message):
            nonlocal resp_done_at
            if message["type"] == "http.response.body":
                resp_chunks.append(message.get("body", b""))
                if not message.get("more_body", False):
                    resp_done_at = time.perf_counter()

        t0 = time.perf_counter()
        await backend_main.app(scope, receive, send)
        return (resp_done_at - t0), b"".join(resp_chunks)

    smtp_finished = threading.Event()

    def very_slow_smtp(to_e: str, tok: str):
        time.sleep(0.35)
        smtp_finished.set()

    backend_main._rate_limiter.reset()
    with patch.object(backend_main, "_is_email_configured", return_value=True):
        with patch.object(backend_main, "_send_reset_email", side_effect=very_slow_smtp):
            dt_exists, raw_exists = asyncio.run(run_asgi_post("jwt.f04@test.local"))
            dt_missing, raw_missing = asyncio.run(run_asgi_post("no-such-user.f05@test.local"))

    check(
        "f05_http_response_nonblocking_on_slow_smtp",
        dt_exists < 0.15 and dt_missing < 0.15 and raw_exists == raw_missing,
        f"dt_exists={dt_exists:.3f}s dt_missing={dt_missing:.3f}s",
    )

    # ── 7. F-06: Concurrent Google JWKS cache & PSI inflight cache access ───────
    backend_main._google_jwks_cache.clear()
    backend_main._google_jwks_last_refresh = 0.0
    http_get_calls = 0
    calls_lock = threading.Lock()

    def slow_jwks_get(url, timeout=10):
        nonlocal http_get_calls
        time.sleep(0.08)
        with calls_lock:
            http_get_calls += 1
        resp = MagicMock()
        resp.raise_for_status = lambda: None
        resp.json.return_value = {"keys": [{"kid": "rotated-kid", "kty": "RSA"}]}
        return resp

    with patch.object(backend_main.httpx, "get", side_effect=slow_jwks_get):
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: backend_main._fetch_google_jwks(force_refresh=True), range(8)))

    check(
        "f06_concurrent_jwks_coalesced_threadsafe",
        http_get_calls == 1 and all(r[0]["kid"] == "rotated-kid" for r in results),
        f"http_get_calls={http_get_calls}",
    )

    # Concurrent fetch_pagespeed deduplication + _psi_cache lock protection
    backend_main._psi_cache.clear()
    psi_call_count = 0

    async def fake_call_psi(client, url, strategy):
        nonlocal psi_call_count
        await asyncio.sleep(0.05)
        psi_call_count += 1
        return {
            "lighthouseResult": {
                "categories": {
                    "performance": {"score": 0.9},
                    "seo": {"score": 0.85},
                    "accessibility": {"score": 0.92},
                },
                "audits": {},
            }
        }

    async def test_concurrent_psi():
        with patch.object(
            backend_main.socket,
            "getaddrinfo",
            return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.215.14", 443))],
        ):
            with patch.object(backend_main, "_call_pagespeed", side_effect=fake_call_psi):
                return await asyncio.gather(
                    backend_main.fetch_pagespeed("https://example.com/psi-concurrent"),
                    backend_main.fetch_pagespeed("https://example.com/psi-concurrent"),
                    backend_main.fetch_pagespeed("https://example.com/psi-concurrent"),
                )

    psi_results = asyncio.run(test_concurrent_psi())
    # Only 1 mobile + 1 desktop call (2 calls total) instead of 6 for 3 concurrent requests
    check(
        "f06_concurrent_psi_deduplicated",
        psi_call_count == 2 and all(r["available"] for r in psi_results),
        f"psi_call_count={psi_call_count}",
    )

    # ── 8. F-10 & F-11: Profile email consistency & frontend guard checks ──────
    # Owner trying to alter email via PUT /profile/{uid} gets 400; auth email stays authoritative
    hdr_f04 = {"Authorization": f"Bearer {new_token}"}
    r_prof_bad = client.put(
        f"/profile/{uid_f04}",
        headers=hdr_f04,
        json={"name": "JWT User Renamed", "email": "spoofed@evil.example", "phone": "555-0100"},
    )
    check("f10_profile_email_change_rejected_400", r_prof_bad.status_code == 400, r_prof_bad.text)

    r_prof_ok = client.put(
        f"/profile/{uid_f04}",
        headers=hdr_f04,
        json={"name": "JWT User Renamed", "email": "jwt.f04@test.local", "phone": "555-0100"},
    )
    check(
        "f10_profile_same_email_update_200",
        r_prof_ok.status_code == 200 and r_prof_ok.json()["email"] == "jwt.f04@test.local",
        r_prof_ok.text,
    )
    check(
        "f10_profile_get_preserves_auth_email",
        client.get(f"/profile/{uid_f04}", headers=hdr_f04).json()["email"] == "jwt.f04@test.local",
    )

    # Frontend source regressions checks for F-10 & F-11
    fp_src = (REPO_ROOT / "app/(auth)/forgot-password/page.tsx").read_text()
    prof_src = (REPO_ROOT / "app/(main)/profile/page.tsx").read_text()
    rep_id_src = (REPO_ROOT / "app/(main)/reports/[id]/page.tsx").read_text()
    rep_list_src = (REPO_ROOT / "app/(main)/reports/page.tsx").read_text()

    check(
        "f11_forgot_pw_hides_form_when_smtp_unconfigured",
        "{!emailDeliveryConfigured ? (" in fp_src and "handleReset" in fp_src,
    )
    check(
        "f10_frontend_profile_email_locked",
        "disabled" in prof_src and "cannot be changed without email verification" in prof_src,
    )
    check(
        "f11_reports_detail_pdf_try_catch_finally",
        "try {" in rep_id_src and "finally {" in rep_id_src and "setDownloadError" in rep_id_src,
    )
    check(
        "f11_reports_list_pdf_try_catch_finally",
        "try {" in rep_list_src and "finally {" in rep_list_src and "setDownloadError" in rep_list_src,
    )

    # ── 9. Real DB untouched verification ──────────────────────────────────────
    after_sha = hashlib.sha256(REAL_DB.read_bytes()).hexdigest() if REAL_DB.exists() else None
    check("real_db_untouched", BEFORE_SHA == after_sha, f"{BEFORE_SHA} != {after_sha}")

    shutil.rmtree(tmpdir, ignore_errors=True)
    print(f"\nPHASE 2B REMEDIATION SUMMARY: passed={passed}, failed={failed}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    run_phase2b_tests()
