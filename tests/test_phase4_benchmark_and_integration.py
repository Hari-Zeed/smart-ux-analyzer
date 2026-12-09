import base64
import hashlib
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import AsyncMock, patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from jose import jwt as jose_jwt

sys.dont_write_bytecode = True

REPO_ROOT = Path(__file__).resolve().parent.parent
REAL_DB = REPO_ROOT / "backend" / "ux_analyzer.db"
BEFORE_SHA = hashlib.sha256(REAL_DB.read_bytes()).hexdigest() if REAL_DB.exists() else None

tmpdir = Path(tempfile.mkdtemp(prefix="ux_phase4_bench_"))
tmp_db = tmpdir / "phase4_test.db"
if REAL_DB.exists():
    shutil.copy2(REAL_DB, tmp_db)

os.environ["SMART_UX_DB_PATH"] = str(tmp_db)
sys.path.insert(0, str(REPO_ROOT / "backend"))
import main as backend_main  # noqa: E402


def _make_rsa_jwk_pair(kid: str = "p4-kid"):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    priv_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    pub = key.public_key().public_numbers()

    def _b64u(n: int) -> str:
        b = n.to_bytes((n.bit_length() + 7) // 8, "big")
        return base64.urlsafe_b64encode(b).rstrip(b"=").decode()

    jwk = {"kty": "RSA", "kid": kid, "alg": "RS256", "use": "sig", "n": _b64u(pub.n), "e": _b64u(pub.e)}
    return priv_pem, jwk


def run_phase4_suite():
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

    # ── 1. Register user + test configured Google Login & Password Reset E2E ──
    reg = client.post(
        "/auth/register",
        json={"name": "Phase4 Owner", "email": "p4.owner@test.local", "password": "Password123!"},
    )
    check("p4_register_200", reg.status_code == 200, reg.text)
    owner_id = reg.json()["user"]["id"]
    owner_tok = reg.json()["access_token"]
    owner_hdr = {"Authorization": f"Bearer {owner_tok}"}

    # Configured Google OAuth end-to-end
    priv_pem, pub_jwk = _make_rsa_jwk_pair("p4-kid")
    orig_gcid = backend_main.GOOGLE_CLIENT_ID
    backend_main.GOOGLE_CLIENT_ID = "phase4-client-id.apps.googleusercontent.com"
    try:
        id_tok = jose_jwt.encode(
            {
                "sub": "p4-google-sub-1",
                "aud": backend_main.GOOGLE_CLIENT_ID,
                "iss": "https://accounts.google.com",
                "email": "p4.google@gmail.com",
                "email_verified": True,
                "name": "P4 Google User",
                "exp": int(time.time()) + 300,
            },
            priv_pem,
            algorithm="RS256",
            headers={"kid": "p4-kid"},
        )
        with patch.object(backend_main, "_fetch_google_jwks", return_value=[pub_jwk]):
            r_g = client.post("/auth/social-login", json={"id_token": id_tok})
        check(
            "p4_google_login_configured_200",
            r_g.status_code == 200 and r_g.json()["user"]["email"] == "p4.google@gmail.com",
            r_g.text,
        )
    finally:
        backend_main.GOOGLE_CLIENT_ID = orig_gcid

    # Configured SMTP password reset end-to-end -> revokes previous JWT
    captured_reset = []
    with patch.object(backend_main, "_is_email_configured", return_value=True):
        with patch.object(
            backend_main,
            "_send_reset_email",
            side_effect=lambda to_e, raw_t: captured_reset.append(raw_t),
        ):
            r_fp = client.post("/auth/forgot-password", json={"email": "p4.owner@test.local"})
    check("p4_smtp_forgot_pw_200", r_fp.status_code == 200 and len(captured_reset) == 1)

    r_rst = client.post(
        "/auth/reset-password",
        json={"token": captured_reset[0], "new_password": "Password456!"},
    )
    check("p4_smtp_reset_pw_200", r_rst.status_code == 200)
    check("p4_old_jwt_revoked_after_reset_401", client.get("/auth/me", headers=owner_hdr).status_code == 401)

    r_login2 = client.post("/auth/login", json={"email": "p4.owner@test.local", "password": "Password456!"})
    check("p4_login_after_reset_200", r_login2.status_code == 200)
    owner_hdr = {"Authorization": f"Bearer {r_login2.json()['access_token']}"}

    # ── 2. Legacy reports without Phase 3 analysis_meta serialize & export safely ─
    with sqlite3.connect(tmp_db) as conn:
        conn.execute("UPDATE reports SET user_id = ? WHERE id IN (2, 6, 9, 10, 11)", (str(owner_id),))
        conn.commit()

    legacy_list = client.get("/reports", headers=owner_hdr)
    check("p4_legacy_reports_list_200", legacy_list.status_code == 200 and len(legacy_list.json()) >= 5)
    for rep_id in (2, 9, 11):
        r_rep = client.get(f"/reports/{rep_id}", headers=owner_hdr)
        r_pdf = client.get(f"/reports/{rep_id}/pdf", headers=owner_hdr)
        body = r_rep.json()
        check(
            f"p4_legacy_report_{rep_id}_valid_and_pdf_ok",
            r_rep.status_code == 200
            and body.get("score_breakdown") is None
            and body.get("diagnostics") is None
            and isinstance(body.get("limitations"), list)
            and len(body["limitations"]) >= 1
            and r_pdf.status_code == 200
            and r_pdf.content.startswith(b"%PDF-"),
            (rep_id, r_rep.status_code, r_pdf.status_code),
        )

    # Confirm other user's reports remain protected (403)
    other_reg = client.post(
        "/auth/register",
        json={"name": "Other User", "email": "p4.other@test.local", "password": "Password123!"},
    )
    other_hdr = {"Authorization": f"Bearer {other_reg.json()['access_token']}"}
    check("p4_cross_user_report_403", client.get("/reports/9", headers=other_hdr).status_code == 403)
    check("p4_cross_user_pdf_403", client.get("/reports/9/pdf", headers=other_hdr).status_code == 403)
    check("p4_cross_user_profile_403", client.get(f"/profile/{owner_id}", headers=other_hdr).status_code == 403)

    # ── 3. Schema parity & Frontend 401/error handling code checks ────────────
    api_ts = (REPO_ROOT / "lib/api.ts").read_text()
    db_api_ts = (REPO_ROOT / "lib/db-api.ts").read_text()
    auth_ts = (REPO_ROOT / "lib/auth.ts").read_text()
    auth_ctx_ts = (REPO_ROOT / "contexts/auth-context.tsx").read_text()
    kpi_ts = (REPO_ROOT / "components/kpi-card.tsx").read_text()

    required_fields = [
        "ux_score", "accessibility", "performance", "seo", "core_web_vitals",
        "suggestions", "data_source", "suggestion_source", "score_breakdown",
        "diagnostics", "limitations", "created_at",
    ]
    check("p4_ts_schema_parity", all(f in api_ts for f in required_fields))
    check(
        "p4_frontend_401_session_expiry_wired",
        "notifyAuthExpired" in auth_ts
        and "AUTH_EXPIRED_EVENT" in auth_ctx_ts
        and "handleUnauthorized(res)" in db_api_ts
        and "notifyAuthExpired()" in api_ts,
    )
    check("p4_kpi_card_no_single_bar_or_red_normal_trend", "chartData.length >= 2" in kpi_ts and "lowerTrend.includes('saved')" in kpi_ts)

    # ── 4. Production environment fail-closed CORS & SECRET_KEY verification ──
    env_prod = os.environ.copy()
    env_prod["SMART_UX_DISABLE_DOTENV"] = "1"
    env_prod["SECRET_KEY"] = "P" * 40
    env_prod["ENVIRONMENT"] = "production"
    env_prod.pop("ALLOWED_ORIGINS", None)
    env_prod["SMART_UX_DB_PATH"] = str(tmpdir / "prod_cors.db")
    proc_cors = subprocess.run(
        [sys.executable, "-B", "-c", "import sys, json; sys.path.insert(0, 'backend'); import main; print(json.dumps(main.ALLOWED_ORIGINS))"],
        cwd=str(REPO_ROOT),
        env=env_prod,
        capture_output=True,
        text=True,
    )
    check(
        "p4_prod_cors_unset_fails_closed_empty",
        proc_cors.returncode == 0 and proc_cors.stdout.strip().endswith("[]"),
        (proc_cors.returncode, proc_cors.stdout, proc_cors.stderr),
    )

    # ── 5. Eight-site documented Benchmark Suite (HTML-only & PSI provenance) ─
    benchmark_cases = [
        (
            "1_static_html",
            "https://bench-static.example/",
            """<!doctype html><html lang="en"><head>
            <title>Benchmark Clean Business Landing Page With Ideal SEO Title</title>
            <meta name="description" content="Complete semantic business website with clean navigation landmarks, clear CTAs, valid canonical link, OG metadata, schema, and labeled controls.">
            <meta name="viewport" content="width=device-width, initial-scale=1">
            <link rel="canonical" href="https://bench-static.example/">
            <meta property="og:title" content="Static Bench"><meta property="og:image" content="https://bench-static.example/og.png">
            <script type="application/ld+json">{"@context":"https://schema.org"}</script>
            </head><body>
            <header><a href="#main">Skip to content</a><nav><a href="/a">A</a> <a href="/b">B</a></nav></header>
            <main id="main"><h1>Fast Reliable Services</h1>
            <p>""" + ("Reliable clear copy for visitors evaluating value quickly without clutter. " * 25) + """</p>
            <p>Second structured paragraph reinforcing domain expertise and onboarding guidance.</p>
            <h2>Features</h2><p>Third paragraph.</p><h3>Details</h3>
            <img src="/hero.jpg" alt="Team product showcase">
            <form><label>Work Email <input type="email"></label><button type="submit">Get Started</button></form>
            <a href="/pricing">See Pricing</a><a href="/demo">Book Demo</a>
            </main><footer><p>Copyright</p></footer></body></html>""",
            {"checked_count": 1, "broken_internal_links": [], "missing_assets": [], "unverified_count": 0},
        ),
        (
            "2_js_heavy_csr",
            "https://bench-csr.example/",
            """<!doctype html><html lang="en"><head><title>JS SPA</title><meta name="viewport" content="width=device-width, initial-scale=1"></head>
            <body><div id="root"></div><noscript>Please enable JavaScript to continue.</noscript>
            <script src="/vendor.js"></script><script src="/app.js"></script></body></html>""",
            {"checked_count": 2, "broken_internal_links": [], "missing_assets": [], "unverified_count": 0},
        ),
        (
            "3_empty_html",
            "https://bench-empty.example/",
            "",
            {"checked_count": 0, "broken_internal_links": [], "missing_assets": [], "unverified_count": 0},
        ),
        (
            "4_missing_seo",
            "https://bench-noseo.example/",
            """<html lang="en"><head></head><body><header><nav><a href="/home">Home</a></nav></header>
            <main><h2>Subheading without H1</h2><p>""" + ("Useful copy here without title or meta description or canonical. " * 10) + """</p>
            <button>Get Started</button><button>Learn More</button></main></body></html>""",
            {"checked_count": 0, "broken_internal_links": [], "missing_assets": [], "unverified_count": 0},
        ),
        (
            "5_a11y_problems",
            "https://bench-bada11y.example/",
            """<html><head><title>Accessible Failure Benchmark Site Title Example Over 50Ch</title>
            <meta name="description" content="This page has strong SEO metadata length while failing key static accessibility checks.">
            <meta name="viewport" content="width=device-width, initial-scale=1"></head>
            <body><h1>Title</h1><h4>Skipped H4</h4><img src="/a.png"><img src="/b.png">
            <form><input type="text"><select><option>X</option></select><textarea></textarea><button></button></form></body></html>""",
            {"checked_count": 0, "broken_internal_links": [], "missing_assets": [], "unverified_count": 0},
        ),
        (
            "6_valid_a11y",
            "https://bench-gooda11y.example/",
            """<!doctype html><html lang="en"><head><title>Accessible Modern Patterns Benchmark Page With Good SEO</title>
            <meta name="description" content="Uses wrapped labels, aria-label, aria-labelledby, decorative empty alt images, and labeled SVG buttons cleanly.">
            <meta name="viewport" content="width=device-width, initial-scale=1">
            <link rel="canonical" href="https://bench-gooda11y.example/"><meta property="og:title" content="Good A11y">
            <meta property="og:image" content="https://bench-gooda11y.example/og.png"><script type="application/ld+json">{}</script>
            </head><body><header><a href="#m">Skip</a><nav><a href="/x">X</a></nav></header><main id="m">
            <h1>Modern A11y</h1><h2>Section</h2><img src="/d.png" alt=""><img src="/i.png" alt="Chart">
            <form><label>Name <input type="text"></label><input type="search" aria-label="Search">
            <button type="button" aria-label="Close"><svg></svg></button><button type="submit">Register</button></form>
            <p>""" + ("Clean prose. " * 40) + """</p></main><footer>Footer</footer></body></html>""",
            {"checked_count": 0, "broken_internal_links": [], "missing_assets": [], "unverified_count": 0},
        ),
        (
            "7_broken_resources",
            "https://bench-broken.example/",
            """<!doctype html><html lang="en"><head><title>Broken Resources Benchmark Page Title With Ideal Length</title>
            <meta name="description" content="Contains one broken CSS stylesheet, one missing image, and one broken internal link detected by bounded resource probes.">
            <meta name="viewport" content="width=device-width, initial-scale=1">
            <link rel="stylesheet" href="/broken.css"></head>
            <body><h1>Broken Assets Test</h1><img src="/missing.png" alt="Missing"><a href="/dead-route">Get Started</a>
            <p>""" + ("Paragraph copy. " * 25) + """</p></body></html>""",
            {
                "checked_count": 3,
                "broken_internal_links": [{"url": "https://bench-broken.example/dead-route", "kind": "internal_link", "status": 404}],
                "missing_assets": [
                    {"url": "https://bench-broken.example/broken.css", "kind": "stylesheet", "status": 404},
                    {"url": "https://bench-broken.example/missing.png", "kind": "image", "status": 404},
                ],
                "unverified_count": 0,
            },
        ),
        (
            "8_noindex",
            "https://bench-noindex.example/",
            """<!doctype html><html lang="en"><head><title>Noindex Benchmark Page With Full SEO Tags Otherwise Here</title>
            <meta name="description" content="A full page with clean SEO and accessibility markup except an explicit robots noindex directive blocking search indexing.">
            <meta name="robots" content="noindex, nofollow"><meta name="viewport" content="width=device-width, initial-scale=1">
            <link rel="canonical" href="https://bench-noindex.example/"><meta property="og:title" content="Noindex">
            <meta property="og:image" content="https://bench-noindex.example/og.png"><script type="application/ld+json">{}</script>
            </head><body><main><h1>Private Beta Page</h1><p>""" + ("Beta copy. " * 40) + """</p><a href="/join">Join</a></main></body></html>""",
            {"checked_count": 0, "broken_internal_links": [], "missing_assets": [], "unverified_count": 0},
        ),
    ]

    orig_anth = backend_main.ANTHROPIC_API_KEY
    backend_main.ANTHROPIC_API_KEY = ""
    psi_off = {"available": False, "core_web_vitals": {}}
    bench_results = {}

    try:
        for label, b_url, b_html, b_res in benchmark_cases:
            with patch.object(backend_main.socket, "getaddrinfo", return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.215.14", 443))]):
                with patch.object(backend_main, "_fetch_html_sync", return_value={"html": b_html, "status_code": 200, "response_time": 0.15}):
                    with patch.object(backend_main, "fetch_pagespeed", new=AsyncMock(return_value=psi_off)):
                        with patch.object(backend_main, "_probe_internal_resources_sync", return_value=b_res):
                            r = client.post("/analyze", headers=owner_hdr, json={"url": b_url})
            check(f"bench_api_{label}_200", r.status_code == 200, r.text)
            b = r.json()
            bench_results[label] = b
            print(
                f"BENCH [{label}] ux={b['ux_score']} a11y={b['accessibility']} perf={b['performance']} seo={b['seo']} "
                f"src={b['data_source']}/{b['suggestion_source']} top_sugs={[s['title'] for s in b['suggestions'][:3]]}"
            )
    finally:
        backend_main.ANTHROPIC_API_KEY = orig_anth

    # Assert expected directional / domain correctness across all 8 benchmarks
    check("bench_1_static_high_scores", bench_results["1_static_html"]["ux_score"] >= 85 and bench_results["1_static_html"]["seo"] >= 95 and bench_results["1_static_html"]["accessibility"] == 100)
    check("bench_2_csr_capped_and_flagged", bench_results["2_js_heavy_csr"]["diagnostics"]["is_likely_csr"] is True and bench_results["2_js_heavy_csr"]["accessibility"] <= 45 and bench_results["2_js_heavy_csr"]["performance"] <= 55)
    check("bench_3_empty_all_zero", bench_results["3_empty_html"]["ux_score"] == 0 and bench_results["3_empty_html"]["accessibility"] == 0 and bench_results["3_empty_html"]["performance"] == 0 and bench_results["3_empty_html"]["seo"] == 0)
    check("bench_4_missing_seo_low", bench_results["4_missing_seo"]["seo"] <= 25)
    check("bench_5_bad_a11y_penalized", bench_results["5_a11y_problems"]["accessibility"] <= 40 and bench_results["5_a11y_problems"]["diagnostics"]["buttons_missing_name"] == 1)
    check("bench_6_valid_a11y_100", bench_results["6_valid_a11y"]["accessibility"] == 100 and bench_results["6_valid_a11y"]["diagnostics"]["num_images_empty_alt"] == 1 and bench_results["6_valid_a11y"]["diagnostics"]["num_images_missing_alt"] == 0)
    check("bench_7_broken_resources_captured", len(bench_results["7_broken_resources"]["diagnostics"]["broken_internal_links"]) == 1 and len(bench_results["7_broken_resources"]["diagnostics"]["missing_assets"]) == 2 and any("broken internal links" in s["title"].lower() for s in bench_results["7_broken_resources"]["suggestions"]))
    check("bench_8_noindex_penalized", bench_results["8_noindex"]["diagnostics"]["is_noindex"] is True and bench_results["8_noindex"]["seo"] <= 65 and any("noindex" in s["title"].lower() for s in bench_results["8_noindex"]["suggestions"]))

    after_sha = hashlib.sha256(REAL_DB.read_bytes()).hexdigest() if REAL_DB.exists() else None
    check("real_db_untouched", BEFORE_SHA == after_sha, f"{BEFORE_SHA} != {after_sha}")

    shutil.rmtree(tmpdir, ignore_errors=True)
    print(f"\nPHASE 4 BENCHMARK & INTEGRATION SUMMARY: passed={passed}, failed={failed}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    run_phase4_suite()
