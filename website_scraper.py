import asyncio
import os
import re
import time
import urllib.request
from bs4 import BeautifulSoup
from crawl4ai import AsyncWebCrawler, BrowserConfig, CrawlerRunConfig, CacheMode
from playwright.sync_api import sync_playwright
from config import OUTPUTS_PATH, CHROME_PROFILE_PATH

_UI_NOISE_RE = re.compile(
    r"(colorblack|colorwhite|cyanopacity|captions settings|opens captions|"
    r"backwardskip|picturefullscreen|caps resetdone|compatible source media)",
    re.IGNORECASE,
)

def _clean_html_text(html_or_md: str) -> str:
    if not html_or_md:
        return ""
    if "<" in html_or_md and ">" in html_or_md:
        soup = BeautifulSoup(html_or_md, "html.parser")
        for tag in soup(["script", "style", "noscript", "svg", "video", "audio"]):
            tag.decompose()
        raw = soup.get_text(separator="\n")
    else:
        raw = html_or_md
    lines = [
        re.sub(r"\s+", " ", ln).strip()
        for ln in raw.splitlines()
        if len(ln.strip()) >= 3 and not _UI_NOISE_RE.search(ln)
    ]
    return "\n".join(lines)

async def _scrape_async(url: str) -> str:
    browser_cfg = BrowserConfig(
        browser_type="chromium", headless=True, java_script_enabled=True)
    run_cfg = CrawlerRunConfig(
        cache_mode=CacheMode.BYPASS, wait_until="domcontentloaded",
        page_timeout=25000, delay_before_return_html=1.5)
    try:
        async with AsyncWebCrawler(config=browser_cfg) as crawler:
            result = await crawler.arun(url=url, config=run_cfg)
        if result.success:
            raw_html = getattr(result, "html", "") or ""
            cleaned = _clean_html_text(raw_html) if raw_html else _clean_html_text(result.markdown or "")
            if len(cleaned) > 200:
                return cleaned
    except Exception as e:
        print(f"  Crawl4AI failed: {e}")
    return ""

def _http_fallback(url: str) -> str:
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            html = resp.read().decode("utf-8", errors="ignore")
        return _clean_html_text(html)
    except Exception:
        return ""

def _playwright_fallback(url: str) -> str:
    p = browser = None
    try:
        p       = sync_playwright().start()
        browser = p.chromium.launch_persistent_context(
            user_data_dir=CHROME_PROFILE_PATH,
            headless=True,
            args=["--headless=new", "--no-sandbox", "--disable-blink-features=AutomationControlled"])
        page = browser.new_page()
        page.goto(url, timeout=25000, wait_until="domcontentloaded")
        time.sleep(2.5)
        return _clean_html_text(page.content())
    except Exception as e:
        print(f"  Playwright fallback failed: {e}")
        return ""
    finally:
        if browser: browser.close()
        if p:       p.stop()

def scrape(url: str, company_name: str) -> str:
    print(f"  Scraping {company_name} ({url})...")
    text = asyncio.run(_scrape_async(url))
    if len(text) < 400:
        text = _http_fallback(url)
    if len(text) < 400:
        print(f"  Low content — trying Playwright fallback...")
        text = _playwright_fallback(url)
    print(f"  Got {len(text)} characters for {company_name}")
    os.makedirs(OUTPUTS_PATH, exist_ok=True)
    safe = "".join(c if c.isalnum() else "_" for c in company_name).lower()
    with open(f"{OUTPUTS_PATH}/{safe}_scraped.txt", "w", encoding="utf-8") as f:
        f.write(text)
    return text
