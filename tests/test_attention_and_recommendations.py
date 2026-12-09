import hashlib
import json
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

tmpdir = Path(tempfile.mkdtemp(prefix="ux_att_rec_"))
test_db = tmpdir / "att_rec_test.db"
if REAL_DB.exists():
    shutil.copy2(REAL_DB, test_db)

os.environ["SMART_UX_DISABLE_DOTENV"] = "1"
os.environ["SMART_UX_DB_PATH"] = str(test_db)
os.environ["SECRET_KEY"] = "R" * 48
os.environ["ALLOWED_ORIGINS"] = "http://localhost:3000"
os.environ.pop("ANTHROPIC_API_KEY", None)
os.environ.pop("PAGESPEED_API_KEY", None)

sys.path.insert(0, str(REPO_ROOT / "backend"))
import main as backend_main  # noqa: E402

passed = 0
failed = 0


def check(name: str, cond: bool, detail: object = ""):
    global passed, failed
    if cond:
        passed += 1
        print(f"PASS: {name}")
    else:
        failed += 1
        print(f"FAIL: {name} -> {detail}")


# ── Isolated Realistic Fixtures (not claiming live public website verification) ─
PASSING_HTML_FIXTURE = """<!doctype html><html lang="en"><head>
<title>Isolated Accessible SaaS Analytics Reference Fixture Page</title>
<meta name="description" content="Complete semantic reference fixture with canonical URL, Open Graph tags, JSON-LD schema, single H1, labeled controls, and primary CTAs.">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="canonical" href="https://fixture-passing.local.test/">
<meta property="og:title" content="Passing Reference Fixture">
<meta property="og:image" content="https://fixture-passing.local.test/og.png">
<script type="application/ld+json">{"@context":"https://schema.org","@type":"WebPage"}</script>
</head><body>
<header><a href="#main">Skip to content</a><nav><a href="/docs">Docs</a></nav></header>
<main id="main">
  <h1>Diagnostic Analytics Workspace Reference</h1>
  <p>""" + ("Clear structured content verifying static HTML inspection checks pass cleanly. " * 25) + """</p>
  <p>Secondary section paragraph reinforcing semantic markup and reading flow.</p>
  <h2>Core Diagnostics</h2><p>Accessible form controls and clear action labels.</p>
  <img src="/diagram.png" alt="Diagnostic chart overview">
  <form><label for="work-email">Work email</label><input id="work-email" type="email"><button type="submit">Get Started</button></form>
  <a href="/pricing">See Pricing</a><a href="/demo">Book Demo</a>
</main><footer><p>Reference Fixture</p></footer></body></html>"""

MULTI_ISSUE_HTML_FIXTURE = """<html><head>
<title>Short</title>
</head><body>
<main>
  <h2>Section without primary H1</h2>
  <h4>Skipped heading hierarchy</h4>
  <img src="/banner.jpg">
  <form><input type="text"><button></button></form>
  <a href="/missing-page">Learn More</a>
</main></body></html>"""


