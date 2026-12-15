<div align="center">
  <img src="static/seeninai-mark.png" width="110" alt="SeenInAI Logo" />
  <h1>SeenInAI — AI Visibility Audit Platform</h1>
  <p><b>Measure how AI assistants discover, mention, and compare your brand against competitors.</b></p>

  <p>
    <a href="https://seeninai-production.up.railway.app" target="_blank"><b>🌐 Open Live App</b></a>
    &nbsp;·&nbsp;
    <code>https://seeninai-production.up.railway.app</code>
  </p>
</div>

---

## Live Deployment

- **Live Web App:** https://seeninai-production.up.railway.app
- **GitHub Repository:** https://github.com/pm0221/seeninai

---

## Problem Statement

Customers increasingly ask AI assistants (**Gemini**, **ChatGPT**, **Perplexity**) for buying advice instead of clicking traditional search links—asking questions such as:
- *"Which smart watch is best under ₹5,000 for daily fitness?"*
- *"Compare top life insurance providers in India."*

Most brands have **zero visibility** into whether AI assistants mention them, which competitors appear instead, what real consumer questions drive those answers, or how consistent those AI recommendations are across repeated runs.

**SeenInAI** solves this by automating competitor discovery, multi-site keyword intelligence, real consumer discussion mining, natural query generation, and **3-pass AI visibility auditing** into a single interactive report.

---

## Key Features

- **Automatic Competitor Discovery & URL Resolution:** Discovers direct competitors in your category along with their official websites.
- **Multi-Site Scraping & NLP Keyword Extraction:** Scrapes your website and competitor websites (`Crawl4AI` + `BeautifulSoup`), cleans UI/script noise, and extracts high-signal domain terms using `spaCy` and `TF-IDF`.
- **Scoped Keyword Intersection & Relevance Ranking:** Finds shared keywords across the current run's scraped websites (`ChromaDB`), ranks them by relevance to your category, and keeps the **top 65%**.
- **Real Consumer Context Mining:** Collects authentic phrasing and questions from **Google**, **People Also Ask (PAA)**, **Reddit**, and Hinglish search amplifiers.
- **Natural Data-Driven Query Generation:** Generates natural, un-patterned customer queries via **Groq** grounded in the selected keywords and mined discussions, filtering out low-confidence (`LC`) noise while keeping High (`HC`) and Moderate (`MC`) queries.
- **3-Pass Consistency Auditing (`HC` / `MC` / `DROP`):** Tests each query across **3 independent passes** (3 simultaneous silent tabs locally or parallel API passes in cloud mode) so random one-off mentions don't distort scores.
- **Live SaaS Dashboard & Inline Report:** Real-time circular progress ring, smoothed ETA countdown, live **Final Keywords** list, 10-phase timeline, expandable inline HTML report, and one-click HTML report download.

---

## System Architecture

```text
+-----------------------------------------------------------------------------+
|                        SeenInAI Web Dashboard (FastAPI)                     |
|   Brand + URL + Category Input  -->  Live SSE Progress Ring, ETA & Report   |
+--------------------------------------┬--------------------------------------+
                                       |
                                       ▼
+-----------------------------------------------------------------------------+
|                     10-Phase AI Visibility Pipeline                         |
|                                                                             |
|  [1] Competitor Discovery & URL Resolution  (competitor_finder.py)          |
|   └─► [2] Multi-Site Scraping               (website_scraper.py / Crawl4AI) |
|        └─► [3] Keyword Extraction & Scope   (keyword_extractor / intersect) |
|             └─► [4] Category Ranking Top 65% (keyword_ranker.py)            |
|                  └─► [5] Consumer Mining    (context_miner: Reddit/PAA)     |
|                       └─► [6-7] Natural Query Gen (query_generator / Groq)  |
|                            └─► [8] 3-Pass AI Audit (gemini_auditor.py)      |
|                                 └─► [9-10] Scoring, SOV & HTML Report       |
+-----------------------------------------------------------------------------+
```

---

## Tech Stack

| Layer | Technology |
|---|---|
| **Backend & Streaming** | Python 3.11, FastAPI, Uvicorn, Server-Sent Events (SSE) |
| **Frontend** | HTML5, CSS3, Vanilla JavaScript, Inline SVG Progress & Charts |
| **Web Scraping** | Crawl4AI, Playwright (Chromium), BeautifulSoup4 |
| **NLP & Vector Memory** | spaCy (`en_core_web_sm`), scikit-learn (`TF-IDF`), ChromaDB |
| **LLM Inference** | Groq API (`openai/gpt-oss-120b`), Google Gemini (API / Headless) |
| **Deployment** | Docker, Railway (`railway.toml`) |

---

## Screenshots

> Add your dashboard and report screenshots inside `static/screenshots/` (or `docs/`) and uncomment the image tags below.

<!--
### 1. Live Audit Setup & Progress Ring
![SeenInAI Dashboard](static/screenshots/dashboard.png)

### 2. Generated AI Visibility Report
![SeenInAI Report](static/screenshots/report.png)
-->

---

## Project Structure

```text
seeninai/
├── app.py                   # FastAPI server, SSE /progress stream, report & logo routes
├── web_runner.py            # 10-phase web pipeline with live %, sub-steps & smoothed ETA
├── main.py                  # CLI entry point
├── config.py                # Environment & path configuration
├── competitor_finder.py     # Competitor discovery & missing URL resolution
├── website_scraper.py       # Crawl4AI + HTTP + Playwright scraper with noise filtering
├── keyword_extractor.py     # spaCy noun-chunk + TF-IDF keyword extraction
├── chroma_memory.py         # ChromaDB storage for keywords & mined context
├── keyword_intersection.py  # Current-run cross-competitor keyword intersection
├── keyword_ranker.py        # Category relevance ranking (top 65% selection)
├── context_miner.py         # Google, PAA, Reddit & Hinglish consumer discussion miner
├── category_builder.py      # Industry & audience context analyzer
├── query_generator.py       # Natural, data-driven query generation & HC/MC filtering
├── confidence_engine.py     # Multi-layer query confidence scoring helpers
├── gemini_auditor.py        # 3-pass visibility auditor (3 silent tabs locally / API in cloud)
├── response_parser.py       # Brand presence & session consistency parser
├── analytics.py             # Points, Mention Rate, Share of Voice & intent breakdown
├── report_generator.py      # Standalone dark-mode & print-ready HTML report generator
├── templates/
│   └── index.html           # SeenInAI SaaS web interface
├── static/
│   ├── seeninai-logo.png    # Full SeenInAI brand logo
│   └── seeninai-mark.png    # Transparent eye mark icon
├── Dockerfile               # Container build with Playwright Chromium & spaCy model
├── railway.toml             # Railway build & healthcheck configuration
└── requirements.txt         # Python dependencies
```

---

## Run Locally

1. **Clone the repository:**
   ```bash
   git clone https://github.com/pm0221/seeninai.git
   cd seeninai
   ```

2. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   python -m spacy download en_core_web_sm
   playwright install chromium
   ```

3. **Create `.env` in the project root:**
   ```env
   GROQ_API_KEY=your_groq_api_key
   GEMINI_API_KEY=your_gemini_api_key_optional
   ```

4. **Start SeenInAI:**
   ```bash
   python app.py
   ```
   Opens automatically at `http://localhost:8000`.

---

## Author & License

**Prayag Maru**
- GitHub: [@pm0221](https://github.com/pm0221)
- Live App: https://seeninai-production.up.railway.app

© 2026 Prayag Maru. All rights reserved.
