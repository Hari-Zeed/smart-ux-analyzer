import hashlib
import os
import shutil
import socket
import sys
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient

sys.dont_write_bytecode = True

REPO_ROOT = Path(__file__).resolve().parent.parent
REAL_DB = REPO_ROOT / "backend" / "ux_analyzer.db"
BEFORE_SHA = hashlib.sha256(REAL_DB.read_bytes()).hexdigest() if REAL_DB.exists() else None

tmpdir = Path(tempfile.mkdtemp(prefix="ux_phase3_acc_"))
tmp_db = tmpdir / "phase3_test.db"
if REAL_DB.exists():
    shutil.copy2(REAL_DB, tmp_db)

os.environ["SMART_UX_DB_PATH"] = str(tmp_db)
sys.path.insert(0, str(REPO_ROOT / "backend"))
import main as backend_main  # noqa: E402


def run_phase3_tests():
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

    psi_off = {"available": False, "core_web_vitals": {}}

    # ── 1. Empty pages -> zero scores & honest empty diagnostic ───────────────
    for label, empty_html in [("empty_str", ""), ("blank_doc", "<html><head></head><body>   </body></html>")]:
        pd_empty = backend_main.parse_html(empty_html, base_url="https://example.com/")
        pd_empty["response_time"] = 0.05
        sc_empty = backend_main.calculate_scores(pd_empty, psi_off)
        meta_empty = backend_main._build_analysis_metadata(pd_empty, psi_off, sc_empty)
        sugs_empty = backend_main._rule_based_suggestions(pd_empty, psi_off, sc_empty)
        check(
            f"empty_{label}_zero_scores",
            pd_empty["is_empty_html"] is True
            and sc_empty == {"ux_score": 0, "accessibility": 0, "performance": 0, "seo": 0},
            (pd_empty.get("is_empty_html"), sc_empty),
        )
        check(
            f"empty_{label}_diagnostic_and_limitation",
            meta_empty["diagnostics"]["page_type"] == "empty_html"
            and any("empty" in s.title.lower() for s in sugs_empty)
            and any("empty or minimal HTML" in lim for lim in meta_empty["limitations"]),
            (sugs_empty, meta_empty["limitations"]),
        )

    # ── 2. Malformed HTML + case-insensitive meta + empty canonical + noindex ─
    malformed_html = """
    <HTML><head>
      <TITLE>Mixed Case SEO Title With Enough Characters To Test</title>
      <Meta Name="Description" Content="Case insensitive meta description should be detected cleanly by the HTML parser without failing.">
      <Meta Name="Robots" Content="noindex, nofollow">
      <LINK REL="canonical" HREF="">
      <meta name="viewport" content="width=device-width, initial-scale=1">
    </head>
    <body>
      <h1>Heading One
      <p>Unclosed paragraph followed by empty button
      <button></button>
    """
    pd_mal = backend_main.parse_html(malformed_html, base_url="https://example.com/")
    pd_mal["response_time"] = 0.2
    sc_mal = backend_main.calculate_scores(pd_mal, psi_off)
    sugs_mal = backend_main._rule_based_suggestions(pd_mal, psi_off, sc_mal)

    check("malformed_case_insensitive_meta_desc", pd_mal["has_meta_description"] is True and pd_mal["meta_description_length"] > 40)
    check("malformed_empty_canonical_rejected", pd_mal["has_canonical"] is False)
    check("malformed_noindex_detected_and_penalized", pd_mal["is_noindex"] is True and sc_mal["seo"] <= 65, sc_mal)
    check("malformed_empty_button_caught", pd_mal["buttons_missing_name"] == 1)
    check(
        "malformed_suggestions_flag_noindex_and_button",
        any("noindex" in s.title.lower() for s in sugs_mal)
        and any("accessible names to buttons" in s.title.lower() for s in sugs_mal),
        [s.title for s in sugs_mal],
    )

    # ── 3. Accessibility false-positive elimination & false-negative capture ───
    modern_a11y_html = """
    <!doctype html>
    <html lang="en">
      <head>
        <title>Modern Accessible Web Page Example With Ideal Title Len</title>
        <meta name="description" content="A thorough and accessible modern HTML page using wrapped labels, aria-label, decorative empty alt images, and semantic landmarks.">
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <link rel="canonical" href="https://example.com/modern">
        <meta property="og:title" content="Modern Accessible Page">
        <meta property="og:image" content="https://example.com/og.png">
        <script type="application/ld+json">{"@context":"https://schema.org"}</script>
      </head>
      <body>
        <header><a href="#main-content">Skip to main content</a><nav><a href="/about">About</a></nav></header>
        <main id="main-content">
          <h1>Accessible Design Guide</h1>
          <img src="/hero.jpg" alt="Team collaborating at a UX whiteboard">
          <img src="/divider.png" alt="">
          <h2>Interactive Controls</h2>
          <form>
            <label>Full Name <input type="text" name="name"></label>
            <input type="search" aria-label="Search site">
            <span id="role-lbl">Role</span>
            <select aria-labelledby="role-lbl"><option>Designer</option></select>
            <textarea title="Additional comments"></textarea>
            <button type="submit">Get Started</button>
            <button type="button" aria-label="Close modal"><svg></svg></button>
          </form>
          <h3>Details</h3>
          <p>First detailed paragraph explaining accessible semantic markup and clear reading hierarchy for all users.</p>
          <p>Second paragraph adding substantive instructional content so the page is genuinely rich and informative.</p>
          <a href="/pricing">See Pricing</a>
          <a href="/demo">Book Demo</a>
        </main>
        <footer><p>Footer note</p></footer>
      </body>
    </html>
    """
    pd_mod = backend_main.parse_html(modern_a11y_html, base_url="https://example.com/modern")
    pd_mod["response_time"] = 0.25
    sc_mod = backend_main.calculate_scores(pd_mod, psi_off)
    check(
        "a11y_no_false_positives_decorative_and_labels",
        pd_mod["num_images"] == 2
        and pd_mod["num_images_missing_alt"] == 0
        and pd_mod["num_images_empty_alt"] == 1
        and pd_mod["inputs_missing_label"] == 0
        and pd_mod["buttons_missing_name"] == 0
        and pd_mod["has_lang_attr"] is True
        and sc_mod["accessibility"] == 100,
        (pd_mod, sc_mod),
    )

    bad_a11y_html = """
    <html>
      <head><title>Broken Accessibility Page</title></head>
      <body>
        <h1>Main Title</h1>
        <h4>Skipped directly to H4</h4>
        <img src="/photo1.jpg">
        <form>
          <input type="text" placeholder="No label">
          <select><option>Opt</option></select>
          <textarea></textarea>
          <button></button>
        </form>
      </body>
    </html>
    """
    pd_bad_a11y = backend_main.parse_html(bad_a11y_html, base_url="https://example.com/")
    pd_bad_a11y["response_time"] = 0.2
    sc_bad_a11y = backend_main.calculate_scores(pd_bad_a11y, psi_off)
    check(
        "a11y_catches_missing_lang_skipped_headings_controls_buttons",
        pd_bad_a11y["has_lang_attr"] is False
        and pd_bad_a11y["skipped_heading_levels"] == ["h1->h4"]
        and pd_bad_a11y["inputs_missing_label"] == 3
        and pd_bad_a11y["buttons_missing_name"] == 1
        and pd_bad_a11y["num_images_missing_alt"] == 1
        and sc_bad_a11y["accessibility"] <= 40,
        (pd_bad_a11y, sc_bad_a11y),
    )

    # ── 4. JavaScript-rendered CSR SPA shell detection & honest capping ────────
    csr_html = """
    <!doctype html>
    <html lang="en">
      <head><title>React SPA</title><meta name="viewport" content="width=device-width, initial-scale=1"></head>
      <body>
        <div id="root"></div>
        <noscript>You need to enable JavaScript to run this app.</noscript>
        <script src="/static/js/vendor.js"></script>
        <script src="/static/js/main.js"></script>
      </body>
    </html>
    """
    pd_csr = backend_main.parse_html(csr_html, base_url="https://example.com/")
    pd_csr["response_time"] = 0.1
    sc_csr = backend_main.calculate_scores(pd_csr, psi_off)
    meta_csr = backend_main._build_analysis_metadata(pd_csr, psi_off, sc_csr)
    sugs_csr = backend_main._rule_based_suggestions(pd_csr, psi_off, sc_csr)
    check(
        "csr_spa_detected_and_capped",
        pd_csr["is_likely_csr"] is True
        and sc_csr["accessibility"] <= 45
        and sc_csr["performance"] <= 55
        and sc_csr["ux_score"] <= 45,
        (pd_csr["is_likely_csr"], sc_csr),
    )
    check(
        "csr_spa_warning_in_suggestions_and_limitations",
        any("javascript-rendered spa" in s.title.lower() for s in sugs_csr)
        and any("JavaScript-rendered" in lim for lim in meta_csr["limitations"]),
        (sugs_csr, meta_csr["limitations"]),
    )

    # ── 5. Link farm boilerplate doesn't inflate content score & UX weights work ─
    link_farm_links = "\n".join(f'<a href="/item-{i}">Link word {i} click here now</a>' for i in range(220))
    link_farm_html = f"<html><head><title>Tiny</title></head><body><h1>One</h1>{link_farm_links}</body></html>"
    pd_farm = backend_main.parse_html(link_farm_html, base_url="https://example.com/")
    pd_farm["response_time"] = 0.2
    ux_subs_farm = backend_main._compute_ux_subscores(pd_farm, 0.2)
    check(
        "link_farm_not_inflating_content_score",
        pd_farm["main_content_word_count"] < 20 and ux_subs_farm["content"] == 0,
        (pd_farm["main_content_word_count"], ux_subs_farm),
    )

    # In PSI mode, even with 100/100 Perf+SEO+A11y, a barebones page with 0 CTA/nav/content scores much lower UX than well-structured page
    psi_perfect = {"available": True, "performance": 100, "seo": 100, "accessibility": 100, "core_web_vitals": {"lcp": "1.2 s"}}
    bare_pd = backend_main.parse_html("<html><head><title>Bare</title></head><body><h1>Hello</h1></body></html>", base_url="https://example.com/")
    bare_pd["response_time"] = 0.2
    sc_bare_psi = backend_main.calculate_scores(bare_pd, psi_perfect)
    sc_mod_psi = backend_main.calculate_scores(pd_mod, psi_perfect)
    check(
        "ux_weights_distinguish_bare_vs_structured_in_psi",
        sc_bare_psi["ux_score"] <= 60 and sc_mod_psi["ux_score"] >= 85,
        (sc_bare_psi, sc_mod_psi),
    )

    # Missing CWV fields remain None / omitted cleanly and limitations note them
    psi_partial_cwv = {
        "available": True,
        "performance": 85,
        "seo": 90,
        "accessibility": 95,
        "core_web_vitals": {"lcp": "2.0 s", "fcp": "1.0 s", "cls": None, "tbt": None, "inp": None, "ttfb": None, "speed_index": None},
    }
    meta_part = backend_main._build_analysis_metadata(pd_mod, psi_partial_cwv, backend_main.calculate_scores(pd_mod, psi_partial_cwv))
    check(
        "missing_cwvs_disclosed_in_limitations",
        any("CLS, TBT, INP, TTFB" in lim for lim in meta_part["limitations"]),
        meta_part["limitations"],
    )

    # ── 6. Broken internal links, missing assets & SSRF probe preservation ────
    html_with_resources = """
    <html lang="en">
      <head>
        <title>Resource Probe Test Page With Good Title Length Here</title>
        <meta name="description" content="Testing internal resource checks, missing assets, broken internal links, and SSRF protection against localhost URLs.">
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <link rel="stylesheet" href="/styles/ok.css">
      </head>
      <body>
        <h1>Resources Check</h1>
        <img src="/img/missing.png" alt="Missing asset">
        <img src="http://127.0.0.1/secret.png" alt="Off-origin localhost">
        <a href="/broken-page">Get Started</a>
        <a href="/timeout-page">Pricing</a>
        <a href="https://external.example.org/docs">External docs</a>
      </body>
    </html>
    """
    pd_res = backend_main.parse_html(html_with_resources, base_url="https://example.com/home")
    pd_res["response_time"] = 0.2

    def fake_probe_status(target_url: str, deadline: float):
        if target_url.endswith("/styles/ok.css"):
            return 200
        if target_url.endswith("/img/missing.png"):
            return 404
        if target_url.endswith("/broken-page"):
            return 404
        if target_url.endswith("/timeout-page"):
            return None
        return 200

    with patch.object(backend_main, "_probe_single_resource_sync", side_effect=fake_probe_status):
        res_summary = backend_main._probe_internal_resources_sync("https://example.com/home", pd_res)

    check(
        "broken_links_and_missing_assets_detected",
        len(res_summary["broken_internal_links"]) == 1
        and res_summary["broken_internal_links"][0]["url"] == "https://example.com/broken-page"
        and len(res_summary["missing_assets"]) == 1
        and res_summary["missing_assets"][0]["url"] == "https://example.com/img/missing.png"
        and res_summary["unverified_count"] == 1
        and res_summary["checked_count"] == 3,
        res_summary,
    )

    # Confirm off-origin localhost img was NEVER queued in same-origin assets AND _probe_single_resource_sync blocks direct private IP too
    check(
        "ssrf_localhost_asset_excluded_and_blocked",
        all("127.0.0.1" not in u for u, _ in pd_res["_asset_candidates"])
        and backend_main._probe_single_resource_sync("http://127.0.0.1/secret.png", 9999999999.0) is None,
    )

    # Suggestions & scores incorporate broken links and missing assets cleanly
    sc_res = backend_main.calculate_scores(pd_res, psi_off, resource_summary=res_summary)
    sugs_res = backend_main._rule_based_suggestions(pd_res, psi_off, sc_res, resource_summary=res_summary)
    check(
        "broken_resource_suggestions_high_priority",
        any("broken internal links" in s.title.lower() and s.priority == "High" for s in sugs_res)
        and any("missing css, js, or image assets" in s.title.lower() and s.priority == "High" for s in sugs_res),
        [s.title for s in sugs_res],
    )

    # ── 7. Full FastAPI /analyze -> DB persistence -> GET -> PDF + unreachable URLs ─
    client = TestClient(backend_main.app)
    backend_main._rate_limiter.reset()
    reg_r = client.post("/auth/register", json={"name": "Phase3 Tester", "email": "p3.tester@local.test", "password": "Password123!"})
    hdr = {"Authorization": f"Bearer {reg_r.json()['access_token']}"}

    # Inaccessible target URLs fail cleanly without saving garbage reports
    before_reports_cnt = len(client.get("/reports", headers=hdr).json())
    with patch.object(backend_main.socket, "getaddrinfo", side_effect=socket.gaierror("NXDOMAIN")):
        r_dns_fail = client.post("/analyze", headers=hdr, json={"url": "https://nonexistent.example.invalid/"})
    check("inaccessible_dns_error_502", r_dns_fail.status_code == 502, r_dns_fail.text)

    with patch.object(backend_main, "_validate_and_resolve_url", return_value=("https", "example.com", 443, "93.184.215.14", "/missing")):
        with patch.object(backend_main, "_fetch_html_sync", side_effect=backend_main.HTTPException(status_code=404, detail="Target URL returned 404 Not Found.")):
            r_404 = client.post("/analyze", headers=hdr, json={"url": "https://example.com/missing"})
    check("inaccessible_404_preserved", r_404.status_code == 404, r_404.text)
    check("inaccessible_does_not_create_report", len(client.get("/reports", headers=hdr).json()) == before_reports_cnt)

    # Full end-to-end /analyze with CSR + missing metadata HTML & HTML-only mode (fully offline)
    orig_anth = backend_main.ANTHROPIC_API_KEY
    backend_main.ANTHROPIC_API_KEY = ""
    try:
        with patch.object(backend_main.socket, "getaddrinfo", return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.215.14", 443))]):
            with patch.object(backend_main, "_fetch_html_sync", return_value={"html": csr_html, "status_code": 200, "response_time": 0.12}):
                with patch.object(backend_main, "fetch_pagespeed", new=AsyncMock(return_value=psi_off)):
                    with patch.object(backend_main, "_probe_internal_resources_sync", return_value={"checked_count": 2, "broken_internal_links": [], "missing_assets": [{"url": "https://spa.example.com/static/js/main.js", "kind": "script", "status": 404}], "unverified_count": 0}):
                        r_spa = client.post("/analyze", headers=hdr, json={"url": "https://spa.example.com/"})
    finally:
        backend_main.ANTHROPIC_API_KEY = orig_anth

    check("api_phase3_analyze_200", r_spa.status_code == 200, r_spa.text)
    spa_body = r_spa.json()
    check(
        "api_phase3_score_breakdown_diagnostics_limitations",
        spa_body["data_source"] == "html_only"
        and spa_body["core_web_vitals"]["lcp"] is None
        and spa_body["score_breakdown"]["performance"]["basis"] == "csr_static_shell_estimate"
        and spa_body["diagnostics"]["is_likely_csr"] is True
        and len(spa_body["diagnostics"]["missing_assets"]) == 1
        and len(spa_body["limitations"]) >= 4,
        spa_body,
    )

    rep_id = spa_body["id"]
    r_get = client.get(f"/reports/{rep_id}", headers=hdr).json()
    check(
        "api_phase3_persisted_metadata_reloaded",
        r_get["score_breakdown"]["ux_score"]["formula"].startswith("0.45*ux_heuristics")
        and r_get["diagnostics"]["is_likely_csr"] is True
        and len(r_get["limitations"]) >= 4,
        r_get,
    )

    r_pdf = client.get(f"/reports/{rep_id}/pdf", headers=hdr)
    check("api_phase3_pdf_ok", r_pdf.status_code == 200 and r_pdf.content.startswith(b"%PDF-"), r_pdf.status_code)

    # ── 8. Frontend honesty/transparency source checks ────────────────────────
    trans_src = (REPO_ROOT / "components/analysis-transparency.tsx").read_text()
    input_src = (REPO_ROOT / "components/analyze-input-section.tsx").read_text()
    heat_src = (REPO_ROOT / "components/heatmap-visualization.tsx").read_text()
    analyze_src = (REPO_ROOT / "app/(main)/analyze/page.tsx").read_text()
    report_detail_src = (REPO_ROOT / "app/(main)/reports/[id]/page.tsx").read_text()

    check(
        "frontend_surfaces_cwv_and_not_measured",
        "Not measured" in trans_src and "Analysis Scope &amp; Limitations" in trans_src and "Score Basis &amp; Breakdown" in trans_src,
    )
    check(
        "frontend_removed_fake_trust_stats_and_upload_deception",
        "5K+" not in input_src and "98%" not in input_src and 'type="file"' not in input_src,
    )
    check(
        "frontend_heatmap_honestly_labeled_simulated",
        "Simulated Wireframe" in heat_src and "not live click tracking" in heat_src,
    )
    check(
        "frontend_analyze_and_report_detail_render_transparency_panels",
        "AnalysisTransparencyPanels" in analyze_src and "AnalysisTransparencyPanels" in report_detail_src,
    )

    # ── 9. Confirm production DB remained untouched ───────────────────────────
    after_sha = hashlib.sha256(REAL_DB.read_bytes()).hexdigest() if REAL_DB.exists() else None
    check("real_db_untouched", BEFORE_SHA == after_sha, f"{BEFORE_SHA} != {after_sha}")

    shutil.rmtree(tmpdir, ignore_errors=True)
    print(f"\nPHASE 3 ACCURACY SUMMARY: passed={passed}, failed={failed}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    run_phase3_tests()
