import hashlib
import os
import shutil
import socket
import sys
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parent.parent
REAL_DB = REPO_ROOT / "backend" / "ux_analyzer.db"
BEFORE_SHA = hashlib.sha256(REAL_DB.read_bytes()).hexdigest() if REAL_DB.exists() else None

tmpdir = Path(tempfile.mkdtemp(prefix="ux_html_rel_"))
test_db = tmpdir / "html_rel_test.db"
if REAL_DB.exists():
    shutil.copy2(REAL_DB, test_db)

os.environ["SMART_UX_DISABLE_DOTENV"] = "1"
os.environ["SMART_UX_DB_PATH"] = str(test_db)
os.environ["SECRET_KEY"] = "H" * 48
os.environ["ALLOWED_ORIGINS"] = "http://localhost:3000"
os.environ.pop("ANTHROPIC_API_KEY", None)
os.environ.pop("PAGESPEED_API_KEY", None)

sys.path.insert(0, str(REPO_ROOT / "backend"))
import main as backend_main  # noqa: E402

passed = 0
failed = 0

FALSE_ELEMENT_TITLES = {
    "add a page title",
    "add a meta description",
    "add a single h1 heading",
    "add canonical url tag",
    "add clear call-to-action buttons",
    "add alt text to images",
    "complete open graph meta tags",
    "add structured data (schema.org)",
    "label all form inputs",
    "add accessible names to buttons",
    "declare document language",
}


def check(name: str, cond: bool, detail: object = ""):
    global passed, failed
    if cond:
        passed += 1
        print(f"PASS: {name}")
    else:
        failed += 1
        print(f"FAIL: {name} -> {detail}")


def has_no_false_missing_element_suggestions(sugs) -> bool:
    titles = {str((s.get("title") if isinstance(s, dict) else s.title) or "").strip().lower() for s in sugs}
    return len(titles & FALSE_ELEMENT_TITLES) == 0