def run_tests():
    client = TestClient(backend_main.app)
    reg = client.post(
        "/auth/register",
        json={"name": "Task3 Tester", "email": "task3.tester@local.test", "password": "Password123!"},
    )
    check("t3_register_200", reg.status_code == 200, reg.text)
    hdr = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    dns_patch = patch.object(
        backend_main.socket,
        "getaddrinfo",
        return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.215.14", 443))],
    )
    psi_off = {"available": False, "core_web_vitals": {}}

    # 1. Fixture returning full prioritized recommendations
    with dns_patch:
        with patch.object(
            backend_main,
            "_fetch_html_sync",
            return_value={"html": MULTI_ISSUE_HTML_FIXTURE, "status_code": 200, "response_time": 0.14},
        ):
            with patch.object(backend_main, "fetch_pagespeed", new=AsyncMock(return_value=psi_off)):
                with patch.object(
                    backend_main,
                    "_probe_internal_resources_sync",
                    return_value={
                        "checked_count": 1,
                        "broken_internal_links": [{"url": "https://fixture-issues.local.test/missing-page", "kind": "internal_link", "status": 404}],
                        "missing_assets": [],
                        "unverified_count": 0,
                    },
                ):
                    r_issues = client.post("/analyze", headers=hdr, json={"url": "https://fixture-issues.local.test/"})

    check("t3_issues_report_200", r_issues.status_code == 200, r_issues.text)
    j_issues = r_issues.json()
    check(
        "t3_issues_has_prioritized_recommendations",
        len(j_issues["suggestions"]) >= 4
        and any(s["priority"] == "High" for s in j_issues["suggestions"])
        and any(s["priority"] == "Medium" for s in j_issues["suggestions"])
        and j_issues["suggestion_source"] == "rule_based_unconfigured",
        j_issues.get("suggestions"),
    )

    # 2. Fixture returning legitimate empty recommendation list (all rules pass)
    with dns_patch:
        with patch.object(
            backend_main,
            "_fetch_html_sync",
            return_value={"html": PASSING_HTML_FIXTURE, "status_code": 200, "response_time": 0.12},
        ):
            with patch.object(backend_main, "fetch_pagespeed", new=AsyncMock(return_value=psi_off)):
                with patch.object(
                    backend_main,
                    "_probe_internal_resources_sync",
                    return_value={"checked_count": 1, "broken_internal_links": [], "missing_assets": [], "unverified_count": 0},
                ):
                    r_empty = client.post("/analyze", headers=hdr, json={"url": "https://fixture-passing.local.test/"})

    check("t3_empty_recs_report_200", r_empty.status_code == 200, r_empty.text)
    j_empty = r_empty.json()
    check(
        "t3_empty_recs_valid_report_preserves_scores_and_source",
        j_empty["suggestions"] == []
        and j_empty["ux_score"] >= 85
        and j_empty["suggestion_source"] == "rule_based_unconfigured",
        j_empty,
    )

    # Confirm persisted GET /reports/{id} matches empty suggestions without error
    r_empty_get = client.get(f"/reports/{j_empty['id']}", headers=hdr)
    check("t3_empty_recs_get_report_200", r_empty_get.status_code == 200 and r_empty_get.json()["suggestions"] == [])

    # 3. Sparse / missing optional recommendation fields in saved temp DB record
    uid = str(reg.json()["user"]["id"])
    with backend_main.get_db() as conn:
        cur = conn.execute(
            """INSERT INTO reports (user_id, url, ux_score, accessibility, performance, seo, suggestions, core_web_vitals, data_source, suggestion_source, analysis_meta, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                uid,
                "https://fixture-sparse.local.test/",
                78,
                84,
                80,
                76,
                json.dumps([{"title": "Clarify navigation aria landmarks"}]),
                "{}",
                "html_only",
                "rule_based_fallback",
                "{}",
                "2026-12-02 15:00:00 UTC",
            ),
        )
        sparse_id = cur.lastrowid
        conn.commit()

    r_sparse = client.get(f"/reports/{sparse_id}", headers=hdr)
    check(
        "t3_sparse_optional_fields_get_200",
        r_sparse.status_code == 200
        and len(r_sparse.json()["suggestions"]) == 1
        and r_sparse.json()["suggestions"][0]["title"] == "Clarify navigation aria landmarks",
        r_sparse.text,
    )

    # 4. Frontend architecture & mode/empty-state/UX-priority-model source verification
    heat_src = (REPO_ROOT / "components/heatmap-visualization.tsx").read_text()
    insights_src = (REPO_ROOT / "components/ai-insights.tsx").read_text()
    dash_src = (REPO_ROOT / "app/(main)/dashboard/page.tsx").read_text()
    analyze_src = (REPO_ROOT / "app/(main)/analyze/page.tsx").read_text()
    detail_src = (REPO_ROOT / "app/(main)/reports/[id]/page.tsx").read_text()

    check(
        "t3_dashboard_uses_shared_ai_insights_and_no_misleading_empty_copy",
        "<AIInsights" in dash_src
        and "hasReport={Boolean(latestReport)}" in dash_src
        and "No recommendations yet" not in dash_src,
    )
    check(
        "t3_existing_report_empty_state_accurate",
        "No actionable issues triggered for this report" in insights_src
        and "AIInsightsProps" in insights_src
        and "reportId" in insights_src,
    )
    check(
        "t3_recommendations_render_priority_category_explanation_improvement_source",
        all(tok in insights_src for tok in ["Explanation:", "Suggested improvement:", "item.category", "config.label", "Claude AI", "Rule-Based"]),
    )
    check(
        "t3_ux_priority_model_and_distinct_click_move_scroll_modes",
        "UX Priority Model" in heat_src
        and "High Priority" in heat_src
        and "Medium Priority" in heat_src
        and "Low Priority" in heat_src
        and "buildConceptualOverlay" in heat_src
        and "ArrowRight" in heat_src
        and "ArrowLeft" in heat_src
        and 'data-wireframe-mode={activeTab}' in heat_src
        and 'data-zero-findings="true"' in heat_src
        and 'data-mode-marker="scroll"' in heat_src
        and 'data-mode-marker="move"' in heat_src
        and 'data-mode-marker="click"' in heat_src
        and "not live visitor tracking." in heat_src
        and "Simulated Wireframe" in heat_src
        and "not live click tracking" in heat_src,
    )
    check(
        "t3_all_views_pass_report_to_heatmap",
        "report={latestReport}" in dash_src and "report={result}" in analyze_src and "report={report}" in detail_src,
    )

    # 5. Phase 4.2 hidden-element diagnostics & performance scope clarifications
    hidden_html = """<!doctype html><html lang="en"><head><title>Hidden Controls Test Page With Complete SEO Metadata</title>
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta name="description" content="Testing hidden HTML control exclusion vs non-hidden controls in static HTML diagnostics.">
    <link rel="canonical" href="https://example.com/hidden-test">
    </head><body><header><nav><a href="/about">About</a></nav></header>
    <main><h1>Hidden Element Diagnostics Test</h1>
    <p>Paragraph with sufficient main content words for clean static evaluation and proper heading structure across this test fixture.</p>
    <form>
      <label for="vis-email">Email</label><input id="vis-email" type="email">
      <button type="submit">Get Started</button>
      <input type="text" hidden>
      <input type="search" aria-hidden="true">
      <div style="display: none"><input type="text"><button></button></div>
      <div hidden><button></button></div>
      <button style="visibility: hidden"></button>
    </form></main></body></html>"""
    pd_hidden = backend_main.parse_html(hidden_html, "https://example.com/hidden-test")
    scores_hidden = {"ux_score": 92, "accessibility": 100, "performance": 100, "seo": 92}
    sugs_hidden = backend_main._rule_based_suggestions(pd_hidden, {}, scores_hidden)
    meta_hidden = backend_main._build_analysis_metadata(
        pd_hidden,
        {"available": True, "performance": 100, "accessibility": 100, "seo": 100, "core_web_vitals": {"lcp": "0.9 s"}},
        scores_hidden,
    )
    check(
        "p42_html_hidden_controls_not_definite_failures",
        pd_hidden["inputs_missing_label"] == 0
        and pd_hidden["buttons_missing_name"] == 0
        and pd_hidden["inputs_missing_label_hidden"] == 3
        and pd_hidden["buttons_missing_name_hidden"] == 3
        and meta_hidden["diagnostics"]["control_visibility_unverified"] is True
        and not any("form" in s.title.lower() or "button" in s.title.lower() for s in sugs_hidden),
        f"pd={pd_hidden} sugs={[s.title for s in sugs_hidden]}",
    )

    unhidden_html = """<!doctype html><html lang="en"><head><title>Unhidden Controls Visibility Unverified Fixture</title>
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta name="description" content="Fixture with non-hidden unlabeled controls to confirm unverified CSS visibility wording.">
    </head><body><main><h1>Controls Fixture</h1>
    <form><input type="text"><button></button></form></main></body></html>"""
    pd_unhidden = backend_main.parse_html(unhidden_html, "https://example.com/unhidden")
    scores_unhidden = {"ux_score": 55, "accessibility": 60, "performance": 100, "seo": 75}
    sugs_unhidden = backend_main._rule_based_suggestions(pd_unhidden, {}, scores_unhidden)
    check(
        "p42_non_hidden_controls_flagged_with_unverified_visibility",
        pd_unhidden["inputs_missing_label"] == 1
        and pd_unhidden["buttons_missing_name"] == 1
        and any("visibility could not be verified" in s.description.lower() for s in sugs_unhidden),
        f"sugs={[s.description for s in sugs_unhidden]}",
    )

    pdf_bytes = backend_main.generate_pdf_report(
        {
            "url": "https://example.com/",
            "created_at": "2026-12-02 21:00:00 UTC",
            "data_source": "pagespeed",
            "suggestion_source": "rule_based_fallback",
            "ux_score": 88,
            "accessibility": 96,
            "performance": 100,
            "seo": 90,
            "core_web_vitals": {"lcp": "0.8 s"},
            "score_breakdown": meta_hidden["score_breakdown"],
            "diagnostics": meta_hidden["diagnostics"],
            "limitations": meta_hidden["limitations"],
            "suggestions": [{"priority": "Low", "title": "Review UX", "description": "Sample note"}],
        }
    )
    check("p42_pdf_generates_valid_header", pdf_bytes.startswith(b"%PDF-"), len(pdf_bytes))

    backend_src = (REPO_ROOT / "backend/main.py").read_text()
    trans_src = (REPO_ROOT / "components/analysis-transparency.tsx").read_text()
    check(
        "p42_performance_scope_clarified_in_ui_and_pdf",
        "the entire website is defect-free" in backend_src
        and "not proof the entire site is defect-free" in backend_src
        and "filter((spot) => spot.findingsCount > 0)" in heat_src
        and "not verify interactive flows or prove the entire site is defect-free" in trans_src
        and "not proof the site is defect-free" in dash_src
        and "not full-site defect proof" in detail_src
        and "not full-site defect proof" in analyze_src,
    )

    after_sha = hashlib.sha256(REAL_DB.read_bytes()).hexdigest() if REAL_DB.exists() else None
    check("real_db_untouched", BEFORE_SHA == after_sha, f"{BEFORE_SHA} != {after_sha}")

    shutil.rmtree(tmpdir, ignore_errors=True)
    print(f"\nATTENTION & RECOMMENDATIONS SUMMARY: passed={passed}, failed={failed}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    run_tests()
