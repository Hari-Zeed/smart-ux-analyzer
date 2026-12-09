import asyncio
import hashlib
import json
import logging
import os
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
from fastapi.testclient import TestClient

sys.dont_write_bytecode = True

REPO_ROOT = Path(__file__).resolve().parent.parent
REAL_DB = REPO_ROOT / "backend" / "ux_analyzer.db"
BEFORE_SHA = hashlib.sha256(REAL_DB.read_bytes()).hexdigest() if REAL_DB.exists() else None

tmpdir = Path(tempfile.mkdtemp(prefix="ux_phase1_test_"))
tmp_db = tmpdir / "test_ux_analyzer.db"
if REAL_DB.exists():
    shutil.copy2(REAL_DB, tmp_db)

os.environ["SMART_UX_DB_PATH"] = str(tmp_db)
sys.path.insert(0, str(REPO_ROOT / "backend"))
import main as backend_main  # noqa: E402


class ListLogHandler(logging.Handler):
    def __init__(self):
        super().__init__()
        self.records = []

    def emit(self, record):
        self.records.append(self.format(record))


class FakeHttpResponse:
    def __init__(self, text="<html><title>Test</title></html>", status_code=200):
        self.text = text
        self.status_code = status_code


class FakeAsyncResp:
    def __init__(self, status_code: int, payload):
        self.status_code = status_code
        self._payload = payload
        self.is_error = status_code >= 400
        self.text = json.dumps(payload) if not isinstance(payload, str) else payload

    def json(self):
        if isinstance(self._payload, str):
            raise ValueError("not json")
        return self._payload