def run_tests():
    client = TestClient(backend_main.app)
    backend_main._rate_limiter.reset()

    reg = client.post(
        "/auth/register",
        json={"name": "Reliability Tester", "email": "rel.tester@example.com", "password": "Password123!"},
    )
    check("register_200", reg.status_code == 200, reg.text)
    hdr = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    psi_amazon_like = {
        "available": True,
        "performance": 61,
        "accessibility": 92,
        "seo": 92,
        "core_web_vitals": {
            "lcp": "6.5 s",
            "fcp": "4.5 s",
            "cls": "0",
            "tbt": "0 ms",
            "inp": "243 ms",
            "ttfb": "Root document took 1,180 ms",
            "speed_index": "7.6 s",
        },
    }
    psi_off = {"available": False, "core_web_vitals": {}}
    dns_patch = patch.object(
        backend_main.socket,
        "getaddrinfo",
        return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.215.14", 443))],
    )

    # 1. Normal HTML response
    normal_html = """<!doctype html><html lang="en"><head>
    <title>Normal Site Reliability Check With Ideal Title Length Here</title>
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta name="description" content="Complete semantic HTML document used to verify standard scoring and HTML inspection status remain unchanged.">
    <link rel="canonical" href="https://normal.example.com/">
    <meta property="og:title" content="Normal"><meta property="og:image" content="https://normal.example.com/og.png">
    <script type="application/ld+json">{"@type":"WebSite"}</script>
    </head><body><header><nav><a href="/about">About</a></nav></header><main><h1>Normal Page</h1>
    <p>Paragraph with plenty of genuine copy content across sections.</p><a href="/start">Get Started</a>
    </main><footer><a href="/privacy">Privacy</a></footer></body></html>"""
    with dns_patch, patch.object(
        backend_main,
        "_perform_pinned_get",
        return_value=(200, {"content-type": "text/html; charset=utf-8"}, normal_html.encode("utf-8")),
    ), patch.object(backend_main, "fetch_pagespeed", new=AsyncMock(return_value=psi_off)), patch.object(
        backend_main, "_probe_internal_resources_sync", return_value={"checked_count": 0, "broken_internal_links": [], "missing_assets": [], "unverified_count": 0}
    ):
        r1 = client.post("/analyze", headers=hdr, json={"url": "https://normal.example.com/"})
    check(
        "tc1_normal_html_ok",
        r1.status_code == 200
        and r1.json()["diagnostics"]["html_available"] is True
        and r1.json()["diagnostics"]["html_inspection_status"] == "ok"
        and r1.json()["ux_score"] >= 70,
        r1.text,
    )

    # 2. HTTP 403 response (with PSI failing vs PSI succeeding)
    with dns_patch, patch.object(
        backend_main, "_perform_pinned_get", return_value=(403, {"content-type": "text/html"}, b"Access Denied")
    ), patch.object(backend_main, "fetch_pagespeed", new=AsyncMock(return_value=psi_off)):
        r2_fail = client.post("/analyze", headers=hdr, json={"url": "https://blocked403.example.com/"})
    check("tc2_http_403_no_psi_returns_403", r2_fail.status_code == 403, r2_fail.text)

    with dns_patch, patch.object(
        backend_main, "_perform_pinned_get", return_value=(403, {"content-type": "text/html"}, b"Access Denied")
    ), patch.object(backend_main, "fetch_pagespeed", new=AsyncMock(return_value=psi_amazon_like)):
        r2_psi = client.post("/analyze", headers=hdr, json={"url": "https://blocked403.example.com/"})
    b2 = r2_psi.json()
    check(
        "tc2_http_403_with_psi_preserves_psi_and_suppresses_false_suggestions",
        r2_psi.status_code == 200
        and b2["performance"] == 61
        and b2["accessibility"] == 92
        and b2["seo"] == 92
        and b2["diagnostics"]["html_available"] is False
        and b2["score_breakdown"]["ux_score"]["ux_heuristics"] is None
        and b2["score_breakdown"]["seo"]["html_seo_score"] is None
        and has_no_false_missing_element_suggestions(b2["suggestions"]),
        b2,
    )

    # 3. HTTP 503 response
    with dns_patch, patch.object(
        backend_main, "_perform_pinned_get", return_value=(503, {"content-type": "text/html"}, b"Service Unavailable")
    ), patch.object(backend_main, "fetch_pagespeed", new=AsyncMock(return_value=psi_off)):
        r3_fail = client.post("/analyze", headers=hdr, json={"url": "https://err503.example.com/"})
    check("tc3_http_503_no_psi_returns_503", r3_fail.status_code == 503, r3_fail.text)

    with dns_patch, patch.object(
        backend_main, "_perform_pinned_get", return_value=(503, {"content-type": "text/html"}, b"Service Unavailable")
    ), patch.object(backend_main, "fetch_pagespeed", new=AsyncMock(return_value=psi_amazon_like)):
        r3_psi = client.post("/analyze", headers=hdr, json={"url": "https://err503.example.com/"})
    b3 = r3_psi.json()
    check(
        "tc3_http_503_with_psi_preserves_psi_and_no_false_missing_elements",
        r3_psi.status_code == 200
        and b3["diagnostics"]["html_inspection_status"] == "http_error"
        and b3["diagnostics"]["http_status"] == 503
        and b3["seo"] == 92
        and has_no_false_missing_element_suggestions(b3["suggestions"]),
        b3,
    )

    # 4. Successful HTTP 200 response with empty body
    with dns_patch, patch.object(
        backend_main, "_perform_pinned_get", return_value=(200, {"content-type": "text/html"}, b"")
    ), patch.object(backend_main, "fetch_pagespeed", new=AsyncMock(return_value=psi_off)):
        r4_empty = client.post("/analyze", headers=hdr, json={"url": "https://empty200.example.com/"})
    b4 = r4_empty.json()
    check(
        "tc4_200_empty_body_zero_scores_and_no_false_missing_elements",
        r4_empty.status_code == 200
        and b4["ux_score"] == 0
        and b4["diagnostics"]["html_inspection_status"] == "empty_body"
        and any("empty" in s["title"].lower() for s in b4["suggestions"])
        and has_no_false_missing_element_suggestions(b4["suggestions"]),
        b4,
    )

    # 5. JavaScript challenge / bot-protection response (Amazon.in 202 WAF + Cloudflare 200 challenge)
    with dns_patch, patch.object(
        backend_main,
        "_perform_pinned_get",
        return_value=(202, {"content-type": "text/html; charset=UTF-8", "x-amzn-waf-action": "challenge", "server": "CloudFront"}, b""),
    ), patch.object(backend_main, "fetch_pagespeed", new=AsyncMock(return_value=psi_amazon_like)):
        r5_waf = client.post("/analyze", headers=hdr, json={"url": "https://www.amazon.in/"})
    b5 = r5_waf.json()
    check(
        "tc5_amazon_202_waf_challenge_handled_truthfully",
        r5_waf.status_code == 200
        and b5["diagnostics"]["html_inspection_status"] == "bot_challenge"
        and b5["diagnostics"]["html_available"] is False
        and b5["diagnostics"]["http_status"] == 202
        and b5["performance"] == 61
        and b5["accessibility"] == 92
        and b5["seo"] == 92
        and b5["score_breakdown"]["ux_score"]["basis"] == "measured_only_html_unavailable"
        and b5["score_breakdown"]["ux_score"]["ux_heuristics"] is None
        and any("bot protection" in s["title"].lower() for s in b5["suggestions"])
        and has_no_false_missing_element_suggestions(b5["suggestions"]),
        b5,
    )

    cf_challenge_html = "<!doctype html><html><head><title>Just a moment...</title></head><body><div id='cf-browser-verification'>Checking your browser before accessing example.</div></body></html>"
    with dns_patch, patch.object(
        backend_main,
        "_perform_pinned_get",
        return_value=(200, {"content-type": "text/html"}, cf_challenge_html.encode("utf-8")),
    ), patch.object(backend_main, "fetch_pagespeed", new=AsyncMock(return_value=psi_amazon_like)):
        r5_cf = client.post("/analyze", headers=hdr, json={"url": "https://cf.example.com/"})
    b5_cf = r5_cf.json()
    check(
        "tc5_js_challenge_body_detected_as_bot_challenge",
        r5_cf.status_code == 200
        and b5_cf["diagnostics"]["html_inspection_status"] == "bot_challenge"
        and b5_cf["diagnostics"]["html_available"] is False
        and has_no_false_missing_element_suggestions(b5_cf["suggestions"]),
        b5_cf,
    )

    inline_waf_stub_html = (
        "<!doctype html><html><head><meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<script>window.gokuProps={};/* challenge stub */</script></head><body></body></html>"
    )
    with dns_patch, patch.object(
        backend_main,
        "_perform_pinned_get",
        return_value=(200, {"content-type": "text/html"}, inline_waf_stub_html.encode("utf-8")),
    ), patch.object(backend_main, "fetch_pagespeed", new=AsyncMock(return_value=psi_amazon_like)):
        r5_stub = client.post("/analyze", headers=hdr, json={"url": "https://waf-stub.example.com/"})
    b5_stub = r5_stub.json()
    check(
        "tc5_200_inline_script_waf_stub_never_treated_as_missing_elements",
        r5_stub.status_code == 200
        and b5_stub["diagnostics"]["html_available"] is False
        and b5_stub["diagnostics"]["html_inspection_status"] in ("bot_challenge", "empty_body")
        and b5_stub["seo"] == 92
        and b5_stub["score_breakdown"]["ux_score"]["ux_heuristics"] is None
        and has_no_false_missing_element_suggestions(b5_stub["suggestions"]),
        b5_stub,
    )

    # 6. HTML parsing failure (with PSI succeeding vs failing)
    backend_main._rate_limiter.reset()
    with dns_patch, patch.object(
        backend_main, "_perform_pinned_get", return_value=(200, {"content-type": "text/html"}, b"<html>bad</html>")
    ), patch.object(backend_main, "BeautifulSoup", side_effect=RuntimeError("Parser crashed")), patch.object(
        backend_main, "fetch_pagespeed", new=AsyncMock(return_value=psi_amazon_like)
    ):
        r6_psi = client.post("/analyze", headers=hdr, json={"url": "https://parse-err.example.com/"})
    b6 = r6_psi.json()
    check(
        "tc6_parse_failure_with_psi_preserves_psi_and_no_false_elements",
        r6_psi.status_code == 200
        and b6["diagnostics"]["html_inspection_status"] == "parse_error"
        and b6["diagnostics"]["html_available"] is False
        and b6["seo"] == 92
        and any("could not be parsed" in s["title"].lower() for s in b6["suggestions"])
        and has_no_false_missing_element_suggestions(b6["suggestions"]),
        b6,
    )

    with dns_patch, patch.object(
        backend_main, "_perform_pinned_get", return_value=(200, {"content-type": "text/html"}, b"<html>bad</html>")
    ), patch.object(backend_main, "BeautifulSoup", side_effect=RuntimeError("Parser crashed")), patch.object(
        backend_main, "fetch_pagespeed", new=AsyncMock(return_value=psi_off)
    ):
        r6_fail = client.post("/analyze", headers=hdr, json={"url": "https://parse-err-no-psi.example.com/"})
    check("tc6_parse_failure_without_psi_returns_502", r6_fail.status_code == 502, r6_fail.text)

    # 7. HTML fetch timeout/failure while PageSpeed succeeds
    backend_main._rate_limiter.reset()
    with dns_patch, patch.object(
        backend_main, "_perform_pinned_get", side_effect=TimeoutError("Read timed out")
    ), patch.object(backend_main, "fetch_pagespeed", new=AsyncMock(return_value=psi_amazon_like)):
        r7 = client.post("/analyze", headers=hdr, json={"url": "https://timeout-psi.example.com/"})
    b7 = r7.json()
    check(
        "tc7_fetch_failure_with_psi_succeeds_honestly",
        r7.status_code == 200
        and b7["diagnostics"]["html_inspection_status"] == "http_error"
        and b7["performance"] == 61
        and b7["accessibility"] == 92
        and b7["seo"] == 92
        and has_no_false_missing_element_suggestions(b7["suggestions"]),
        b7,
    )

    # 8. HTML and PageSpeed both failing -> fail cleanly without creating report
    before_cnt = len(client.get("/reports", headers=hdr).json())
    with dns_patch, patch.object(
        backend_main, "_perform_pinned_get", side_effect=TimeoutError("Read timed out")
    ), patch.object(backend_main, "fetch_pagespeed", new=AsyncMock(return_value=psi_off)):
        r8 = client.post("/analyze", headers=hdr, json={"url": "https://both-fail.example.com/"})
    after_cnt = len(client.get("/reports", headers=hdr).json())
    check("tc8_both_fail_returns_504_and_no_report_saved", r8.status_code == 504 and after_cnt == before_cnt, (r8.status_code, r8.text))

    # 9. Verify frontend UI guards against unavailable HTML metrics & hotspots
    trans_src = (REPO_ROOT / "components/analysis-transparency.tsx").read_text()
    heat_src = (REPO_ROOT / "components/heatmap-visualization.tsx").read_text()
    check(
        "ui_html_unavailable_guards_present",
        "HTML Inspection Blocked by Bot Protection" in trans_src
        and "Unavailable (HTML failed)" in trans_src
        and "0 structural hotspots" in heat_src
        and "htmlUnavailable" in heat_src,
    )

    # 10. Expired user JWT rejected (401) and cross-user report access denied (403)
    import time as _time
    from jose import jwt as _jose_jwt

    expired_user_jwt = _jose_jwt.encode(
        {"sub": str(reg.json()["user"]["id"]), "email": "rel.tester@example.com", "tv": 0, "exp": int(_time.time()) - 120},
        backend_main.SECRET_KEY,
        algorithm=backend_main.ALGORITHM,
    )
    check(
        "expired_user_jwt_rejected_401",
        client.get("/auth/me", headers={"Authorization": f"Bearer {expired_user_jwt}"}).status_code == 401
        and client.get("/reports", headers={"Authorization": f"Bearer {expired_user_jwt}"}).status_code == 401,
    )

    reg_other = client.post(
        "/auth/register",
        json={"name": "Other User", "email": "rel.other@example.com", "password": "Password123!"},
    )
    other_hdr = {"Authorization": f"Bearer {reg_other.json()['access_token']}"}
    saved_id = r1.json()["id"]
    check(
        "cross_user_report_isolation_403",
        client.get(f"/reports/{saved_id}", headers=other_hdr).status_code == 403
        and client.get(f"/reports/{saved_id}/pdf", headers=other_hdr).status_code == 403
        and len(client.get("/reports", headers=other_hdr).json()) == 0,
    )

    after_sha = hashlib.sha256(REAL_DB.read_bytes()).hexdigest() if REAL_DB.exists() else None
    check("real_db_untouched", BEFORE_SHA == after_sha, f"{BEFORE_SHA} != {after_sha}")

    shutil.rmtree(tmpdir, ignore_errors=True)
    print(f"\nHTML INSPECTION RELIABILITY SUMMARY: passed={passed}, failed={failed}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    run_tests()
