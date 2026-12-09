# Smart UX Analyzer — AI-Powered UX Intelligence Platform

Full-stack UX auditing platform built with **Next.js (App Router)**, **FastAPI**, and **SQLite**. It evaluates website usability, accessibility, SEO, and performance using SSRF-hardened static HTML inspection, optional Google PageSpeed Insights (Lighthouse) metrics, UX heuristic scoring, an Illustrative Attention Model, rule-based and optional Claude AI recommendations, and ReportLab PDF export.

**Live Demo:** [https://smart-ux-analyzer.vercel.app](https://smart-ux-analyzer.vercel.app)

## Key Features

- Usability, accessibility, SEO, and performance scoring combining measured PageSpeed Insights metrics with static HTML heuristics
- Transparent score methodology, Core Web Vitals telemetry, and honest handling of WAF/bot-challenged or HTML-unavailable responses
- Rule-based UX diagnostics with optional Claude AI recommendations (`claude-3-haiku-20240307`) and clear source attribution
- Illustrative Attention Model (`Click`, `Move`, `Scroll`) derived from audit structure and findings
- Interactive dashboard, saved report history, and multi-page ReportLab PDF exports
- Email/password authentication and optional Google Sign-In

## Tech Stack

- **Frontend:** Next.js (App Router), React, TypeScript, Tailwind CSS (`vercel.json` deployment config included)
- **Backend:** FastAPI, Python, SQLite, BeautifulSoup4 / lxml, ReportLab
- **Optional Integrations:** Google PageSpeed Insights API, Anthropic Claude API, Google Identity Services (OAuth)

## Prerequisites

- **Node.js** 20+ and **pnpm** (recommended, `pnpm-lock.yaml` included) or **npm**
- **Python** 3.12+ (with `venv`)

## 1. Clone & Install Frontend Dependencies

```bash
git clone https://github.com/Hari-Zeed/smart-ux-analyzer.git
cd smart-ux-analyzer
pnpm install
# or: npm install
```

Create `.env.local` in the repository root (ignored by Git):

```env
NEXT_PUBLIC_API_URL=http://localhost:8000
# Optional: Google Web OAuth Client ID for "Continue with Google"
# NEXT_PUBLIC_GOOGLE_CLIENT_ID=
# Optional: enable Vercel Analytics
# NEXT_PUBLIC_ENABLE_VERCEL_ANALYTICS=true
```

## 2. Set Up the Backend

```bash
cd backend
python3 -m venv venv
./venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
```

Configure `backend/.env` (never commit `.env` files):

- `SECRET_KEY` — cryptographically random JWT signing secret (at least 32 characters; placeholders are rejected in production).
- `PAGESPEED_API_KEY` *(optional)* — Google PageSpeed Insights API key for measured Lighthouse performance/accessibility/SEO scores and Core Web Vitals.
- `ANTHROPIC_API_KEY` *(optional)* — Anthropic API key for optional Claude-generated UX suggestions (`claude-3-haiku-20240307`); when omitted or unavailable, the analyzer falls back cleanly to deterministic rule-based recommendations.
- `GOOGLE_CLIENT_ID` *(optional)* — must match `NEXT_PUBLIC_GOOGLE_CLIENT_ID` if Google Sign-In is enabled.

The local SQLite database (`backend/ux_analyzer.db`) is created automatically on backend startup and excluded by `.gitignore`.

## 3. Run Locally

Start the FastAPI backend (`http://127.0.0.1:8000`):

```bash
cd backend
./venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8000 --reload
```

In a separate terminal, start the Next.js frontend (`http://localhost:3000`):

```bash
pnpm dev
# or: npm run dev
```

## 4. Type Check & Production Build

```bash
npx tsc --noEmit
pnpm build
# or: npm run build
```

## 5. Run Automated Tests

All automated suites run against isolated temporary SQLite databases and do not modify `backend/ux_analyzer.db`:

```bash
node tests/test_recommendations_ts.mjs
./backend/venv/bin/python tests/test_phase1.py
./backend/venv/bin/python tests/test_phase2_security.py
./backend/venv/bin/python tests/test_phase2b_remediation.py
./backend/venv/bin/python tests/test_phase3_accuracy.py
./backend/venv/bin/python tests/test_phase4_benchmark_and_integration.py
./backend/venv/bin/python tests/test_attention_and_recommendations.py
./backend/venv/bin/python tests/test_html_inspection_reliability.py
```

## Architecture & Scope Notes

- **Static HTML Inspection:** Page structure, headings, links, forms, and visibility heuristics are parsed from the fetched HTML response without headless browser execution in the backend. Sites protected by bot challenges/WAFs (such as HTTP `202` with `x-amzn-waf-action: challenge` or HTTP `403`/`429`) are reported transparently as HTML inspection unavailable rather than fabricated as site defects.
- **Measured vs. Heuristic Metrics:** Google PageSpeed Insights supplies measured lab performance/Core Web Vitals when `PAGESPEED_API_KEY` is configured and the target is reachable by PSI; the attention heatmap is an illustrative heuristic model rather than recorded user eye-tracking telemetry.