def run_all_tests():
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

    # 1. Legacy DB migration & PDF export on all existing copied reports (10 legacy ids <= 11 + any user runs)
    if REAL_DB.exists():
        with backend_main.get_db() as conn:
            rows = conn.execute("SELECT * FROM reports ORDER BY id").fetchall()
        legacy_rows = [r for r in rows if r["id"] <= 11]
        check("legacy_db_row_count", len(legacy_rows) == 10, f"got {len(legacy_rows)} legacy ({len(rows)} total)")
        for row in rows:
            rep = backend_main._row_to_report(row)
            pdf_bytes = backend_main.generate_pdf_report(rep)
            check(
                f"pdf_legacy_report_{rep['id']}",
                pdf_bytes.startswith(b"%PDF-") and len(pdf_bytes) > 1000,
                f"len={len(pdf_bytes)}",
            )
            if rep["id"] <= 11:
                if rep["id"] in (9, 10):
                    check(f"legacy_infer_pagespeed_{rep['id']}", rep["data_source"] == "pagespeed", rep["data_source"])
                else:
                    check(f"legacy_infer_html_{rep['id']}", rep["data_source"] == "html_only", rep["data_source"])
            else:
                check(f"saved_report_source_valid_{rep['id']}", rep["data_source"] in ("pagespeed", "html_only"), rep["data_source"])

    # 2. PDF XML escaping against nasty tags & ampersands
    tricky_report = {
        "id": 999,
        "url": "https://example.com/search?q=a&b=<script>alert(1)</script>",
        "ux_score": 80,
        "accessibility": 90,
        "performance": 85,
        "seo": 75,
        "data_source": "pagespeed",
        "suggestion_source": "claude_ai",
        "core_web_vitals": {"lcp": "1.2 s", "inp": "120 ms"},
        "suggestions": [
            {
                "priority": "High",
                "title": "Fix <title> & <meta> tags",
                "description": "Use <link rel='canonical' href='https://example.com/?x=1&y=2'> & <label for='email'>.",
            },
            {
                "priority": "UnexpectedPriority",
                "title": "Edge priority check",
                "description": "Tests non-standard priority color fallback & escaping <tag>.",
            },
        ],
        "created_at": "2026-12-02 00:00:00 UTC",
    }
    tricky_pdf = backend_main.generate_pdf_report(tricky_report)
    check("pdf_xml_escaping_adversarial", tricky_pdf.startswith(b"%PDF-") and len(tricky_pdf) > 1000)

    # 3. PSI zero-value, missing lighthouseResult, INP extraction & numeric 0.0 display
    psi_zero = backend_main._parse_psi_response(
        {
            "lighthouseResult": {
                "categories": {
                    "performance": {"score": 0},
                    "seo": {"score": 0.9},
                    "accessibility": {"score": 0.8},
                    "best-practices": {"score": 0.9},
                },
                "audits": {
                    "total-blocking-time": {"displayValue": "0 ms"},
                    "cumulative-layout-shift": {"numericValue": 0.0},
                    "interaction-to-next-paint": {"displayValue": "180 ms"},
                },
            }
        },
        {},
    )
    check("psi_zero_performance_preserved", psi_zero["available"] is True and psi_zero["performance"] == 0, psi_zero)
    check("psi_zero_cls_string", psi_zero["core_web_vitals"]["cls"] == "0", psi_zero["core_web_vitals"])
    check("psi_inp_from_audit", psi_zero["core_web_vitals"]["inp"] == "180 ms", psi_zero["core_web_vitals"])

    # CrUX field INP fallback
    psi_crux_inp = backend_main._parse_psi_response(
        {
            "lighthouseResult": {
                "categories": {"performance": {"score": 0.85}, "seo": {"score": 0.9}, "accessibility": {"score": 0.95}},
                "audits": {},
            },
            "loadingExperience": {"metrics": {"INTERACTION_TO_NEXT_PAINT": {"percentile": 245}}},
        },
        {},
    )
    check("psi_inp_from_crux", psi_crux_inp["core_web_vitals"]["inp"] == "245 ms", psi_crux_inp["core_web_vitals"])

    # Missing lighthouseResult / error JSON
    psi_err = backend_main._parse_psi_response({"error": {"code": 400, "message": "Invalid"}}, {})
    check("psi_missing_lighthouseResult_safe", psi_err["available"] is False, psi_err)

    # Partial PSI scores (seo missing in lighthouseResult) should not crash calculate_scores
    psi_partial = backend_main._parse_psi_response(
        {"lighthouseResult": {"categories": {"performance": {"score": 0.7}}, "audits": {}}},
        {},
    )
    pd_sample = backend_main.parse_html("<html><head><title>Hello</title></head><body><h1>Hi</h1></body></html>")
    pd_sample["response_time"] = 0.2
    sc_partial = backend_main.calculate_scores(pd_sample, psi_partial)
    check("calculate_scores_partial_psi_no_crash", sc_partial["performance"] == 70 and sc_partial["seo"] > 0, sc_partial)

    # 4. HTML-only performance scoring branch
    pd_fast = dict(pd_sample, response_time=0.2, html_size_bytes=1000)
    pd_slow = dict(pd_sample, response_time=2.5, html_size_bytes=1000)
    pd_vslow = dict(pd_sample, response_time=4.5, html_size_bytes=1000)
    pd_vslow_big = dict(pd_sample, response_time=4.5, html_size_bytes=600_000)
    psi_off = {"available": False, "core_web_vitals": {}}
    check("perf_branch_fast", backend_main.calculate_scores(pd_fast, psi_off)["performance"] == 100)
    check("perf_branch_slow", backend_main.calculate_scores(pd_slow, psi_off)["performance"] == 80)
    check("perf_branch_vslow", backend_main.calculate_scores(pd_vslow, psi_off)["performance"] == 60)
    check("perf_branch_vslow_big", backend_main.calculate_scores(pd_vslow_big, psi_off)["performance"] == 45)

    # 5. Rule-based TBT, CLS, missing LCP, INP checks
    psi_good_cwv = {
        "available": True,
        "core_web_vitals": {"lcp": None, "cls": "0.05", "tbt": "0 ms", "inp": "150 ms"},
    }
    sugs_good = backend_main._rule_based_suggestions(
        pd_sample, psi_good_cwv, {"performance": 40, "seo": 80, "accessibility": 90, "ux_score": 60}
    )
    titles_good = [s.title for s in sugs_good]
    descs_good = " ".join(s.description for s in sugs_good)
    check("tbt_zero_not_flagged", "Reduce Total Blocking Time" not in titles_good, titles_good)
    check("cls_005_not_flagged", "Fix layout shift (CLS)" not in titles_good, titles_good)
    check("inp_150_not_flagged", "Improve Interaction to Next Paint (INP)" not in titles_good, titles_good)
    check("lcp_none_not_printed", "LCP is None" not in descs_good and "LCP is unknown" not in descs_good, descs_good)

    psi_bad_cwv = {
        "available": True,
        "core_web_vitals": {"lcp": "4.2 s", "cls": "0.28", "tbt": "650 ms", "inp": "520 ms"},
    }
    sugs_bad = backend_main._rule_based_suggestions(
        pd_sample, psi_bad_cwv, {"performance": 40, "seo": 80, "accessibility": 90, "ux_score": 60}
    )
    by_title = {s.title: s for s in sugs_bad}
    check("tbt_650_flagged_high", "Reduce Total Blocking Time" in by_title and by_title["Reduce Total Blocking Time"].priority == "High", by_title)
    check("cls_028_flagged_high", "Fix layout shift (CLS)" in by_title and by_title["Fix layout shift (CLS)"].priority == "High", by_title)
    check("inp_520_flagged_high", "Improve Interaction to Next Paint (INP)" in by_title and by_title["Improve Interaction to Next Paint (INP)"].priority == "High", by_title)

    # HTML-only performance message wording
    sugs_html_only = backend_main._rule_based_suggestions(
        pd_sample, psi_off, {"performance": 45, "seo": 80, "accessibility": 90, "ux_score": 60}
    )
    check(
        "html_only_perf_message_accurate",
        any("Estimated HTML performance score" in s.description and "LCP is unknown" not in s.description for s in sugs_html_only),
        [s.description for s in sugs_html_only],
    )

    # 6. AI provenance + structured logging tests (unconfigured, 400 error, invalid JSON, success)
    log_handler = ListLogHandler()
    backend_main.logger.addHandler(log_handler)
    orig_key = backend_main.ANTHROPIC_API_KEY

    async def test_ai_modes():
        # A) Unconfigured / placeholder key
        backend_main.ANTHROPIC_API_KEY = "PASTE_YOUR_KEY_HERE"
        sugs_a, src_a = await backend_main.generate_ai_suggestions("https://example.com", pd_sample, psi_off, {"performance": 80, "seo": 60, "accessibility": 90, "ux_score": 75})
        check("ai_unconfigured_source", src_a == "rule_based_unconfigured" and len(sugs_a) > 0, src_a)

        # B) HTTP 400 provider error
        backend_main.ANTHROPIC_API_KEY = "sk-ant-test-secret-do-not-log"
        err_resp = FakeAsyncResp(400, {"type": "error", "error": {"type": "invalid_request_error", "message": "Your credit balance is too low"}, "request_id": "req_test"})
        with patch.object(backend_main.httpx.AsyncClient, "post", new=AsyncMock(return_value=err_resp)):
            sugs_b, src_b = await backend_main.generate_ai_suggestions("https://example.com", pd_sample, psi_off, {"performance": 80, "seo": 60, "accessibility": 90, "ux_score": 75})
        check("ai_http400_fallback_source", src_b == "rule_based_fallback" and len(sugs_b) > 0, src_b)

        # C) Invalid JSON response
        bad_json_resp = FakeAsyncResp(200, {"content": [{"type": "text", "text": "Sorry, I cannot comply."}]})
        with patch.object(backend_main.httpx.AsyncClient, "post", new=AsyncMock(return_value=bad_json_resp)):
            sugs_c, src_c = await backend_main.generate_ai_suggestions("https://example.com", pd_sample, psi_off, {"performance": 80, "seo": 60, "accessibility": 90, "ux_score": 75})
        check("ai_invalid_json_fallback_source", src_c == "rule_based_fallback" and len(sugs_c) > 0, src_c)

        # D) Valid Claude AI response
        ok_resp = FakeAsyncResp(200, {
            "model": "claude-3-haiku-20240307",
            "usage": {"input_tokens": 120, "output_tokens": 80},
            "content": [{"type": "text", "text": json.dumps([{"title": "Add clear CTA", "description": "No CTA found.", "priority": "High"}])}],
        })
        with patch.object(backend_main.httpx.AsyncClient, "post", new=AsyncMock(return_value=ok_resp)):
            sugs_d, src_d = await backend_main.generate_ai_suggestions("https://example.com", pd_sample, psi_off, {"performance": 80, "seo": 60, "accessibility": 90, "ux_score": 75})
        check("ai_success_source", src_d == "claude_ai" and len(sugs_d) == 1 and sugs_d[0].title == "Add clear CTA", src_d)

    try:
        asyncio.run(test_ai_modes())
    finally:
        backend_main.ANTHROPIC_API_KEY = orig_key
        backend_main.logger.removeHandler(log_handler)

    joined_logs = "\n".join(log_handler.records)
    check("log_has_unconfigured_event", "ai.suggestions.fallback_unconfigured" in joined_logs)
    check("log_has_provider_error_event", "ai.suggestions.provider_error" in joined_logs and '"http_status": 400' in joined_logs)
    check("log_has_invalid_response_event", "ai.suggestions.invalid_response" in joined_logs)
    check("log_has_success_event", "ai.suggestions.success" in joined_logs)
    check("log_never_leaks_api_key", "sk-ant-test-secret-do-not-log" not in joined_logs)

    # 7. Full FastAPI TestClient authenticated POST /analyze -> GET /reports/{id} -> GET /reports/{id}/pdf
    client = TestClient(backend_main.app)
    backend_main._rate_limiter.reset()
    reg_r = client.post("/auth/register", json={"name": "Phase1 Tester", "email": "p1.tester@local.test", "password": "Password123!"})
    auth_hdr = {"Authorization": f"Bearer {reg_r.json()['access_token']}"}
    fake_psi_full = {
        "available": True,
        "performance": 88,
        "seo": 90,
        "accessibility": 92,
        "best_practices": 95,
        "core_web_vitals": {"lcp": "1.9 s", "fcp": "1.1 s", "cls": "0.02", "tbt": "0 ms", "inp": "140 ms", "ttfb": "120 ms", "speed_index": "1.8 s"},
    }
    orig_key2 = backend_main.ANTHROPIC_API_KEY
    backend_main.ANTHROPIC_API_KEY = ""
    try:
        with patch.object(backend_main, "_validate_and_resolve_url", return_value=("https", "example.org", 443, "93.184.215.14", "/demo")):
            with patch.object(backend_main, "_fetch_html_sync", return_value={"html": "<html><head><title>Demo</title></head><body><h1>Demo</h1></body></html>", "status_code": 200, "response_time": 0.1}):
                with patch.object(backend_main, "fetch_pagespeed", new=AsyncMock(return_value=fake_psi_full)):
                    r_post = client.post("/analyze", headers=auth_hdr, json={"url": "https://example.org/demo"})
    finally:
        backend_main.ANTHROPIC_API_KEY = orig_key2

    check("api_analyze_200", r_post.status_code == 200, r_post.text)
    body = r_post.json()
    check("api_analyze_provenance", body["data_source"] == "pagespeed" and body["suggestion_source"] == "rule_based_unconfigured", body)
    check("api_analyze_inp", body["core_web_vitals"]["inp"] == "140 ms", body["core_web_vitals"])

    rep_id = body["id"]
    r_get = client.get(f"/reports/{rep_id}", headers=auth_hdr)
    check("api_get_report_persisted_sources", r_get.status_code == 200 and r_get.json()["data_source"] == "pagespeed" and r_get.json()["suggestion_source"] == "rule_based_unconfigured", r_get.json())

    r_pdf = client.get(f"/reports/{rep_id}/pdf", headers=auth_hdr)
    check("api_get_pdf_ok", r_pdf.status_code == 200 and r_pdf.content.startswith(b"%PDF-"), r_pdf.status_code)

    # 8. Upgraded PDF layout, contrast, methodology, WAF/empty/multi-page/escaping checks
    import base64 as _base64
    import re as _re
    import zlib as _zlib

    def _pdf_text(pdf_bytes: bytes) -> str:
        chunks = []
        for m in _re.finditer(rb"stream\r?\n(.*?)endstream", pdf_bytes, _re.DOTALL):
            raw_stream = m.group(1).strip()
            for decoder in (
                lambda d: _zlib.decompress(_base64.a85decode(d.rstrip(b"\r\n"), adobe=False) if d.endswith(b"~>") else d),
                lambda d: _zlib.decompress(_base64.a85decode(d[:-2] if d.endswith(b"~>") else d)),
                lambda d: _zlib.decompress(d),
                lambda d: d,
            ):
                try:
                    chunks.append(decoder(raw_stream).decode("latin1", errors="ignore"))
                    break
                except Exception:
                    continue
        joined = "\n".join(chunks)
        parts = _re.findall(r"\(([^()\\]*(?:\\.[^()\\]*)*)\)", joined)
        raw_txt = " ".join(parts).replace("\\(", "(").replace("\\)", ")").replace("\\\\", "\\")
        return " ".join(raw_txt.split())

    def _pdf_page_count(pdf_bytes: bytes) -> int:
        return len(_re.findall(rb"/Type\s*/Page\b", pdf_bytes))

    # 8a. Normal PSI + HTML report exposes ux_heuristics component & high-contrast colors (no dark #0f0a1a/#1a1030)
    normal_pdf = backend_main.generate_pdf_report({
        "id": 201,
        "url": "https://example.com/",
        "ux_score": 78, "accessibility": 89, "performance": 48, "seo": 92,
        "data_source": "pagespeed",
        "suggestion_source": "rule_based_fallback",
        "core_web_vitals": {"lcp": "7.9 s", "cls": "0", "inp": "218 ms"},
        "score_breakdown": {
            "ux_score": {
                "score": 78, "available": True, "basis": "measured_plus_html_heuristics",
                "formula": "0.45*ux_heuristics + 0.25*accessibility + 0.20*performance + 0.10*seo",
                "ux_heuristics": 81,
                "subscores": {"total": 81, "cta": 25, "navigation": 8, "headings": 17, "content": 20, "readability": 11},
            },
            "seo": {"score": 92, "available": True, "basis": "blended_lighthouse_and_html", "html_seo_score": 83, "psi_seo_score": 100},
        },
        "diagnostics": {"html_available": True, "html_inspection_status": "ok", "http_status": 200, "byte_size": 12450, "h1_count": 1, "has_lang_attr": True},
        "suggestions": [{"priority": "High", "title": "Critical: Fix poor page performance", "description": "Performance score is 48/100. Optimize images."}],
        "created_at": "2026-12-09 12:00:00 UTC",
    })
    normal_txt = _pdf_text(normal_pdf)
    check(
        "pdf_methodology_shows_ux_heuristics_and_seo_split",
        "UX Heuristics Component: 81/100" in normal_txt and "Lighthouse SEO 100/100" in normal_txt and "Static HTML SEO 83/100" in normal_txt,
        normal_txt[:400],
    )
    check(
        "pdf_high_priority_title_no_critical_mismatch",
        "Fix poor page performance" in normal_txt and "Critical:" not in normal_txt,
    )
    check(
        "pdf_missing_cwv_reported_as_not_measured",
        "Not measured" in normal_txt and "Page 1 of" in normal_txt,
    )

    # 8b. Many recommendations span multiple pages & repeat headers cleanly
    many_pdf = backend_main.generate_pdf_report({
        "id": 202,
        "url": "https://portal.example.org/app",
        "ux_score": 70, "accessibility": 75, "performance": 60, "seo": 80,
        "data_source": "pagespeed",
        "suggestion_source": "claude_ai",
        "core_web_vitals": {"lcp": "3.1 s"},
        "suggestions": [
            {"priority": "Medium", "title": f"Rec #{i}", "description": "Audit evidence sentence. Improve layout and ARIA attributes cleanly."}
            for i in range(14)
        ],
        "created_at": "2026-12-09 12:00:00 UTC",
    })
    check("pdf_multipage_recommendations_pagination", _pdf_page_count(many_pdf) >= 3 and "Page 3 of" in _pdf_text(many_pdf))

    # 8c. Zero recommendations renders explicit informative state
    empty_pdf = backend_main.generate_pdf_report({
        "id": 203,
        "url": "https://clean.example.com/",
        "ux_score": 96, "accessibility": 98, "performance": 97, "seo": 99,
        "data_source": "pagespeed",
        "suggestion_source": "rule_based_unconfigured",
        "core_web_vitals": {"lcp": "1.1 s", "cls": "0"},
        "suggestions": [],
        "created_at": "2026-12-09 12:00:00 UTC",
    })
    check("pdf_empty_recommendations_clear_message", "No actionable issues were identified in this category" in _pdf_text(empty_pdf))

    # 8d. WAF bot challenge / unavailable HTML with PSI & both-unavailable scenarios
    waf_pdf = backend_main.generate_pdf_report({
        "id": 204,
        "url": "https://www.amazon.in/",
        "ux_score": 81, "accessibility": 92, "performance": 61, "seo": 92,
        "data_source": "pagespeed",
        "suggestion_source": "rule_based_fallback",
        "core_web_vitals": {"lcp": "6.5 s"},
        "score_breakdown": {
            "ux_score": {"score": 81, "available": True, "basis": "measured_only_html_unavailable", "formula": "(0.25*accessibility + 0.20*performance + 0.10*seo) / 0.55", "ux_heuristics": None},
        },
        "diagnostics": {"html_available": False, "html_inspection_status": "bot_challenge", "html_inspection_reason": "AWS WAF HTTP 202 challenge", "http_status": 202, "byte_size": 0},
        "suggestions": [{"priority": "High", "title": "HTML inspection blocked by bot protection", "description": "AWS WAF challenge prevented static HTML audit."}],
        "created_at": "2026-12-09 12:00:00 UTC",
    })
    waf_txt = _pdf_text(waf_pdf)
    check(
        "pdf_waf_ux_heuristics_unavailable_honest",
        "UX Heuristics Component: Unavailable" in waf_txt and "Missing-HTML element claims were suppressed" in waf_txt,
    )

    both_unavail_pdf = backend_main.generate_pdf_report({
        "id": 205,
        "url": "https://down.example.invalid/",
        "ux_score": 0, "accessibility": 0, "performance": 0, "seo": 0,
        "data_source": "html_only",
        "suggestion_source": "rule_based_fallback",
        "core_web_vitals": {},
        "score_breakdown": {
            "ux_score": {"score": 0, "available": False, "basis": "html_unavailable", "ux_heuristics": None},
            "accessibility": {"score": 0, "available": False, "basis": "html_unavailable"},
            "performance": {"score": 0, "available": False, "basis": "empty_document"},
            "seo": {"score": 0, "available": False, "basis": "html_unavailable"},
        },
        "diagnostics": {"html_available": False, "html_inspection_status": "fetch_error", "http_status": None, "byte_size": 0},
        "suggestions": [],
        "created_at": "2026-12-09 12:00:00 UTC",
    })
    both_txt = _pdf_text(both_unavail_pdf)
    check("pdf_both_unavailable_shows_na_not_zero", "N/A" in both_txt and "No HTML or PSI data" in both_txt)

    # 8e. Long URL + non-WinAnsi Unicode symbols normalized cleanly
    unicode_pdf = backend_main.generate_pdf_report({
        "id": 206,
        "url": "https://shop.example.com/" + ("a/" * 70) + "?q=1&tag=<promo>",
        "ux_score": 75, "accessibility": 80, "performance": 70, "seo": 80,
        "data_source": "html_only",
        "suggestion_source": "rule_based_fallback",
        "core_web_vitals": {},
        "suggestions": [{"priority": "Medium", "title": "Fix h1 → h4 ≤ 60 ✓ 🚀", "description": "Check <title> & quotes 'here'."}],
        "created_at": "2026-12-09 12:00:00 UTC",
    })
    unicode_txt = _pdf_text(unicode_pdf)
    check("pdf_long_url_and_unicode_sanitized", unicode_pdf.startswith(b"%PDF-") and "h1 -> h4 <= 60 [OK]" in unicode_txt)

    # Confirm production DB was NEVER touched
    after_sha = hashlib.sha256(REAL_DB.read_bytes()).hexdigest() if REAL_DB.exists() else None
    check("real_db_untouched", BEFORE_SHA == after_sha, f"{BEFORE_SHA} != {after_sha}")

    shutil.rmtree(tmpdir, ignore_errors=True)
    print(f"\nSUMMARY: passed={passed}, failed={failed}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    run_all_tests()
