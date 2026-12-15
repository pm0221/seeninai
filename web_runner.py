"""
web_runner.py
Runs the full audit pipeline without any input() calls.
Accepts brand name, URL, category, and competitors from the web form.
Reports real-time progress %, sub-steps, counts, and smoothed ETA via update_state and add_log callbacks.
"""
import json
import os
import time


# Phase weight ranges summing to 100% (weighted by real runtime)
PHASE_RANGES = {
    1:  (0.0,  2.0),    # Competitor Discovery
    2:  (2.0,  14.0),   # Website Scraping (Brand + Competitors)
    3:  (14.0, 17.0),   # Keyword Extraction / Intersection
    4:  (17.0, 22.0),   # Keyword Ranking (Top 65%)
    5:  (22.0, 34.0),   # Context Mining
    6:  (34.0, 37.0),   # Category Analysis
    7:  (37.0, 46.0),   # Query Generation
    8:  (46.0, 94.0),   # Gemini Audit (3 silent simultaneous tabs / API)
    9:  (94.0, 97.0),   # Scoring & Analytics
    10: (97.0, 100.0),  # Dashboard Generation
}


def run_pipeline(brand_name: str, brand_url: str, category: str,
                 competitors: list,          # list of {"name": str, "url": str}
                 update_state,               # callback(...)
                 add_log):                   # callback(message: str)
    try:
        from config               import OUTPUTS_PATH
        from competitor_finder    import resolve_missing_urls
        from website_scraper      import scrape
        from keyword_extractor    import extract_keywords
        from chroma_memory        import ChromaMemory
        from keyword_intersection import get_intersection_keywords
        from keyword_ranker       import rank_keywords
        from context_miner        import mine_context
        from category_builder     import build_categories
        from query_generator      import generate_queries
        from gemini_auditor       import run_audit
        from response_parser      import parse_results
        from analytics            import calculate_scores
        from report_generator     import generate_html_report
    except ImportError as e:
        raise RuntimeError(f"Import error: {e}")

    os.makedirs(OUTPUTS_PATH, exist_ok=True)
    run_t0 = time.time()
    has_gemini_api = bool(os.getenv("GEMINI_API_KEY", "").strip())
    prior_q_sec = 2.5 if has_gemini_api else 14.0
    # Conservative total budget for Phases 1-7 (~140s) + Phase 8 (~80 queries * prior)
    est_pre_audit_sec = 140
    est_total_budget = est_pre_audit_sec + int(80 * prior_q_sec)

    counts = {
        "sites_total": 0,
        "sites_done": 0,
        "keywords_intersection": 0,
        "keywords_ranked": 0,
        "final_keywords": [],
        "paa_found": 0,
        "patterns_found": 0,
        "queries_generated": 0,
        "queries_passed": 0,
        "queries_audited": 0,
        "queries_scored": 0,
        "queries_dropped": 0,
    }

    def _emit(phase: int, name: str, sub_step: str = "",
              sub_done: int = 0, sub_total: int = 0, eta_override: int = None):
        lo, hi = PHASE_RANGES.get(phase, (0.0, 100.0))
        frac = (sub_done / sub_total) if sub_total > 0 else 0.0
        pct = round(lo + (hi - lo) * min(1.0, max(0.0, frac)), 1)
        if eta_override is not None:
            eta = max(0, int(eta_override))
        else:
            elapsed = time.time() - run_t0
            # Stable budget-based countdown before Phase 8 begins
            eta = max(20, int(est_total_budget - elapsed))
        update_state(
            current_phase=phase,
            phase_name=name,
            progress_pct=pct,
            eta_seconds=eta,
            sub_step=sub_step,
            sub_done=sub_done,
            sub_total=sub_total,
            counts=dict(counts),
        )

    # Build URL dicts from competitor list and auto-resolve any missing URLs
    audit_competitors = [c["name"] for c in competitors if c.get("name")]
    if not audit_competitors:
        raise RuntimeError("No competitors provided.")

    audit_urls = {brand_name: brand_url}
    all_scrape_urls = {brand_name: brand_url}
    missing_url_names = []
    for c in competitors:
        cname = c.get("name", "").strip()
        curl = c.get("url", "").strip()
        if cname:
            if curl:
                if not curl.startswith("http"):
                    curl = "https://" + curl
                audit_urls[cname] = curl
                all_scrape_urls[cname] = curl
            else:
                missing_url_names.append(cname)

    if missing_url_names:
        add_log(f"Resolving website URLs for {len(missing_url_names)} competitor(s)...")
        resolved = resolve_missing_urls(missing_url_names, category)
        for cname in missing_url_names:
            if resolved.get(cname):
                audit_urls[cname] = resolved[cname]
                all_scrape_urls[cname] = resolved[cname]
                add_log(f"  Resolved {cname} → {resolved[cname]}")

    memory = ChromaMemory()

    # ── Phase 1: Competitor Discovery ─────────────────────────────────────────
    _emit(1, "Competitor Discovery", f"Tracking {brand_name} vs {len(audit_competitors)} competitors", 1, 1)
    add_log(f"Brand: {brand_name} | Category: {category}")
    add_log(f"Competitors ({len(audit_competitors)}): {', '.join(audit_competitors)}")

    # ── Phase 2: Website scraping (Brand + All Competitors) ───────────────────
    sites = list(all_scrape_urls.items())
    counts["sites_total"] = len(sites)
    _emit(2, "Website Scraping", f"Scraping {len(sites)} websites (brand + competitors)...", 0, len(sites))
    add_log(f"Scraping {len(sites)} websites via Crawl4AI...")
    scraped_companies = []
    for idx, (company, url) in enumerate(sites, 1):
        _emit(2, "Website Scraping", f"Scraping {company} ({idx}/{len(sites)})...", idx - 1, len(sites))
        if not url:
            add_log(f"  Skipping {company} (no URL)")
            counts["sites_done"] = idx
            continue
        add_log(f"  [{idx}/{len(sites)}] Scraping {company} ({url})...")
        try:
            text = scrape(url, company)
            if len(text) > 100:
                kws = extract_keywords(text, company)
                memory.store_keywords(company, kws)
                scraped_companies.append(company)
                add_log(f"  {company}: {len(kws)} keywords extracted")
            else:
                add_log(f"  Warning: low content for {company}")
        except Exception as e:
            add_log(f"  Error scraping {company}: {e}")
        counts["sites_done"] = idx
        _emit(2, "Website Scraping", f"Scraped {idx}/{len(sites)} websites", idx, len(sites))

    # ── Phase 3: Keyword intersection (strictly scoped to current run's companies)
    _emit(3, "Keyword Extraction", "Finding common keywords across scraped sites...", 0, 1)
    scope_companies = scraped_companies or list(all_scrape_urls.keys())
    keywords = get_intersection_keywords(memory, min_companies=2, companies=scope_companies)
    if not keywords:
        add_log("  No intersection found. Using brand keywords.")
        keywords = memory.get_keywords_by_company(brand_name) or []
    if not keywords:
        raise RuntimeError("No keywords found after scraping.")
    counts["keywords_intersection"] = len(keywords)
    _emit(3, "Keyword Extraction", f"{len(keywords)} common/top keywords selected", 1, 1)
    add_log(f"  {len(keywords)} keywords from current-run intersection ({len(scope_companies)} sites)")

    # ── Phase 4: Keyword ranking (keep Top 65% most relevant) ─────────────────
    _emit(4, "Keyword Ranking (Gemini)", f"Ranking {len(keywords)} keywords & keeping top 65%...", 0, 1)
    add_log(f"  Ranking {len(keywords)} keywords for '{category}' (keeping top 65%)...")
    try:
        keywords = rank_keywords(keywords, brand_name, category)
        add_log(f"  Top 65% kept: {len(keywords)} keywords after ranking")
    except Exception as e:
        add_log(f"  Keyword ranking failed ({e}) — keeping top 65% order")
        keywords = keywords[:max(10, int(len(keywords) * 0.65))]

    if not keywords:
        raise RuntimeError("No keywords after ranking.")
    counts["keywords_ranked"] = len(keywords)
    counts["final_keywords"] = list(keywords)
    _emit(4, "Keyword Ranking (Gemini)", f"Kept top {len(keywords)} ranked keywords", 1, 1)

    # ── Phase 5: Context mining ───────────────────────────────────────────────
    _emit(5, "Context Mining", f"Mining Reddit, Quora & Google PAA for top {min(len(keywords), 15)} keywords...", 0, 1)
    add_log(f"  Mining Reddit + Google for top {min(len(keywords), 15)} keywords...")
    try:
        context_lines, paa_questions, keyword_patterns = mine_context(
            category, memory, keywords[:15])
        counts["paa_found"] = len(paa_questions)
        counts["patterns_found"] = len(keyword_patterns)
        add_log(f"  {len(paa_questions)} PAA questions & {len(keyword_patterns)} discussion patterns collected")
    except Exception as e:
        add_log(f"  Context mining error: {e}")
        context_lines = paa_questions = keyword_patterns = []
    _emit(5, "Context Mining", f"{counts['paa_found']} PAA + {counts['patterns_found']} patterns collected", 1, 1)

    # ── Phase 6: Category builder ─────────────────────────────────────────────
    _emit(6, "Category Analysis", f"Analyzing industry context for {category}...", 0, 1)
    add_log(f"  Analysing category: {category}")
    try:
        cat_data = build_categories(brand_name, keywords, category)
    except Exception as e:
        add_log(f"  Category builder error: {e}")
        cat_data = {}
    industry = cat_data.get("industry") or category
    cat_data["industry"] = industry
    cat_data["category"] = category
    _emit(6, "Category Analysis", f"Industry detected: {industry}", 1, 1)
    add_log(f"  Industry detected: {industry}")

    # ── Phase 7: Query generation ─────────────────────────────────────────────
    _emit(7, "Query Generation", "Generating consumer queries & filtering HC + MC...", 0, 1)
    add_log("  Generating queries (Groq generation + HC/MC naturalness filter)...")
    queries = generate_queries(
        brand_name, audit_competitors, keywords, memory,
        cat_data, paa_questions, keyword_patterns)
    if not queries:
        raise RuntimeError("No queries generated.")

    counts["queries_passed"] = len(queries)
    counts["queries_generated"] = len(queries)
    intent_map = {}
    n3_cnt = n2_cnt = 0
    try:
        with open(f"{OUTPUTS_PATH}/queries_sourced.json", "r", encoding="utf-8") as f:
            qs_data = json.load(f)
        intent_map = {item["query"]: item.get("intent", "informational") for item in qs_data}
        n3_cnt = sum(1 for item in qs_data if item.get("naturalness") == 3)
        n2_cnt = sum(1 for item in qs_data if item.get("naturalness") == 2)
    except Exception:
        pass
    counts["hc_queries_passed"] = n3_cnt
    counts["mc_queries_passed"] = n2_cnt

    # Now that we know exact query count, compute realistic ETA for Phase 8
    est_audit_sec = int(len(queries) * prior_q_sec + (5 if has_gemini_api else 35))
    _emit(7, "Query Generation", f"{len(queries)} queries kept (HC: {n3_cnt}, MC: {n2_cnt}; LC excluded)", 1, 1, eta_override=est_audit_sec)
    add_log(f"  {len(queries)} queries passed (HC={n3_cnt} + MC={n2_cnt}; LC excluded) -> Gemini Audit")

    # ── Phase 8: Gemini audit (3 silent simultaneous tabs or API) ─────────────
    _emit(8, "Gemini Audit", f"Initializing silent 3-tab Gemini session for {len(queries)} queries...", 0, len(queries), eta_override=est_audit_sec)
    add_log(f"  Running {len(queries)} queries silently in background (3 parallel passes)...")

    q_durations = []

    def _on_gemini_progress(done_q: int, total_q: int, detail_msg: str, q_elapsed_s: float = None):
        if q_elapsed_s is not None and q_elapsed_s > 0:
            q_durations.append(float(q_elapsed_s))
        # Warm Bayesian-smoothed pace: blends prior (weight 4) with recent actual query durations
        # so browser startup or 1 slow query never spikes ETA to 90m -> 60m.
        recent = q_durations[-10:]
        smoothed_sec = (4.0 * prior_q_sec + sum(recent)) / (4.0 + len(recent)) if recent else prior_q_sec
        remaining_eta = int((total_q - done_q) * smoothed_sec + 8)
        counts["queries_audited"] = done_q
        _emit(
            8,
            "Gemini Audit",
            f"Query {done_q}/{total_q} (background 3-pass) — pace ~{smoothed_sec:.1f}s/query",
            done_q,
            total_q,
            eta_override=remaining_eta,
        )
        add_log(f"  {detail_msg}")

    audit_records = run_audit(queries, brand_name, audit_competitors, progress_cb=_on_gemini_progress)
    if not audit_records:
        raise RuntimeError("Gemini audit returned no results.")
    add_log(f"  Audit complete: {len(audit_records)} queries audited")

    # ── Phase 9: Scoring & Analytics ──────────────────────────────────────────
    _emit(9, "Scoring & Analytics", "Calculating visibility scores, SOV & consistency...", 0, 1, eta_override=6)
    add_log("  Parsing results and calculating scores...")
    parsed = parse_results(audit_records, brand_name, audit_competitors, intent_map)
    scores = calculate_scores(parsed, brand_name, audit_competitors)
    first_brand = scores.get(brand_name, {})
    counts["queries_scored"] = first_brand.get("total_scored_queries", 0)
    counts["queries_dropped"] = first_brand.get("dropped_queries", 0)
    _emit(9, "Scoring & Analytics", f"Scored {counts['queries_scored']} queries ({counts['queries_dropped']} dropped)", 1, 1, eta_override=3)

    add_log(f"  Scored {counts['queries_scored']} queries | Dropped {counts['queries_dropped']}")
    for brand in [brand_name] + audit_competitors:
        s = scores.get(brand, {})
        add_log(f"  {brand}: {s.get('points',0)} pts | "
                f"{s.get('mention_rate',0):.1f}% | SOV {s.get('share_of_voice',0):.1f}%")

    meta = {
        "brand_name": brand_name,
        "brand_url": brand_url,
        "category": category,
        "industry": industry,
        "brand_summary": cat_data.get("brand_summary", ""),
        "competitors": audit_competitors,
        "audit_urls": audit_urls,
        "all_scrape_urls": {k: v for k, v in all_scrape_urls.items() if v},
        "keywords": keywords[:200],
        "queries_generated_for_audit": len(queries),
        "audit_query_target": 90,
        "audit_query_minimum": 60,
    }
    with open(f"{OUTPUTS_PATH}/meta.json", "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2, ensure_ascii=False)

    # ── Phase 10: Dashboard ───────────────────────────────────────────────────
    _emit(10, "Dashboard Generation", "Rendering interactive HTML visibility report...", 0, 1, eta_override=2)
    add_log("  Generating dashboard report...")
    generate_html_report()
    _emit(10, "Dashboard Generation", "Report saved & loaded in dashboard", 1, 1, eta_override=0)
    add_log("  Report saved to outputs/report.html")
