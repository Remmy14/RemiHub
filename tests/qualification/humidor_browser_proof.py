"""Independent, synthetic QA browser proof for populated Humidor desktop and mobile.

Requires an already enrolled, granted QA reviewer and representative synthetic
Humidor data. It never changes grants or calls providers directly.
"""
import asyncio
import json
import os
from pathlib import Path
from urllib.parse import urlparse

from playwright.async_api import async_playwright, expect


def required(name):
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(name + " is required")
    return value


def origin(value):
    parsed = urlparse(value)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
        raise RuntimeError("Invalid review origin")
    return parsed.scheme + "://" + parsed.netloc


async def main():
    base = required("QA_REVIEW_URL").rstrip("/")
    disposable = os.environ.get("QA_REVIEW_DISPOSABLE") == "1"
    parsed = urlparse(base)
    if disposable:
        if parsed.scheme != "http" or parsed.hostname != "127.0.0.1" or not parsed.port or not 18000 <= parsed.port <= 18999:
            raise RuntimeError("Disposable review must use isolated loopback")
        permitted = {origin(base), "http://127.0.0.1:9099"}
    else:
        if base != "https://qa.remillard.xyz":
            raise RuntimeError("Permanent review must use the QA portal")
        permitted = {origin(base), "https://identitytoolkit.googleapis.com", "https://securetoken.googleapis.com", "https://remihub-qa.firebaseapp.com"}
    allowed = {origin(v.strip()) for v in required("QA_REVIEW_ALLOWED_ORIGINS").split(",") if v.strip()}
    if origin(base) not in allowed or not allowed <= permitted:
        raise RuntimeError("Reviewer origins exceed isolated QA allowlist")
    evidence = Path(required("QA_REVIEW_EVIDENCE_DIR"))
    evidence.mkdir(parents=True, exist_ok=True)
    results = []
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"])
        for label, width, height in (("desktop", 1440, 1100), ("mobile", 390, 844)):
            page = await browser.new_page(viewport={"width": width, "height": height})
            blocked = []
            errors = []
            async def check_origin(route, request):
                if origin(request.url) not in allowed:
                    blocked.append(origin(request.url))
                    await route.abort("blockedbyclient")
                else:
                    await route.continue_()
            await page.route("**/*", check_origin)
            page.on("pageerror", lambda error: errors.append(str(error)))
            await page.goto(base, wait_until="networkidle")
            await page.get_by_label("Email").fill(required("QA_REVIEW_EMAIL"))
            await page.get_by_label("Password").fill(required("QA_REVIEW_PASSWORD"))
            await page.get_by_role("button", name="Sign in").click()
            await expect(page.get_by_role("heading", name="RemiHub Portal")).to_be_visible(timeout=15000)
            await page.goto(base + "/portal/humidor", wait_until="networkidle")
            await expect(page.get_by_role("heading", name="Humidor", exact=True)).to_be_visible()
            await expect(page.get_by_text("In stock")).to_be_visible()
            await page.get_by_role("button", name="Inventory").click()
            await expect(page.get_by_role("heading", name="Current placements")).to_be_visible()
            if await page.locator("article").count() < 1:
                raise RuntimeError("Humidor lacks populated inventory")
            await page.screenshot(path=str(evidence / ("humidor-" + label + "-inventory.png")), full_page=True)
            await page.get_by_role("button", name="Catalog").click()
            await page.get_by_label("Search catalog and providers").fill("Padron 1964")
            await page.get_by_role("button", name="Search", exact=True).click()
            await expect(page.get_by_text("The Cigar Shelf · CC BY 4.0 · QA simulation", exact=True)).to_be_visible()
            await expect(page.get_by_text("Elite Cigar Library · QA simulation", exact=True)).to_be_visible()
            await page.screenshot(path=str(evidence / ("humidor-" + label + "-catalog.png")), full_page=True)
            await page.get_by_label("Search catalog and providers").fill("provider failure")
            await page.get_by_role("button", name="Search", exact=True).click()
            await expect(page.get_by_text("Provider unavailable:", exact=False)).to_be_visible()
            await page.get_by_role("button", name="Experiences").click()
            if await page.locator("article").count() < 1:
                raise RuntimeError("Humidor lacks populated smoking experiences")
            await page.screenshot(path=str(evidence / ("humidor-" + label + "-experiences.png")), full_page=True)
            await page.get_by_role("button", name="History").click()
            await expect(page.get_by_role("heading", name="Inventory history")).to_be_visible()
            overflow = await page.evaluate("document.documentElement.scrollWidth > window.innerWidth + 2")
            if overflow:
                raise RuntimeError("Humidor overflows the " + label + " viewport")
            await page.screenshot(path=str(evidence / ("humidor-" + label + ".png")), full_page=True)
            results.append({"viewport": label, "width": width, "height": height, "blocked_origins": blocked, "page_errors": errors})
            await page.close()
        await browser.close()
    if any(r["blocked_origins"] or r["page_errors"] for r in results):
        raise RuntimeError("Humidor browser proof found blocked requests or page errors")
    (evidence / "humidor-report.json").write_text(json.dumps({"results": results}, indent=2) + "\n")


if __name__ == "__main__":
    asyncio.run(main())
