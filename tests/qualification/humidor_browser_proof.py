"""Independent authenticated Humidor proof for populated and empty synthetic accounts.

Run only in isolated QA with already enrolled, Humidor-granted reviewers. This
script never creates accounts, changes grants, or calls providers directly.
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


async def login(page, base, email, password):
    await page.goto(base, wait_until="networkidle")
    await page.get_by_label("Email").fill(email)
    await page.get_by_label("Password").fill(password)
    await page.get_by_role("button", name="Sign in").click()
    await expect(page.get_by_role("heading", name="RemiHub Portal")).to_be_visible(timeout=15000)
    await page.goto(base + "/portal/humidor", wait_until="networkidle")
    await expect(page.get_by_role("heading", name="Humidor", exact=True, level=1)).to_be_visible()


async def no_overflow(page, label):
    if await page.evaluate("document.documentElement.scrollWidth > window.innerWidth + 2"):
        raise RuntimeError("Humidor overflows " + label)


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
    identities = (("populated", required("QA_REVIEW_EMAIL"), required("QA_REVIEW_PASSWORD")),
                  ("empty", required("QA_REVIEW_EMPTY_EMAIL"), required("QA_REVIEW_EMPTY_PASSWORD")))
    evidence = Path(required("QA_REVIEW_EVIDENCE_DIR"))
    evidence.mkdir(parents=True, exist_ok=True)
    results = []
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"])
        for identity, email, password in identities:
            for label, width, height in (("desktop", 1440, 1100), ("mobile", 390, 844), ("small-mobile", 360, 844)):
                page = await browser.new_page(viewport={"width": width, "height": height})
                blocked, errors = [], []

                async def check_origin(route, request):
                    if origin(request.url) not in allowed:
                        blocked.append(origin(request.url))
                        await route.abort("blockedbyclient")
                    else:
                        await route.continue_()

                await page.route("**/*", check_origin)
                page.on("pageerror", lambda error: errors.append(str(error)))
                await login(page, base, email, password)
                for name in ("Dashboard", "Inventory", "Catalog", "Experiences", "History"):
                    await expect(page.get_by_role("button", name=name, exact=True)).to_be_visible()
                for name in ("In stock", "Smoked", "By humidor", "Highest rated"):
                    await expect(page.get_by_role("heading", name=name, exact=True, level=2)).to_be_visible()
                await no_overflow(page, label)
                await page.screenshot(path=str(evidence / f"humidor-{identity}-{label}-dashboard.png"), full_page=True)
                await page.get_by_role("button", name="Inventory", exact=True).click()
                await expect(page.get_by_role("heading", name="Current placements", level=2)).to_be_visible()
                if identity == "populated":
                    item = page.locator(".hum-stock-grid article").first
                    await expect(item).to_be_visible()
                    facts = item.locator("div.hum-placement-facts > p")
                    assert await facts.count() >= 2
                    visible_facts = " ".join(await facts.all_inner_texts())
                    for word in ("remaining", "Acquired", "Age", "Rest"):
                        assert word in visible_facts, word
                    action = item.get_by_role("button", name="Log smoke").first
                    box = await action.bounding_box()
                    assert box and box["y"] + box["height"] <= height, "First stock action below fold"
                    await action.click()
                    await expect(page.get_by_role("heading", name="Log a smoke", level=2)).to_be_visible()
                    await page.get_by_role("button", name="Close").click()
                else:
                    await expect(page.get_by_text("Your collection starts here")).to_be_visible()
                    await page.get_by_role("button", name="Add to collection").first.click()
                    await expect(page.get_by_role("heading", name="Add acquisition", level=2)).to_be_visible()
                    await page.get_by_role("button", name="Close").click()
                await no_overflow(page, label)
                await page.screenshot(path=str(evidence / f"humidor-{identity}-{label}-inventory.png"), full_page=True)
                await page.get_by_role("button", name="Catalog", exact=True).click()
                await expect(page.get_by_role("heading", name="Saved variants", level=2)).to_be_visible()
                if identity == "populated":
                    await page.get_by_label("Search catalog and providers").fill("Padron 1964")
                    await page.get_by_role("button", name="Search", exact=True).click()
                    await expect(page.get_by_text("The Cigar Shelf · CC BY 4.0 · QA simulation", exact=True)).to_be_visible()
                    await expect(page.get_by_text("Elite Cigar Library · QA simulation", exact=True)).to_be_visible()
                    provider = page.get_by_role("heading", name="Provider matches", level=2)
                    assert (await provider.bounding_box())["y"] < height, "Provider results below fold"
                    await page.get_by_label("Search catalog and providers").fill("provider failure")
                    await page.get_by_role("button", name="Search", exact=True).click()
                    await expect(page.get_by_text("Provider unavailable:", exact=False)).to_be_visible()
                    assert await page.get_by_role("button", name="Create manually", exact=True).count() == 1
                await no_overflow(page, label)
                await page.screenshot(path=str(evidence / f"humidor-{identity}-{label}-catalog.png"), full_page=True)
                await page.get_by_role("button", name="Experiences", exact=True).click()
                await expect(page.get_by_role("heading", name="Smoking experiences", level=2)).to_be_visible()
                if identity == "populated":
                    journal = page.locator(".hum-journal-grid article").first
                    await expect(journal).to_be_visible()
                    assert "/10" in await journal.inner_text()
                    assert "aged" in await journal.inner_text()
                else:
                    await expect(page.get_by_text("No experiences yet")).to_be_visible()
                await no_overflow(page, label)
                await page.screenshot(path=str(evidence / f"humidor-{identity}-{label}-experiences.png"), full_page=True)
                await page.get_by_role("button", name="History", exact=True).click()
                history = page.locator("section.hum-history")
                await expect(history.get_by_role("heading", name="Inventory history", level=2)).to_be_visible()
                assert await history.count() == 1
                if identity == "populated":
                    rows = history.locator(":scope > p")
                    assert await rows.count() > 0
                    assert any(" · add " in value for value in await rows.all_inner_texts())
                    assert any(" · smoke " in value for value in await rows.all_inner_texts())
                else:
                    await expect(page.get_by_text("No history yet")).to_be_visible()
                await no_overflow(page, label)
                await page.screenshot(path=str(evidence / f"humidor-{identity}-{label}-history.png"), full_page=True)
                results.append({"identity": identity, "viewport": label, "width": width, "height": height, "blocked_origins": blocked, "page_errors": errors})
                await page.close()
        await browser.close()
    if any(r["blocked_origins"] or r["page_errors"] for r in results):
        raise RuntimeError("Humidor browser proof found blocked requests or page errors")
    (evidence / "humidor-report.json").write_text(json.dumps({"results": results}, indent=2) + "\n")


if __name__ == "__main__":
    asyncio.run(main())
