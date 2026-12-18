"""Optional development check using Playwright and installed Chrome."""
import threading
import time
import unittest

from playwright.sync_api import sync_playwright, expect

from tests import test_analytics_and_advanced, test_phase2
from app import create_server
from mcp_config import MCPConfigManager


class BrowserSmoke(unittest.TestCase):
    def start_fixture(self, fixture):
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        mcp_manager = MCPConfigManager(
            config_paths={
                "vscode": fixture.root / "copilot" / "mcp-config.json",
                "antigravity": fixture.root / "antigravity-mcp" / "mcp_config.json",
            },
        )
        server = create_server(port=0, codex_home=fixture.root / "codex",
                               gemini_home=fixture.root / "gemini", in_memory_state=True,
                               mcp_config_manager=mcp_manager)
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
            vscode_mcp = page.locator('[data-mcp-host="vscode"]')
            expect(vscode_mcp).to_have_text("Connect")
            vscode_mcp.click()
            expect(page.locator('[data-mcp-host="vscode"]')).to_have_text("Disconnect")
            page.locator('[data-mcp-host="vscode"]').click()
            expect(page.locator('[data-mcp-host="vscode"]')).to_have_text("Connect")
            antigravity_mcp = page.locator('[data-mcp-host="antigravity"]')
            antigravity_mcp.click()
            expect(page.locator('[data-mcp-host="antigravity"]')).to_have_text("Disconnect")
            page.locator('[data-mcp-host="antigravity"]').click()
            expect(page.locator('[data-mcp-host="antigravity"]')).to_have_text("Connect")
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

    def test_filter_summary_stays_current_during_live_poll(self):
        fixture = test_phase2.Phase2ExportsTest()
        url = self.start_fixture(fixture)

        def delay_antigravity_summary(route):
            if "providers=antigravity" in route.request.url:
                time.sleep(0.35)
            route.continue_()

        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1366, "height": 768})
            page.set_default_timeout(5000)
            page.route("**/api/v2/summary*", delay_antigravity_summary)
            page.goto(url)
            page.select_option("#globalRangeSelect", "0")
            page.wait_for_selector(".usage-summary .metric-value")

            page.click("#providerSeg [data-value=codex]")
            expect(page.locator(".usage-summary .metric-value").first).to_have_attribute("title", "6,090 tokens")

            page.locator("#providerSeg").evaluate("""el => el.addEventListener('click', event => {
                if (event.target.closest('[data-value="antigravity"]')) {
                    setTimeout(() => document.dispatchEvent(new Event('visibilitychange')), 25);
                }
            }, {capture: true})""")
            page.click("#providerSeg [data-value=antigravity]")
            page.wait_for_timeout(900)

            expect(page.locator(".usage-summary .metric-value").first).to_have_attribute("title", "680 tokens")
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

    def test_contrast_reduced_motion_empty_roots_and_step_tool_exports(self):
        # 1. Empty provider roots startup check (no console/page errors)
        import tempfile
        from pathlib import Path

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        empty_root = Path(tmp.name)
        mcp_manager = MCPConfigManager(
            config_paths={
                "vscode": empty_root / "copilot" / "mcp-config.json",
                "antigravity": empty_root / "antigravity-mcp" / "mcp_config.json",
            },
        )
        empty_srv = create_server(port=0, codex_home=empty_root / "codex",
                                  gemini_home=empty_root / "gemini", in_memory_state=True,
                                  mcp_config_manager=mcp_manager)
        self.addCleanup(empty_srv.server_close)
        threading.Thread(target=empty_srv.serve_forever, daemon=True).start()
        self.addCleanup(empty_srv.shutdown)
        empty_url = f"http://127.0.0.1:{empty_srv.server_port}"

        fixture = test_phase2.Phase2ExportsTest()
        url = self.start_fixture(fixture)
        errors = []
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1366, "height": 768})
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
            page.set_default_timeout(5000)

            # Empty roots check
            page.goto(empty_url)
            expect(page.locator("main")).to_contain_text("No matching local activity")

            # Rich fixture: step/tool export + provider switch + reduced motion + WCAG contrast audit
            page.goto(url)
            page.select_option("#globalRangeSelect", "0")
            page.emulate_media(reduced_motion="reduce")
            trans_dur = page.locator(".nav-item").first.evaluate("el => parseFloat(getComputedStyle(el).transitionDuration) || 0")
            self.assertLessEqual(trans_dur, 0.001)

            # Provider switch round-trip (Codex -> Antigravity -> All providers)
            page.click("#providerSeg [data-value=antigravity]")
            expect(page.locator("main")).to_contain_text("Antigravity")
            page.click("#providerSeg [data-value=codex]")
            expect(page.locator("main")).to_contain_text("Investigate Unicode")
            page.click("#providerSeg [data-value=all]")

            # Open Activity -> Prompt Inspector -> Step export & Tool export
            page.click("[data-view=activity]")
            row = page.locator(f'[data-turn-row="{fixture.turn1_id}"]')
            row.press("Enter")
            step = page.locator("[data-toggle-step]").first
            if step.get_attribute("aria-expanded") != "true":
                step.click()
            page.locator("[data-export-step]").first.click()
            expect(page.locator("#expScopeSelect")).to_have_value("single_step")
            page.wait_for_selector("#downloadExportBtn:enabled")
            expect(page.locator(".export-preview-pre")).to_contain_text("single_step")
            page.keyboard.press("Escape")

            page.locator("[data-export-tool]").first.click()
            expect(page.locator("#expScopeSelect")).to_have_value("single_tool")
            page.wait_for_selector("#downloadExportBtn:enabled")
            expect(page.locator(".export-preview-pre")).to_contain_text("Associated Step API Equivalent")
            page.keyboard.press("Escape")

            # WCAG 2.1 AA contrast check across Light and Dark themes on Overview, Activity+Inspector, Insights, Settings
            contrast_js = """() => {
                function parseRgba(str) {
                    const m = str.match(/rgba?\\((\\d+),\\s*(\\d+),\\s*(\\d+)(?:,\\s*([\\d.]+))?\\)/);
                    if (!m) return null;
                    return [Number(m[1]), Number(m[2]), Number(m[3]), m[4] === undefined ? 1 : Number(m[4])];
                }
                function blend(fg, bg) {
                    const a = fg[3];
                    return [
                        Math.round(fg[0] * a + bg[0] * (1 - a)),
                        Math.round(fg[1] * a + bg[1] * (1 - a)),
                        Math.round(fg[2] * a + bg[2] * (1 - a)),
                        1,
                    ];
                }
                function effectiveBg(el) {
                    const layers = [];
                    for (let cur = el; cur; cur = cur.parentElement) {
                        const c = parseRgba(getComputedStyle(cur).backgroundColor);
                        if (c && c[3] > 0) {
                            layers.push(c);
                            if (c[3] >= 0.999) break;
                        }
                    }
                    let acc = [255, 255, 255, 1];
                    for (let i = layers.length - 1; i >= 0; i--) acc = blend(layers[i], acc);
                    return acc;
                }
                function relLum(rgb) {
                    const [r, g, b] = rgb.slice(0, 3).map(v => {
                        const s = v / 255;
                        return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
                    });
                    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
                }
                function ratio(c1, c2) {
                    const l1 = relLum(c1), l2 = relLum(c2);
                    return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
                }
                const failures = [];
                const nodes = document.querySelectorAll('h1,h2,h3,p,span,a,button,label,th,td,strong,small,code,summary');
                for (const el of nodes) {
                    const st = getComputedStyle(el);
                    if (st.display === 'none' || st.visibility === 'hidden' || Number(st.opacity) < 0.9) continue;
                    if (el.closest('[hidden], .sr-only, .skip-link')) continue;
                    const rect = el.getBoundingClientRect();
                    if (rect.width < 2 || rect.height < 2) continue;
                    const ownText = [...el.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent.trim()).join('');
                    if (!ownText) continue;
                    const fgRaw = parseRgba(st.color);
                    if (!fgRaw) continue;
                    const bg = effectiveBg(el);
                    const fg = fgRaw[3] < 1 ? blend(fgRaw, bg) : fgRaw;
                    const r = ratio(fg, bg);
                    const px = parseFloat(st.fontSize) || 14;
                    const weight = parseInt(st.fontWeight, 10) || 400;
                    const isLarge = px >= 24 || (px >= 18.66 && weight >= 700);
                    const minReq = isLarge ? 3.0 : 4.5;
                    if (r < minReq) {
                        failures.push({
                            tag: el.tagName,
                            cls: el.className,
                            text: ownText.slice(0, 32),
                            ratio: Number(r.toFixed(2)),
                            minReq,
                            fg: st.color,
                            bg: `rgb(${bg[0]}, ${bg[1]}, ${bg[2]})`,
                        });
                    }
                }
                return failures;
            }"""

            for theme in ("light", "dark"):
                page.evaluate("(t) => { document.documentElement.dataset.theme = t; }", theme)
                for view in ("overview", "activity", "insights", "settings"):
                    page.click(f"[data-view={view}]")
                    page.wait_for_timeout(120)
                    fails = page.evaluate(contrast_js)
                    self.assertEqual(fails, [], f"WCAG contrast failures in {theme}/{view}: {fails[:5]}")

            browser.close()
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
