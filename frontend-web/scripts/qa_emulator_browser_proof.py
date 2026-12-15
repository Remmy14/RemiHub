from __future__ import annotations

import asyncio
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse
from uuid import uuid4

from playwright.async_api import async_playwright, expect


def required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"{name} must be configured for interactive QA review")
    return value


def origin(url: str) -> str:
    parsed = urlparse(url)
    if (parsed.scheme not in {"http", "https"} or not parsed.hostname
            or parsed.username or parsed.password or parsed.fragment):
        raise RuntimeError("QA review URL must be an absolute HTTP(S) origin")
    return f"{parsed.scheme}://{parsed.netloc}"


STAGE = "configuration"
HTTP_FAILURES = []


async def main() -> None:
    global STAGE
    base_url = required("QA_REVIEW_URL").rstrip("/")
    email = required("QA_REVIEW_EMAIL")
    password = required("QA_REVIEW_PASSWORD")
    allowed_origins = {
        origin(value.strip())
        for value in required("QA_REVIEW_ALLOWED_ORIGINS").split(",")
        if value.strip()
    }
    disposable = os.environ.get("QA_REVIEW_DISPOSABLE") == "1"
    if disposable:
        parsed = urlparse(base_url)
        permitted = (parsed.scheme == "http" and parsed.hostname == "127.0.0.1"
                     and parsed.port is not None and 18000 <= parsed.port <= 18999)
        safe_origins = {origin(base_url), "http://127.0.0.1:9099"}
    else:
        permitted = base_url == "https://qa.remillard.xyz"
        safe_origins = {"https://qa.remillard.xyz", "https://identitytoolkit.googleapis.com",
                        "https://securetoken.googleapis.com", "https://remihub-qa.firebaseapp.com"}
    if not permitted or origin(base_url) not in allowed_origins or not allowed_origins <= safe_origins:
        raise RuntimeError("QA review origins must match the dedicated QA environment")

    width = int(os.environ.get("QA_REVIEW_VIEWPORT_WIDTH", "1440"))
    height = int(os.environ.get("QA_REVIEW_VIEWPORT_HEIGHT", "1100"))
    if not (320 <= width <= 3840 and 480 <= height <= 2160):
        raise RuntimeError("QA reviewer viewport is outside supported bounds")
    screenshot = Path(required("QA_REVIEW_SCREENSHOT")).expanduser()
    screenshot.parent.mkdir(parents=True, exist_ok=True)

    suffix = uuid4().hex[:10]
    record_name = f"{os.environ.get('QA_REVIEW_RECORD_LABEL', 'QA reviewer proof')} {suffix}"
    seen_requests: list[str] = []
    failed_requests: list[dict[str, str | None]] = []
    blocked_origins: list[str] = []
    console_errors: list[str] = []
    page_errors: list[str] = []

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"])
        page = await browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=1)
        page.on("request", lambda request: seen_requests.append(request.url))
        def record_status(response):
            if response.status >= 400:
                parsed = urlparse(response.url)
                HTTP_FAILURES.append({"origin": origin(response.url), "path": parsed.path[:160], "status": response.status})
        page.on("response", record_status)

        async def enforce_origin_allowlist(route, request):
            request_origin = origin(request.url)
            if request_origin not in allowed_origins:
                blocked_origins.append(request_origin)
                await route.abort("blockedbyclient")
                return
            await route.continue_()

        await page.route("**/*", enforce_origin_allowlist)
        page.on("requestfailed", lambda request: failed_requests.append(
            {"url": request.url, "failure": request.failure}
        ))
        page.on("console", lambda message: console_errors.append(message.text) if message.type == "error" else None)
        page.on("pageerror", lambda error: page_errors.append(str(error)))

        STAGE = "open_portal"
        await page.goto(base_url, wait_until="networkidle")
        await expect(page.get_by_role("heading", name="Sign in")).to_be_visible()
        STAGE = "sign_in"
        await page.get_by_label("Email").fill(email)
        await page.get_by_label("Password").fill(password)
        await page.get_by_role("button", name="Sign in").click()
        await expect(page.get_by_role("heading", name="Remillard Family Hub")).to_be_visible(timeout=15000)
        await expect(page.get_by_role("heading", name="Sign in")).to_have_count(0, timeout=10000)

        STAGE = "navigate_fitness"
        await page.get_by_role("link", name=re.compile("Fitness")).first.click()
        await expect(page.get_by_role("heading", name="Fitness").first).to_be_visible(timeout=10000)
        await page.get_by_role("link", name="Workout Templates").click()
        await expect(page.get_by_role("heading", name="Workout Templates")).to_be_visible(timeout=10000)
        STAGE = "create_record"
        await page.get_by_label("Name", exact=True).fill(record_name)
        await page.get_by_label("Planned distance", exact=True).fill("2.5")
        await page.get_by_label("Notes", exact=True).fill("Synthetic isolated interactive-review record.")
        await page.get_by_role("button", name="Create Template").click()
        await expect(page.get_by_role("heading", name=record_name)).to_be_visible(timeout=10000)
        STAGE = "verify_persistence"
        await page.reload(wait_until="networkidle")
        await expect(page.get_by_role("heading", name=record_name)).to_be_visible(timeout=10000)
        STAGE = "capture_screenshot"
        await page.screenshot(path=str(screenshot), full_page=True)

        STAGE = "check_diagnostics"
        observed_origins = sorted({origin(url) for url in seen_requests})
        unexpected = sorted(set(observed_origins) - allowed_origins)
        blocked = sorted(set(blocked_origins))
        if unexpected or blocked:
            raise RuntimeError(f"Browser accessed origins outside the allowlist: {unexpected}")
        if HTTP_FAILURES or failed_requests or console_errors or page_errors:
            raise RuntimeError(json.dumps({
                "http_failures": HTTP_FAILURES,
                "failed_requests": failed_requests,
                "console_errors": console_errors,
                "page_errors": page_errors,
            }, sort_keys=True))
        result = {
            "result": "passed",
            "reviewed_at": datetime.now(timezone.utc).isoformat(),
            "url": page.url,
            "record": record_name,
            "record_persisted_after_refresh": True,
            "viewport": {"width": width, "height": height},
            "screenshot": str(screenshot),
            "request_count": len(seen_requests),
            "observed_origins": observed_origins,
            "unexpected_origins": unexpected,
            "blocked_origins": blocked,
            "failed_requests": failed_requests,
            "console_errors": console_errors,
            "page_errors": page_errors,
        }
        print(json.dumps(result, sort_keys=True))
        await browser.close()


if __name__ == "__main__":
    import sys
    try:
        asyncio.run(main())
    except Exception as exc:
        print(json.dumps({"failure_type": type(exc).__name__, "stage": STAGE,
                          "http_failures": HTTP_FAILURES[:40]}), file=sys.stderr)
        raise SystemExit(1) from None
