import json
import os
import re
import time
from playwright.sync_api import sync_playwright
from config import CHROME_PROFILE_PATH, OUTPUTS_PATH


def _wait_gemini_ready(page, timeout_s: float = 20.0):
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            box = page.locator("div[contenteditable='true']").first
            if box.is_visible():
                return True
        except Exception:
            pass
        time.sleep(0.5)
    return False


def _start_three_tabs():
    """Launch persistent Chromium silently in background and open 3 Gemini tabs."""
    p = sync_playwright().start()
    browser = p.chromium.launch_persistent_context(
        user_data_dir=CHROME_PROFILE_PATH,
        headless=True,
        args=["--headless=new", "--no-sandbox", "--disable-blink-features=AutomationControlled"],
    )
    pages = []
    # Reuse initial page if present, then open 2 more tabs
    existing = browser.pages
    first_page = existing[0] if existing else browser.new_page()
    pages.append(first_page)
    pages.append(browser.new_page())
    pages.append(browser.new_page())

    for idx, page in enumerate(pages, 1):
        for attempt in range(3):
            try:
                print(f"  Connecting Tab {idx}/3 to Gemini (attempt {attempt+1}/3)...")
                page.goto("https://gemini.google.com/app", timeout=30000, wait_until="domcontentloaded")
                if _wait_gemini_ready(page, timeout_s=15.0):
                    break
            except Exception as e:
                print(f"  Tab {idx} connection failed: {e}")
                if attempt < 2:
                    time.sleep(4)
                else:
                    raise RuntimeError(f"Cannot reach Gemini on Tab {idx}.")
    print("  All 3 Gemini tabs connected")
    return p, browser, pages


def _reset_tab(page):
    for _ in range(2):
        try:
            page.goto("https://gemini.google.com/app", timeout=20000, wait_until="domcontentloaded")
            if _wait_gemini_ready(page, timeout_s=12.0):
                return True
        except Exception:
            time.sleep(2)
    return False


def _submit_on_tab(page, prompt: str) -> int:
    """Type and submit prompt on a single tab. Returns baseline message-content count."""
    try:
        before_count = len(page.locator("message-content").all())
        box = page.locator("div[contenteditable='true']").first
        box.click(timeout=5000)
        box.fill("")
        box.fill(prompt)
        time.sleep(0.2)
        page.keyboard.press("Enter")
        # Fallback click Send button if Enter did not trigger submission
        time.sleep(0.6)
        try:
            current_text = box.inner_text().strip()
            if current_text:
                send_btn = page.locator(
                    "button[aria-label*='Send'], button[aria-label*='send'], button[data-testid='send-button']"
                ).first
                if send_btn.is_visible():
                    send_btn.click()
        except Exception:
            pass
        return before_count
    except Exception as e:
        print(f"    Tab submit error: {e}")
        return -1


def _read_tab_text(page, before_count: int) -> str:
    try:
        responses = page.locator("message-content").all()
        if before_count >= 0 and len(responses) <= before_count:
            return ""
        return responses[-1].inner_text().strip() if responses else ""
    except Exception:
        return ""


