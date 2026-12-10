"""Capture dashboard screenshots for the submission (docs/screenshots/).

    python -m http.server 8811 --directory website   # in another terminal
    python scripts/take_screenshots.py [base_url]

Uses Playwright with the locally installed Google Chrome (channel="chrome").
"""
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8811/index.html"
OUT = Path(__file__).resolve().parent.parent / "docs" / "screenshots"
OUT.mkdir(parents=True, exist_ok=True)


def main() -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(BASE, wait_until="networkidle")
        page.wait_for_timeout(1500)

        def section(sel: str, name: str) -> None:
            """Full-page clip around a section, with the sticky header made static so it isn't stamped mid-image."""
            el = page.locator(sel)
            el.scroll_into_view_if_needed()
            page.wait_for_timeout(700)
            page.add_style_tag(content=".topbar{position:static!important}")
            box = el.bounding_box()
            scroll_y = page.evaluate("window.scrollY")
            page.screenshot(path=str(OUT / f"{name}.png"), full_page=True,
                            clip={"x": max(0, box["x"] - 24), "y": box["y"] + scroll_y, "width": box["width"] + 48, "height": box["height"]})
            page.add_style_tag(content=".topbar{position:sticky!important}")
            print("saved", name)

        page.screenshot(path=str(OUT / "01_home.png"))
        print("saved 01_home")
        section("#overview", "02_overview")
        section("#leadership", "03_leadership")

        page.click('.person[data-id="tyler-sloat"]')
        page.wait_for_timeout(600)
        page.screenshot(path=str(OUT / "04_profile_modal.png"))
        print("saved 04_profile_modal")
        page.keyboard.press("Escape")

        page.fill("#peopleSearch", "stanford")
        page.wait_for_timeout(300)
        section("#leadership", "05_leadership_search_stanford")
        page.fill("#peopleSearch", "")

        section("#analytics", "06_analytics")
        page.locator("#network").scroll_into_view_if_needed()
        page.wait_for_timeout(2500)          # let the physics layout settle
        page.evaluate("window.__focusNode('accel')")
        page.wait_for_timeout(1200)
        section("#network", "07_network")
        section("#locations", "08_locations")
        section("#financials", "09_financials")
        section("#timeline", "10_timeline")
        section("#methodology", "11_methodology")

        page.fill("#globalSearch", "sap")
        page.wait_for_timeout(300)
        page.screenshot(path=str(OUT / "12_global_search.png"), clip={"x": 700, "y": 0, "width": 740, "height": 480})
        print("saved 12_global_search")

        mobile = browser.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True)
        mobile.goto(BASE, wait_until="networkidle")
        mobile.wait_for_timeout(1200)
        mobile.screenshot(path=str(OUT / "13_mobile.png"))
        print("saved 13_mobile")
        browser.close()
        if errors:
            print("PAGE ERRORS:", errors)
            sys.exit(1)


if __name__ == "__main__":
    main()
