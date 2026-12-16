"""Optional development check using Playwright and installed Chrome."""
import threading
import unittest

from playwright.sync_api import sync_playwright, expect

from tests import test_analytics_and_advanced, test_phase2
from app import create_server


class BrowserSmoke(unittest.TestCase):
    def start_fixture(self, fixture):
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        server = create_server(port=0, codex_home=fixture.root / "codex",
                               gemini_home=fixture.root / "gemini", in_memory_state=True)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}"

    def test_insights_and_preferences(self):
        url = self.start_fixture(test_analytics_and_advanced.AnalyticsAndAdvancedTest())
        errors = []
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page()
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.add_init_script("""Object.defineProperty(navigator, 'clipboard', {
                value: {writeText: async text => {window.copiedTip = text}}
            })""")
            page.set_default_timeout(5000)
            page.goto(url)
            logo = page.locator(".brand img")
            expect(logo).to_be_visible()
            logo.evaluate("img => img.decode()")
            page.select_option("#globalRangeSelect", "0")
            page.locator("[data-show-insight]").first.click()
            finding = page.locator(".finding[open]")
            tip = finding.locator("[data-copy-inst]")
            instruction = tip.get_attribute("data-copy-inst")
            tip.click()
            self.assertEqual(page.evaluate("window.copiedTip"), instruction)
            finding.locator("[data-dismiss-fp]").click()
            expect(page.locator(".insights-toolbar")).to_contain_text("(1)")
            page.check("#toggleDismissedInsightsCb")
            page.locator('.finding:has([data-dismiss-val="0"]) summary').click()
            page.click('[data-dismiss-val="0"]')
            expect(page.locator(".insights-toolbar")).to_contain_text("(0)")

            page.click("#statusDiagnosticsBtn")
            expect(page.locator("#settingsDiagnosticsSection")).to_have_attribute("open", "")
            page.check("#setDetailSelect input[value=detailed]")
            expect(page.locator("#detailModeSeg .on")).to_have_text("Detailed")
            page.locator(".settings-group").evaluate_all("groups => groups.forEach(g => g.open = true)")
            # Exercise a label wider than the native select, including unbroken text.
            name = "Long workspace " + "x" * 110
            page.locator("#projAliasSource").evaluate("""(select, name) => {
                select.selectedOptions[0].text = name;
                select.dispatchEvent(new Event('change'));
            }""", name)
            expect(page.locator(".wrapping-select:has(#projAliasSource) span")).to_have_text(name)
            for theme in ("light", "dark", "system"):
                page.check(f"#setThemeSelect input[value={theme}]")
                expect(page.locator("html")).to_have_attribute("data-theme", theme)
                for width in (1366, 768, 683, 390, 320):
                    page.set_viewport_size({"width": width, "height": 768})
                    self.assertEqual(page.evaluate("document.documentElement.scrollWidth"), width)
                    clipped = page.locator(".settings-stack").evaluate("""root =>
                        [...root.querySelectorAll('button, label, .wrapping-select, summary, .setting-row')]
                            .filter(el => el.scrollWidth > el.clientWidth + 1 || el.scrollHeight > el.clientHeight + 1)
                            .map(el => el.textContent.trim())""")
                    self.assertEqual(clipped, [])
            browser.close()
        self.assertEqual(errors, [])

    def test_assign_antigravity_sessions(self):
        url = self.start_fixture(test_phase2.Phase2ExportsTest())
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1366, "height": 768})
            page.set_default_timeout(5000)
            page.goto(url)
            page.select_option("#globalRangeSelect", "0")
            page.click("#providerSeg [data-value=antigravity]")
            page.click("[data-view=analytics]")
            expect(page.locator("main")).to_contain_text("Token usage by model")
            page.click("#assignUnknown")
            page.check("#selectSessionPage")
            page.select_option(".assign-sessions select", "new")
            page.fill(".assign-sessions input", "My local app")
            page.click(".assign-sessions button")
            expect(page.locator("main")).to_contain_text("Assigned locally")
            page.click("[data-view=analytics]")
            expect(page.locator("[data-drill-project]").first).to_have_text("My local app")
            page.click("[data-view=activity]")
            page.check("[data-assign-session]")
            page.select_option(".assign-sessions select", "auto")
            page.click(".assign-sessions button")
            expect(page.locator("main")).to_contain_text("Unknown project")
            browser.close()

    def test_activity_export(self):
        fixture = test_phase2.Phase2ExportsTest()
        url = self.start_fixture(fixture)
        errors = []
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page()
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
            # Exercise Copy without changing the user's clipboard.
            page.add_init_script("""Object.defineProperty(navigator, 'clipboard', {
                value: {writeText: async text => {window.copiedReport = text; document.body.dataset.copied = 1}}
            })""")
            page.set_default_timeout(5000)
            page.goto(url)
            expect(page.locator("main")).to_contain_text("No matching local activity")
            page.select_option("#globalRangeSelect", "0")
            expect(page.locator("#ovScaleSeg")).to_contain_text("Monthly")
            for width, height in [(1366, 768), (1920, 1080), (768, 900), (390, 844)]:
                page.set_viewport_size({"width": width, "height": height})
                for theme in ("light", "dark"):
                    page.emulate_media(color_scheme=theme)
                    self.assertEqual(page.evaluate("document.documentElement.scrollWidth"), width)
                    self.assertGreater(page.locator(".chart-bar-btn").first.bounding_box()["width"], 0)
                    self.assertTrue(page.locator(".chart-gridline span").evaluate_all("""labels =>
                        labels.length > 0 && labels.every(el =>
                            el.offsetHeight <= Math.ceil(parseFloat(getComputedStyle(el).lineHeight)))"""))

            page.set_viewport_size({"width": 1366, "height": 768})
            page.click("[data-view=activity]")
            row = page.locator(f'[data-turn-row="{fixture.turn1_id}"]')
            checkbox = row.locator(".turn-select-cb")
            checkbox.check()
            with page.expect_response("**/api/v2/turns?*"):
                page.click("#refreshNowBtn")
            expect(checkbox).to_be_checked()
            page.focus("#headerExportBtn")
            page.keyboard.press("Enter")
            page.wait_for_selector("#copyExportBtn:enabled")
            page.locator(".export-sections summary").press("Enter")
            page.locator('[data-exp-sec="timing"]').press("Space")
            page.wait_for_selector("#copyExportBtn:enabled")
            expect(page.locator(".export-sections")).to_have_attribute("open", "")
            expect(page.locator('[data-exp-sec="timing"]')).to_be_focused()
            page.locator("#copyExportBtn:enabled").press("Enter")
            page.wait_for_selector("body[data-copied]")
            with page.expect_download() as download:
                page.locator("#downloadExportBtn:enabled").press("Enter")
            report = download.value.path().read_text(encoding="utf-8")
            for text in (report, page.evaluate("window.copiedReport")):
                self.assertIn("Investigate Unicode", text)
                self.assertNotIn("UNRELATED_SIBLING_TURN_MARKER", text)
            page.keyboard.press("Escape")
            expect(page.locator("#headerExportBtn")).to_be_focused()

            row.press("Enter")
            step = page.locator("[data-toggle-step]").first
            if step.get_attribute("aria-expanded") != "true":
                step.press("Enter")
            page.locator(".tool-call-item summary").first.click()
            expect(page.locator(".tool-call-item details").first).to_have_attribute("open", "")
            page.click("#actToggleFiltersBtn")
            page.select_option("#fltModel", "gpt-5.4-mini")
            expect(page.locator("[data-turn-row]")).to_have_count(1)
            page.click("[data-view=overview]")
            expect(page.locator("#ovScaleSeg")).to_be_visible()
            browser.close()
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