def _ask_query_simultaneous(pages: list, query: str, max_wait_s: float = 24.0) -> list:
    """Send the exact same prompt across 3 Gemini tabs simultaneously, poll until
    all 3 responses stabilize, and retry once on any tab that returned empty."""
    prompt = (
        f"{query} "
        f"— list only the brand names that are relevant, "
        f"comma separated. No ranking. No explanation."
    )

    # Reset all 3 tabs to fresh chats
    for page in pages:
        _reset_tab(page)

    # Submit across all 3 tabs with tiny stagger
    baselines = []
    for page in pages:
        baselines.append(_submit_on_tab(page, prompt))
        time.sleep(0.35)

    # Poll all 3 tabs concurrently until answers appear and stabilize
    results = ["", "", ""]
    last_texts = ["", "", ""]
    stable_ticks = [0, 0, 0]
    deadline = time.time() + max_wait_s
    time.sleep(2.5)

    while time.time() < deadline:
        all_done = True
        for i, page in enumerate(pages):
            if stable_ticks[i] >= 3 and results[i]:
                continue
            txt = _read_tab_text(page, baselines[i])
            if txt:
                if txt == last_texts[i]:
                    stable_ticks[i] += 1
                else:
                    last_texts[i] = txt
                    stable_ticks[i] = 0
                results[i] = txt
            if not results[i] or stable_ticks[i] < 3:
                all_done = False
        if all_done:
            break
        time.sleep(0.6)

    # One quick retry for any tab that still returned empty
    for i, page in enumerate(pages):
        if not results[i]:
            _reset_tab(page)
            b = _submit_on_tab(page, prompt)
            retry_end = time.time() + 14.0
            while time.time() < retry_end:
                txt = _read_tab_text(page, b)
                if txt and len(txt) > 2:
                    time.sleep(1.2)
                    results[i] = _read_tab_text(page, b) or txt
                    break
                time.sleep(0.6)

    return results


def _parse_brands(response: str, known_brands: list) -> dict:
    text = re.sub(r"\*+", "", response)
    text = re.sub(r"^\d+[\.\)]\s*", "", text, flags=re.MULTILINE)
    text = text.replace("\n", ",")
    parts = [p.strip() for p in text.split(",") if p.strip()]

    noise = {
        "the", "and", "for", "with", "from", "india", "best", "good", "top",
        "also", "some", "most", "other", "others", "brand", "company",
        "option", "insurance", "plan", "products", "services", "life",
    }

    known_present = []
    others_present = []
    seen = set()

    for part in parts:
        if not part or len(part) < 2:
            continue
        part_lower = part.lower()
        matched = None
        for brand in known_brands:
            b_lower = brand.lower()
            core = [w for w in b_lower.split() if len(w) > 3]
            if b_lower in part_lower:
                matched = brand
                break
            if core and all(w in part_lower for w in core[:2]):
                matched = brand
                break
            if core and core[0] in part_lower:
                matched = brand
                break

        if matched and matched not in seen:
            seen.add(matched)
            known_present.append(matched)
        elif not matched:
            cap = re.search(r"\b([A-Z][a-zA-Z]+(?:\s[A-Z][a-zA-Z]+)*)\b", part)
            if cap:
                name = cap.group(1).strip()
                if name.lower() not in noise and len(name) > 2 and name not in seen:
                    seen.add(name)
                    others_present.append(name)

    return {"known": known_present, "others": others_present}


def _sessions_appeared(brand: str, s1p: dict, s2p: dict, s3p: dict) -> int:
    return sum(1 for s in [s1p, s2p, s3p] if brand in s["known"])


def _query_consistency(s1p: dict, s2p: dict, s3p: dict, raws: list) -> str:
    non_empty = sum(1 for r in raws if (r or "").strip())
    if non_empty < 2:
        return "DROP"
    s1 = set(s1p["known"])
    s2 = set(s2p["known"])
    s3 = set(s3p["known"])
    if not (s1 or s2 or s3):
        return "DROP"
    if s1 == s2 == s3:
        return "HC"
    if s1 == s2 or s1 == s3 or s2 == s3:
        return "MC"
    return "DROP"


