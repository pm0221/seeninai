import json
import os
import re
import time
from playwright.sync_api import sync_playwright
from config import CHROME_PROFILE_PATH, GROQ_API_KEY, GROQ_MODEL


def _open_gemini():
    """Open one silent background Gemini browser session for keyword ranking."""
    p = sync_playwright().start()
    browser = p.chromium.launch_persistent_context(
        user_data_dir=CHROME_PROFILE_PATH,
        headless=True,
        args=["--headless=new", "--no-sandbox", "--disable-blink-features=AutomationControlled"],
    )
    page = browser.new_page()
    for attempt in range(3):
        try:
            print(f"  Connecting to Gemini silently (attempt {attempt+1}/3)...")
            page.goto("https://gemini.google.com/app", timeout=30000, wait_until="domcontentloaded")
            time.sleep(5)
            return p, browser, page
        except Exception as e:
            print(f"  Connection failed: {e}")
            if attempt < 2:
                time.sleep(5)
            else:
                raise RuntimeError("Cannot reach Gemini for keyword ranking.")


def _ask_gemini(page, prompt: str, wait_seconds: int = 18) -> str:
    try:
        box = page.locator("div[contenteditable='true']").first
        box.click()
        box.fill("")
        box.fill(prompt)
        page.keyboard.press("Enter")
        time.sleep(wait_seconds)
        responses = page.locator("message-content").all()
        return responses[-1].inner_text() if responses else ""
    except Exception as e:
        print(f"  Gemini interaction error: {e}")
        return ""


def _build_prompt(keywords: list, brand_name: str, category: str) -> str:
    numbered = "\n".join(f"{i+1}. {kw}" for i, kw in enumerate(keywords))
    return f"""Here is a list of keywords:

{numbered}

Can you rank these keywords in descending order of their relation with the category: {category}

Return only the ranked numbered list. Nothing else."""


def _parse_ranked_response(response: str, original_keywords: list) -> list:
    if not response:
        return original_keywords
    ranked = []
    seen = set()
    for line in response.split("\n"):
        line = line.strip()
        if not line:
            continue
        cleaned = re.sub(r"^[\d]+[\.\)]\s*", "", line)
        cleaned = re.sub(r"^[-•*]\s*", "", cleaned).strip()
        cleaned = re.sub(r"\*+", "", cleaned).strip()
        if not cleaned or len(cleaned) < 2:
            continue
        matched = None
        cleaned_lower = cleaned.lower()
        for kw in original_keywords:
            if kw.lower() == cleaned_lower and kw not in seen:
                matched = kw
                break
        if not matched:
            for kw in original_keywords:
                kw_lower = kw.lower()
                if (cleaned_lower in kw_lower or kw_lower in cleaned_lower) and kw not in seen:
                    matched = kw
                    break
        if matched:
            ranked.append(matched)
            seen.add(matched)
    for kw in original_keywords:
        if kw not in seen:
            ranked.append(kw)
            seen.add(kw)
    return ranked


def _rank_via_api(keywords: list, category: str) -> list:
    """Fast silent keyword ranking via Gemini API or Groq API."""
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    prompt = (
        f"Rank these keywords in descending order of their relevance to the category '{category}'. "
        f"Drop obvious CSS/navigation/UI noise if any.\n"
        f"Keywords: {json.dumps(keywords[:200])}\n"
        f'Return ONLY valid JSON: {{"ranked": ["kw1", "kw2", ...]}}'
    )
    if gemini_key:
        try:
            from google import genai
            client = genai.Client(api_key=gemini_key)
            resp = client.models.generate_content(
                model=os.getenv("GEMINI_MODEL", "gemini-2.5-flash"), contents=prompt
            )
            raw = getattr(resp, "text", "") or "{}"
            s, e = raw.find("{"), raw.rfind("}") + 1
            data = json.loads(raw[s:e]) if s != -1 and e > s else {}
            ranked = [k for k in data.get("ranked", []) if isinstance(k, str)]
            if ranked:
                return ranked
        except Exception as e:
            print(f"  Gemini API ranking fallback: {e}")

    if GROQ_API_KEY:
        try:
            from groq import Groq
            client = Groq(api_key=GROQ_API_KEY)
            resp = client.chat.completions.create(
                model=GROQ_MODEL,
                messages=[{"role": "user", "content": prompt}],
                response_format={"type": "json_object"},
                max_tokens=1800,
            )
            data = json.loads(resp.choices[0].message.content)
            ranked = [k for k in data.get("ranked", []) if isinstance(k, str)]
            if ranked:
                return ranked
        except Exception as e:
            print(f"  Groq API ranking fallback: {e}")
    return []


def rank_keywords(keywords: list, brand_name: str, category: str) -> list:
    """Rank keywords by category relevance (silently via API or headless Gemini)
    and keep the top 65% most relevant keywords."""
    if not keywords:
        return keywords

    print(f"\n[Phase 3.5] Keyword ranking (silent mode) — {len(keywords)} keywords...")
    ranked_raw = _rank_via_api(keywords, category)
    if ranked_raw:
        orig_map = {k.lower(): k for k in keywords}
        ranked_all = []
        seen = set()
        for rk in ranked_raw:
            k_low = rk.lower().strip()
            if k_low in orig_map and k_low not in seen:
                seen.add(k_low)
                ranked_all.append(orig_map[k_low])
        for k in keywords:
            if k.lower() not in seen:
                seen.add(k.lower())
                ranked_all.append(k)
    else:
        prompt = _build_prompt(keywords, brand_name, category)
        p = browser = page = None
        response = ""
        try:
            p, browser, page = _open_gemini()
            response = _ask_gemini(page, prompt, wait_seconds=18)
        except Exception as e:
            print(f"  Gemini ranking error: {e}")
            return keywords[:max(10, int(len(keywords) * 0.65))]
        finally:
            if browser:
                browser.close()
            if p:
                p.stop()
        ranked_all = _parse_ranked_response(response, keywords) if response else keywords

    # Keep top 65% (within 60-70% target)
    keep_n = max(10, int(len(ranked_all) * 0.65))
    final = ranked_all[:keep_n]
    print(f"  Original: {len(keywords)} | Ranked: {len(ranked_all)} | Top 65% kept: {len(final)}")
    return final
