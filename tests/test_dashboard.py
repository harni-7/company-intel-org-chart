"""Exercise dashboard interactions in Chromium. Run python tests/test_dashboard.py."""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import expect, sync_playwright

WEBSITE = Path(__file__).resolve().parents[1] / "website"


def main():
    handler = partial(SimpleHTTPRequestHandler, directory=WEBSITE)
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server, sync_playwright() as playwright:
        Thread(target=server.serve_forever, daemon=True).start()
        browser = playwright.chromium.launch()
        try:
            page = browser.new_page(viewport={"width": 390, "height": 844})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")

            expect(page.locator("#tiers .person")).to_have_count(21)
            page.locator("#peopleSearch").fill("Dennis Woodside")
            expect(page.locator("#tiers .person[data-id='dennis-woodside']")).to_be_visible()
            page.locator("#peopleSearch").fill("no matching person 1234")
            expect(page.locator("#peopleEmpty")).to_be_visible()
            page.locator("#clearPeopleFilters").click()
            expect(page.locator("#tiers .person")).to_have_count(21)

            expect(page.locator("#orgTree")).to_contain_text("Approximately 4,500 employees")
            expect(page.locator("#employee-aarthi-kathirvel")).to_contain_text("Software Engineer")
            expect(page.locator("#orgTree button[data-person='dennis-woodside']")).to_be_visible()
            page.locator("#orgTree button[data-person='dennis-woodside']").click()
            expect(page.locator("dialog[open]")).to_contain_text("Dennis Woodside")
            page.keyboard.press("Escape")

            page.locator("#countrySel").select_option(label="India")
            expect(page.locator("#officeFilterCount")).to_contain_text("1 country")
            page.locator('[data-table="chartCountry"]').click()
            expect(page.locator("#chartCountry-table tbody tr")).to_have_count(1)
            expect(page.locator("#chartCountry-table")).to_contain_text("India")

            page.locator("#finFrom").select_option("2024")
            page.locator('[data-table="chartRevenue"]').click()
            expect(page.locator("#chartRevenue-table tbody tr")).to_have_count(2)
            expect(page.locator("#chartRevenue-table")).to_contain_text("FY2025")
            page.locator("#finThrough").select_option("2024")
            expect(page.locator("#chartRevenue-table tbody tr")).to_have_count(1)
            assert not errors, errors
        finally:
            browser.close()
            server.shutdown()


if __name__ == "__main__":
    main()