def run_audit(queries: list, brand_name: str, competitors: list,
              progress_cb=None) -> list:
    """Run all queries simultaneously across 3 silent background Gemini tabs (or official
    Gemini/Groq API on cloud servers) and emit per-query timing via
    progress_cb(done, total, detail_msg, query_elapsed_s)."""
    gemini_api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if gemini_api_key:
        print(f"\n[Phase 9] Gemini API audit — {len(queries)} queries x 3 passes (headless API)")
        return _run_audit_api(queries, brand_name, competitors, gemini_api_key, progress_cb)

    is_cloud = bool(os.getenv("HEADLESS_SERVER") or os.getenv("PORT"))
    if is_cloud:
        groq_key = os.getenv("GROQ_API_KEY", "").strip()
        if not groq_key:
            raise RuntimeError("Set GEMINI_API_KEY (or GROQ_API_KEY) in cloud environment variables.")
        print(f"\n[Phase 9] Cloud mode (no GEMINI_API_KEY) — using Groq API 3x pass fallback")
        return _run_audit_groq_api(queries, brand_name, competitors, groq_key, progress_cb)

    print(f"\n[Phase 9] Gemini audit — {len(queries)} queries x 3 silent background tabs")
    known_brands = [brand_name] + competitors
    final = []

    p, browser, pages = _start_three_tabs()
    try:
        total = len(queries)
        for qi, query in enumerate(queries, 1):
            q_t0 = time.perf_counter()
            raw_list = _ask_query_simultaneous(pages, query)
            q_elapsed = max(1.0, time.perf_counter() - q_t0)

            parsed_list = [_parse_brands(raw, known_brands) for raw in raw_list]
            s1p, s2p, s3p = parsed_list[0], parsed_list[1], parsed_list[2]
            consistency = _query_consistency(s1p, s2p, s3p, raw_list)
            brand_sessions = {b: _sessions_appeared(b, s1p, s2p, s3p) for b in known_brands}

            all_others = {}
            for sp in parsed_list:
                for name in sp["others"]:
                    all_others[name] = all_others.get(name, 0) + 1

            final.append({
                "query": query,
                "consistency": consistency,
                "session1_brands": s1p["known"] + s1p["others"],
                "session2_brands": s2p["known"] + s2p["others"],
                "session3_brands": s3p["known"] + s3p["others"],
                "session1_raw": raw_list[0][:300],
                "session2_raw": raw_list[1][:300],
                "session3_raw": raw_list[2][:300],
                "brand_sessions": brand_sessions,
                "others": all_others,
            })

            tab_flags = " ".join(f"T{i+1}:{'OK' if raw_list[i].strip() else 'EMPTY'}" for i in range(3))
            msg = f"[{qi:02d}/{total}] {consistency} ({tab_flags}) | {query[:45]}"
            print(f"  {msg}")
            if progress_cb:
                progress_cb(qi, total, msg, q_elapsed)
    finally:
        try:
            browser.close()
        except Exception:
            pass
        try:
            p.stop()
        except Exception:
            pass

    os.makedirs(OUTPUTS_PATH, exist_ok=True)
    with open(f"{OUTPUTS_PATH}/audit_raw.json", "w", encoding="utf-8") as f:
        json.dump(final, f, indent=2, ensure_ascii=False)
    hc = sum(1 for r in final if r["consistency"] == "HC")
    mc = sum(1 for r in final if r["consistency"] == "MC")
    drop = sum(1 for r in final if r["consistency"] == "DROP")
    print(f"\n  HC: {hc} | MC: {mc} | Dropped: {drop}")
    return final


