import base64
import hashlib
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from jose import jwt as jose_jwt

sys.dont_write_bytecode = True

REPO_ROOT = Path(__file__).resolve().parent.parent
REAL_DB = REPO_ROOT / "backend" / "ux_analyzer.db"
BEFORE_SHA = hashlib.sha256(REAL_DB.read_bytes()).hexdigest() if REAL_DB.exists() else None

tmpdir = Path(tempfile.mkdtemp(prefix="ux_phase2_sec_"))
tmp_db = tmpdir / "sec_test.db"
if REAL_DB.exists():
    shutil.copy2(REAL_DB, tmp_db)

os.environ["SMART_UX_DB_PATH"] = str(tmp_db)
sys.path.insert(0, str(REPO_ROOT / "backend"))
import main as backend_main  # noqa: E402


def _b64u(n: int) -> str:
    b = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _make_rsa_jwk_pair(kid: str = "google-test-kid"):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    priv_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    pub_nums = key.public_key().public_numbers()
    jwk = {
        "kty": "RSA",
        "kid": kid,
        "alg": "RS256",
        "use": "sig",
        "n": _b64u(pub_nums.n),
        "e": _b64u(pub_nums.e),
    }
    return priv_pem, jwk


def run_security_tests():
    passed = 0
    failed = 0

    def check(name, cond, detail=""):
        nonlocal passed, failed
        if cond:
            passed += 1
            print(f"PASS: {name}")
        else:
            failed += 1
            print(f"FAIL: {name} -> {detail}")

    client = TestClient(backend_main.app)
    backend_main._rate_limiter.reset()

    # ── 1. Missing / Weak SECRET_KEY fails closed on startup ──────────────────
    for bad_label, bad_secret in [
        ("missing", ""),
        ("default_example", "smart-ux-analyzer-jwt-secret-change-in-production-2024"),
        ("short", "too-short-secret"),
    ]:
        env = os.environ.copy()
        env["SMART_UX_DISABLE_DOTENV"] = "1"
        env["SECRET_KEY"] = bad_secret
        env["SMART_UX_DB_PATH"] = str(tmpdir / f"startup_{bad_label}.db")
        proc = subprocess.run(
            [sys.executable, "-B", "-c", "import sys; sys.path.insert(0, 'backend'); import main"],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
        )
        check(
            f"secret_key_fail_closed_{bad_label}",
            proc.returncode != 0 and "FATAL: SECRET_KEY" in proc.stderr,
            proc.stderr,
        )

    # ── 2. SSRF: Private, loopback, link-local, metadata, ports, credentials ──
    ssrf_urls = [
        ("loopback_v4", "http://127.0.0.1/"),
        ("loopback_alt", "http://127.0.1.1/"),
        ("unspecified_v4", "http://0.0.0.0/"),
        ("private_10", "http://10.0.0.1/"),
        ("private_172", "http://172.16.5.4/"),
        ("private_192", "http://192.168.1.1/"),
        ("cgnat_100", "http://100.64.0.1/"),
        ("aws_metadata", "http://169.254.169.254/latest/meta-data/"),
        ("loopback_v6", "http://[::1]/"),
        ("mapped_v6_loopback", "http://[::ffff:127.0.0.1]/"),
        ("mapped_v6_metadata", "http://[::ffff:169.254.169.254]/"),
        ("ula_v6", "http://[fc00::1]/"),
        ("bad_port_ssh", "http://8.8.8.8:22/"),
        ("bad_port_redis", "http://8.8.8.8:6379/"),
        ("embedded_creds", "http://user:pass@8.8.8.8/"),
    ]
    for label, u in ssrf_urls:
        try:
            backend_main._validate_and_resolve_url(u)
            check(f"ssrf_block_{label}", False, f"unexpectedly allowed {u}")
        except Exception as exc:
            check(f"ssrf_block_{label}", getattr(exc, "status_code", None) == 400, getattr(exc, "detail", str(exc)))

    # ── 3. SSRF: DNS resolution to private IP, dual-stack & gaierror ──────────
    with patch.object(
        backend_main.socket,
        "getaddrinfo",
        return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 80))],
    ):
        try:
            backend_main._validate_and_resolve_url("http://rebind.attacker.test/")
            check("ssrf_dns_private_blocked", False, "allowed private DNS result")
        except Exception as exc:
            check("ssrf_dns_private_blocked", getattr(exc, "status_code", None) == 400, str(exc))

    with patch.object(
        backend_main.socket,
        "getaddrinfo",
        return_value=[
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.215.14", 80)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", 80)),
        ],
    ):
        try:
            backend_main._validate_and_resolve_url("http://dualstack.attacker.test/")
            check("ssrf_dns_dualstack_metadata_blocked", False, "allowed dualstack metadata")
        except Exception as exc:
            check("ssrf_dns_dualstack_metadata_blocked", getattr(exc, "status_code", None) == 400, str(exc))

    with patch.object(backend_main.socket, "getaddrinfo", side_effect=socket.gaierror("NXDOMAIN")):
        try:
            backend_main._validate_and_resolve_url("http://nonexistent.invalid/")
            check("ssrf_dns_failure_502", False, "did not raise")
        except Exception as exc:
            check("ssrf_dns_failure_502", getattr(exc, "status_code", None) == 502, str(exc))

    # ── 4. SSRF: Pinned IP connection & Redirect to blocked destination ───────
    pinned_calls = []

    def fake_pinned_redirect(scheme, resolved_ip, port, hostname, request_target, headers, timeout):
        pinned_calls.append((scheme, resolved_ip, hostname, request_target))
        return 302, {"location": "http://169.254.169.254/latest/meta-data/"}, b""

    with patch.object(
        backend_main.socket,
        "getaddrinfo",
        return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.215.14", 443))],
    ):
        with patch.object(backend_main, "_perform_pinned_get", side_effect=fake_pinned_redirect):
            try:
                backend_main._fetch_html_sync("https://safe-redirect.example/start")
                check("ssrf_redirect_to_metadata_blocked", False, "redirect succeeded")
            except Exception as exc:
                check(
                    "ssrf_redirect_to_metadata_blocked",
                    getattr(exc, "status_code", None) == 400 and len(pinned_calls) == 1 and pinned_calls[0][1] == "93.184.215.14",
                    f"exc={exc}, pinned={pinned_calls}",
                )

    # Excessive redirect loop blocked
    def fake_infinite_redirect(scheme, resolved_ip, port, hostname, request_target, headers, timeout):
        return 302, {"location": "https://loop.example/next"}, b""

    with patch.object(
        backend_main.socket,
        "getaddrinfo",
        return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.215.14", 443))],
    ):
        with patch.object(backend_main, "_perform_pinned_get", side_effect=fake_infinite_redirect):
            try:
                backend_main._fetch_html_sync("https://loop.example/")
                check("ssrf_redirect_loop_blocked", False, "loop allowed")
            except Exception as exc:
                check("ssrf_redirect_loop_blocked", getattr(exc, "status_code", None) == 502, str(exc))

    # ── 5. Response size limit & unsupported content type in _perform_pinned_get
    big_resp = MagicMock()
    big_resp.status = 200
    big_resp.headers = {"Content-Type": "text/html"}
    big_resp.stream.return_value = [b"A" * (1024 * 1024)] * 6  # 6 MB > 5 MB
    big_pool = MagicMock()
    big_pool.urlopen.return_value = big_resp

    with patch.object(backend_main.urllib3, "HTTPSConnectionPool", return_value=big_pool):
        try:
            backend_main._perform_pinned_get("https", "93.184.215.14", 443, "example.com", "/", {}, 15)
            check("response_size_limit_5mb", False, "allowed 6MB body")
        except Exception as exc:
            check("response_size_limit_5mb", getattr(exc, "status_code", None) == 413, str(exc))

    bin_resp = MagicMock()
    bin_resp.status = 200
    bin_resp.headers = {"Content-Type": "application/pdf"}
    bin_pool = MagicMock()
    bin_pool.urlopen.return_value = bin_resp

    with patch.object(backend_main.urllib3, "HTTPSConnectionPool", return_value=bin_pool):
        try:
            backend_main._perform_pinned_get("https", "93.184.215.14", 443, "example.com", "/", {}, 15)
            check("content_type_binary_rejected", False, "allowed pdf")
        except Exception as exc:
            check("content_type_binary_rejected", getattr(exc, "status_code", None) == 415, str(exc))

    # ── 6. Unauthorized endpoint access (401) ─────────────────────────────────
    unauth_checks = [
        ("POST", "/analyze", {"url": "https://example.com"}),
        ("GET", "/reports", None),
        ("GET", "/reports/2", None),
        ("DELETE", "/reports/2", None),
        ("GET", "/reports/2/pdf", None),
        ("GET", "/profile/1", None),
        ("PUT", "/profile/1", {"name": "Hacker", "email": "h@x.com", "phone": ""}),
        ("GET", "/stats/1", None),
        ("GET", "/settings/1", None),
        ("POST", "/settings/update", {"user_id": "1", "dark_mode": False}),
        ("GET", "/auth/me", None),
    ]
    for method, path, body in unauth_checks:
        r = client.request(method, path, json=body)
        check(f"unauth_401_{method}_{path}", r.status_code == 401, f"status={r.status_code} body={r.text}")

    # Public health remains 200
    check("public_health_200", client.get("/health").status_code == 200)

    # ── 7. Cross-user access / ownership checks (IDOR) ────────────────────────
    backend_main._rate_limiter.reset()
    r_a = client.post("/auth/register", json={"name": "Alice", "email": "alice.sec@test.local", "password": "Password123!"})
    r_b = client.post("/auth/register", json={"name": "Bob", "email": "bob.sec@test.local", "password": "Password123!"})
    check("register_alice_bob", r_a.status_code == 200 and r_b.status_code == 200, (r_a.text, r_b.text))

    tok_a = r_a.json()["access_token"]
    uid_a = r_a.json()["user"]["id"]
    tok_b = r_b.json()["access_token"]
    uid_b = r_b.json()["user"]["id"]
    hdr_a = {"Authorization": f"Bearer {tok_a}"}
    hdr_b = {"Authorization": f"Bearer {tok_b}"}

    # Alice creates a report while attempting to spoof user_id=uid_b
    with patch.object(
        backend_main.socket,
        "getaddrinfo",
        return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.215.14", 443))],
    ):
        with patch.object(backend_main, "_fetch_html_sync", return_value={"html": "<html><title>A</title><body><h1>Hi</h1></body></html>", "status_code": 200, "response_time": 0.1}):
            with patch.object(backend_main, "fetch_pagespeed", new=AsyncMock(return_value={"available": False, "core_web_vitals": {}})):
                with patch.object(backend_main, "generate_ai_suggestions", new=AsyncMock(return_value=([], "rule_based_unconfigured"))):
                    r_create = client.post("/analyze", headers=hdr_a, json={"url": "https://example.com/", "user_id": str(uid_b)})
    check("analyze_auth_200", r_create.status_code == 200, r_create.text)
    rep_id = r_create.json()["id"]

    # Bob must NOT see Alice's report even though Alice sent spoofed user_id=uid_b
    check("idor_bob_list_reports_empty", client.get("/reports", headers=hdr_b).json() == [])
    check("idor_bob_query_alice_403", client.get(f"/reports?user_id={uid_a}", headers=hdr_b).status_code == 403)
    check("idor_bob_get_report_403", client.get(f"/reports/{rep_id}", headers=hdr_b).status_code == 403)
    check("idor_bob_pdf_report_403", client.get(f"/reports/{rep_id}/pdf", headers=hdr_b).status_code == 403)
    check("idor_bob_delete_report_403", client.delete(f"/reports/{rep_id}", headers=hdr_b).status_code == 403)
    check("idor_bob_get_profile_403", client.get(f"/profile/{uid_a}", headers=hdr_b).status_code == 403)
    check("idor_bob_put_profile_403", client.put(f"/profile/{uid_a}", headers=hdr_b, json={"name": "Pwn", "email": "x@y.com", "phone": ""}).status_code == 403)
    check("idor_bob_stats_403", client.get(f"/stats/{uid_a}", headers=hdr_b).status_code == 403)
    check("idor_bob_get_settings_403", client.get(f"/settings/{uid_a}", headers=hdr_b).status_code == 403)
    check("idor_bob_post_settings_403", client.post("/settings/update", headers=hdr_b, json={"user_id": str(uid_a), "dark_mode": False}).status_code == 403)

    # Alice owns her report & profile/settings
    check("owner_alice_get_report_200", client.get(f"/reports/{rep_id}", headers=hdr_a).status_code == 200)
    check("owner_alice_pdf_200", client.get(f"/reports/{rep_id}/pdf", headers=hdr_a).status_code == 200)
    check("owner_alice_profile_200", client.get(f"/profile/{uid_a}", headers=hdr_a).status_code == 200)
    check("owner_alice_delete_200", client.delete(f"/reports/{rep_id}", headers=hdr_a).status_code == 200)

    # ── 8. Google social login token verification ─────────────────────────────
    backend_main._rate_limiter.reset()
    # Reject old unverified {email, name} format
    r_old_social = client.post("/auth/social-login", json={"name": "Alice", "email": "alice.sec@test.local"})
    check("social_legacy_body_rejected_422", r_old_social.status_code == 422, r_old_social.status_code)

    priv_pem, pub_jwk = _make_rsa_jwk_pair("kid-valid")
    other_priv, _ = _make_rsa_jwk_pair("kid-other")
    orig_gcid = backend_main.GOOGLE_CLIENT_ID
    backend_main.GOOGLE_CLIENT_ID = "test-google-client-id.apps.googleusercontent.com"

    now_ts = int(time.time())
    valid_id_token = jose_jwt.encode(
        {
            "sub": "google-sub-999",
            "aud": backend_main.GOOGLE_CLIENT_ID,
            "iss": "https://accounts.google.com",
            "email": "guser.sec@gmail.com",
            "email_verified": True,
            "name": "Google Verified User",
            "exp": now_ts + 300,
        },
        priv_pem,
        algorithm="RS256",
        headers={"kid": "kid-valid"},
    )
    bad_sig_token = jose_jwt.encode(
        {
            "sub": "google-sub-999",
            "aud": backend_main.GOOGLE_CLIENT_ID,
            "iss": "https://accounts.google.com",
            "email": "alice.sec@test.local",
            "email_verified": True,
            "exp": now_ts + 300,
        },
        other_priv,
        algorithm="RS256",
        headers={"kid": "kid-valid"},
    )
    wrong_aud_token = jose_jwt.encode(
        {
            "sub": "g1",
            "aud": "evil-other-client-id",
            "iss": "https://accounts.google.com",
            "email": "guser.sec@gmail.com",
            "email_verified": True,
            "exp": now_ts + 300,
        },
        priv_pem,
        algorithm="RS256",
        headers={"kid": "kid-valid"},
    )
    unverified_email_token = jose_jwt.encode(
        {
            "sub": "g1",
            "aud": backend_main.GOOGLE_CLIENT_ID,
            "iss": "https://accounts.google.com",
            "email": "guser.sec@gmail.com",
            "email_verified": False,
            "exp": now_ts + 300,
        },
        priv_pem,
        algorithm="RS256",
        headers={"kid": "kid-valid"},
    )
    expired_token = jose_jwt.encode(
        {
            "sub": "g1",
            "aud": backend_main.GOOGLE_CLIENT_ID,
            "iss": "https://accounts.google.com",
            "email": "guser.sec@gmail.com",
            "email_verified": True,
            "exp": now_ts - 60,
        },
        priv_pem,
        algorithm="RS256",
        headers={"kid": "kid-valid"},
    )

    try:
        with patch.object(backend_main, "_fetch_google_jwks", return_value=[pub_jwk]):
            check("social_valid_google_jwt_200", client.post("/auth/social-login", json={"id_token": valid_id_token}).status_code == 200)
            check("social_forged_signature_401", client.post("/auth/social-login", json={"id_token": bad_sig_token}).status_code == 401)
            check("social_wrong_audience_401", client.post("/auth/social-login", json={"id_token": wrong_aud_token}).status_code == 401)
            check("social_unverified_email_401", client.post("/auth/social-login", json={"id_token": unverified_email_token}).status_code == 401)
            check("social_expired_jwt_401", client.post("/auth/social-login", json={"id_token": expired_token}).status_code == 401)
            check("social_garbage_jwt_401", client.post("/auth/social-login", json={"id_token": "not.a.valid.jwt.token.string"}).status_code == 401)

        backend_main.GOOGLE_CLIENT_ID = ""
        check("social_missing_server_client_id_503", client.post("/auth/social-login", json={"id_token": valid_id_token}).status_code == 503)
    finally:
        backend_main.GOOGLE_CLIENT_ID = orig_gcid

    # ── 9. Password reset token exposure, single-use & expiry ─────────────────
    backend_main._rate_limiter.reset()
    # A) Unconfigured email: never leaks token & gives identical response for existing vs missing email
    r_fp_exists = client.post("/auth/forgot-password", json={"email": "alice.sec@test.local"})
    r_fp_missing = client.post("/auth/forgot-password", json={"email": "nobody.sec@test.local"})
    check(
        "forgot_pw_no_token_leaked_and_uniform",
        "reset_token" not in r_fp_exists.json()
        and r_fp_exists.json() == r_fp_missing.json()
        and r_fp_exists.json().get("email_delivery_configured") is False,
        (r_fp_exists.json(), r_fp_missing.json()),
    )

    # B) Configured SMTP: token delivered out-of-band, works once, fails on replay
    captured_tokens = []

    def fake_smtp_send(to_email: str, raw_tok: str):
        captured_tokens.append((to_email, raw_tok))

    with patch.object(backend_main, "_is_email_configured", return_value=True):
        with patch.object(backend_main, "_send_reset_email", side_effect=fake_smtp_send):
            r_fp_smtp = client.post("/auth/forgot-password", json={"email": "alice.sec@test.local"})
    check(
        "forgot_pw_smtp_no_token_in_http",
        r_fp_smtp.status_code == 200 and "reset_token" not in r_fp_smtp.json() and len(captured_tokens) == 1,
        r_fp_smtp.json(),
    )
    issued_raw_tok = captured_tokens[0][1]
    r_reset_1 = client.post("/auth/reset-password", json={"token": issued_raw_tok, "new_password": "NewPassword456!"})
    check("reset_pw_first_use_200", r_reset_1.status_code == 200, r_reset_1.text)
    r_reset_replay = client.post("/auth/reset-password", json={"token": issued_raw_tok, "new_password": "HijackPassword!"})
    check("reset_pw_replay_blocked_400", r_reset_replay.status_code == 400, r_reset_replay.text)

    # New password works for login
    r_new_login = client.post("/auth/login", json={"email": "alice.sec@test.local", "password": "NewPassword456!"})
    check("login_with_new_password_200", r_new_login.status_code == 200)

    # ── 10. CORS configuration ────────────────────────────────────────────────
    check("cors_no_wildcard", "*" not in backend_main.ALLOWED_ORIGINS, backend_main.ALLOWED_ORIGINS)
    r_cors_ok = client.options(
        "/auth/login",
        headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "POST"},
    )
    check(
        "cors_allows_localhost_3000",
        r_cors_ok.headers.get("access-control-allow-origin") == "http://localhost:3000",
        dict(r_cors_ok.headers),
    )
    r_cors_evil = client.options(
        "/auth/login",
        headers={"Origin": "https://evil.attacker.example", "Access-Control-Request-Method": "POST"},
    )
    check(
        "cors_blocks_unlisted_origin",
        "access-control-allow-origin" not in {k.lower(): v for k, v in r_cors_evil.headers.items()},
        dict(r_cors_evil.headers),
    )

    # ── 11. Rate limiting on auth endpoint ────────────────────────────────────
    backend_main._rate_limiter.reset()
    statuses = [
        client.post("/auth/login", json={"email": "nobody@test.local", "password": "wrong"}).status_code
        for _ in range(11)
    ]
    check("rate_limit_auth_triggers_429", statuses[:10].count(401) == 10 and statuses[10] == 429, statuses)

    # ── 12. Real DB untouched ─────────────────────────────────────────────────
    after_sha = hashlib.sha256(REAL_DB.read_bytes()).hexdigest() if REAL_DB.exists() else None
    check("real_db_untouched", BEFORE_SHA == after_sha, f"{BEFORE_SHA} != {after_sha}")

    shutil.rmtree(tmpdir, ignore_errors=True)
    print(f"\nPHASE 2 SECURITY SUMMARY: passed={passed}, failed={failed}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    run_security_tests()
