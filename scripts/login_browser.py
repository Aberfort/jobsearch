#!/usr/bin/env python3
"""Open a persistent Chromium browser profile so you can log in once to Djinni, DOU, and Work.ua.

Saved sessions live in `data/browser_profile` and are reused automatically by PlaywrightApplyWorker.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.config import settings

DEFAULT_URLS = [
    "https://djinni.co/login",
    "https://jobs.dou.ua/",
    "https://www.work.ua/jobseeker/login/",
]


async def open_login_browser(urls: list[str]) -> None:
    from playwright.async_api import async_playwright

    settings.ensure_directories()
    profile_dir = settings.browser_profile_dir
    print(f"Launching persistent Chromium profile at: {profile_dir}")
    print("Log into your job board accounts, then close the browser window or press Ctrl+C here.")

    async with async_playwright() as p:
        context = await p.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            headless=False,
        )
        try:
            first_page = context.pages[0] if context.pages else await context.new_page()
            await first_page.goto(urls[0], wait_until="domcontentloaded")
            for url in urls[1:]:
                page = await context.new_page()
                await page.goto(url, wait_until="domcontentloaded")

            # Keep open until user closes all pages or interrupts
            while len(context.pages) > 0:
                await asyncio.sleep(1.0)
        except KeyboardInterrupt:
            pass
        finally:
            await context.close()
    print("Browser profile saved.")


def main() -> None:
    urls = sys.argv[1:] or DEFAULT_URLS
    asyncio.run(open_login_browser(urls))


if __name__ == "__main__":
    main()