def _run_audit_api(queries: list, brand_name: str, competitors: list,
                   api_key: str, progress_cb=None) -> list:
    """Cloud-safe Gemini API execution (3 passes per query, zero browser windows)."""
    from concurrent.futures import ThreadPoolExecutor
    from google import genai

    client = genai.Client(api_key=api_key)
    model_name = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    known_brands = [brand_name] + competitors
    final = []
    total = len(queries)

    def _one_call(q_text: str) -> str:
        prompt = (
            f"{q_text} "
            f"— list only the brand names that are relevant, "
            f"comma separated. No ranking. No explanation."
        )
        try:
            resp = client.models.generate_content(model=model_name, contents=prompt)
            return (getattr(resp, "text", "") or "").strip()
        except Exception:
            return ""

    for qi, query in enumerate(queries, 1):
        q_t0 = time.perf_counter()
        with ThreadPoolExecutor(max_workers=3) as ex:
            raw_list = list(ex.map(lambda _: _one_call(query), range(3)))
        q_elapsed = max(0.5, time.perf_counter() - q_t0)

        parsed_list = [_parse_brands(raw, known_brands) for raw in raw_list]
        s1p, s2p, s3p = parsed_list[0], parsed_list[1], parsed_list[2]
        consistency = _query_consistency(s1p, s2p, s3p, raw_list)
        brand_sessions = {b: _sessions_appeared(b, s1p, s2p, s3p) for b in known_brands}
        all_others = {}
        for sp in parsed_list:
            for name in sp["others"]:
                all_others[name] = all_others.get(name, 0) + 1

        final.append({
            "query": query,
            "consistency": consistency,
            "session1_brands": s1p["known"] + s1p["others"],
            "session2_brands": s2p["known"] + s2p["others"],
            "session3_brands": s3p["known"] + s3p["others"],
            "session1_raw": raw_list[0][:300],
            "session2_raw": raw_list[1][:300],
            "session3_raw": raw_list[2][:300],
            "brand_sessions": brand_sessions,
            "others": all_others,
        })
        msg = f"[{qi:02d}/{total}] {consistency} (API 3x) | {query[:45]}"
        print(f"  {msg}")
        if progress_cb:
            progress_cb(qi, total, msg, q_elapsed)

    os.makedirs(OUTPUTS_PATH, exist_ok=True)
    with open(f"{OUTPUTS_PATH}/audit_raw.json", "w", encoding="utf-8") as f:
        json.dump(final, f, indent=2, ensure_ascii=False)
    return final


def _run_audit_groq_api(queries: list, brand_name: str, competitors: list,
                        api_key: str, progress_cb=None) -> list:
    """Cloud-safe Groq API fallback when GEMINI_API_KEY is not configured on a server."""
    from concurrent.futures import ThreadPoolExecutor
    from groq import Groq
    from config import GROQ_MODEL

    client = Groq(api_key=api_key)
    known_brands = [brand_name] + competitors
    final = []
    total = len(queries)

    def _one_call(q_text: str) -> str:
        prompt = (
            f"{q_text} "
            f"— list only the brand names that are relevant, "
            f"comma separated. No ranking. No explanation."
        )
        try:
            resp = client.chat.completions.create(
                model=GROQ_MODEL,
                messages=[{"role": "user", "content": prompt}],
                max_tokens=300,
                temperature=0.7,
            )
            return (resp.choices[0].message.content or "").strip()
        except Exception:
            return ""

    for qi, query in enumerate(queries, 1):
        q_t0 = time.perf_counter()
        with ThreadPoolExecutor(max_workers=3) as ex:
            raw_list = list(ex.map(lambda _: _one_call(query), range(3)))
        q_elapsed = max(0.5, time.perf_counter() - q_t0)

        parsed_list = [_parse_brands(raw, known_brands) for raw in raw_list]
        s1p, s2p, s3p = parsed_list[0], parsed_list[1], parsed_list[2]
        consistency = _query_consistency(s1p, s2p, s3p, raw_list)
        brand_sessions = {b: _sessions_appeared(b, s1p, s2p, s3p) for b in known_brands}
        all_others = {}
        for sp in parsed_list:
            for name in sp["others"]:
                all_others[name] = all_others.get(name, 0) + 1

        final.append({
            "query": query,
            "consistency": consistency,
            "session1_brands": s1p["known"] + s1p["others"],
            "session2_brands": s2p["known"] + s2p["others"],
            "session3_brands": s3p["known"] + s3p["others"],
            "session1_raw": raw_list[0][:300],
            "session2_raw": raw_list[1][:300],
            "session3_raw": raw_list[2][:300],
            "brand_sessions": brand_sessions,
            "others": all_others,
        })
        msg = f"[{qi:02d}/{total}] {consistency} (Cloud API 3x) | {query[:45]}"
        print(f"  {msg}")
        if progress_cb:
            progress_cb(qi, total, msg, q_elapsed)

    os.makedirs(OUTPUTS_PATH, exist_ok=True)
    with open(f"{OUTPUTS_PATH}/audit_raw.json", "w", encoding="utf-8") as f:
        json.dump(final, f, indent=2, ensure_ascii=False)
    return final
