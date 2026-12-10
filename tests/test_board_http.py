"""Expected client disconnect and visible builder failure HTTP contracts."""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import serve_project_board
import build_project_status


class ProjectUiSettingsTests(unittest.TestCase):
    def resolve(self, ui: dict, page_id: str | None = None) -> dict:
        with patch.object(build_project_status, "_read_project_ui_config", return_value={"ui": ui}):
            return build_project_status.resolve_project_ui_settings(ROOT, page_id)

    def test_legacy_project_defaults_preserve_existing_ui_mode(self) -> None:
        with patch.object(build_project_status, "_read_project_ui_config", return_value={}):
            settings = build_project_status.resolve_project_ui_settings(ROOT)
        self.assertEqual(settings["settings"]["html_first"]["effective"], False)
        self.assertEqual(settings["settings"]["mockup_driven"]["effective"], "guided")
        self.assertEqual(
            settings["settings"]["leave_running_after_visual_verification"]["effective"], True
        )

    def test_html_first_and_mockup_mode_are_orthogonal(self) -> None:
        for html_first in (False, True):
            for mockup_driven in ("off", "full"):
                with self.subTest(html_first=html_first, mockup_driven=mockup_driven):
                    result = self.resolve({
                        "implementation": {"html_first": html_first},
                        "verification": {"mockup_driven": mockup_driven},
                    })["settings"]
                    self.assertEqual(result["html_first"]["effective"], html_first)
                    self.assertEqual(result["mockup_driven"]["effective"], mockup_driven)

    def test_page_overrides_report_requested_effective_source_and_scope(self) -> None:
        result = self.resolve({
            "implementation": {
                "html_first": False,
                "overrides": {"PAGE-001": {"html_first": True}},
            },
            "verification": {
                "mockup_driven": "full",
                "overrides": {"PAGE-001": {"mockup_driven": "off"}},
            },
        }, "PAGE-001")["settings"]
        html = result["html_first"]
        self.assertEqual((html["requested"], html["effective"]), (False, True))
        self.assertEqual(html["source"], "page_override")
        self.assertEqual(html["scope"], "PAGE-001")
        self.assertEqual(html["override"], {"page_id": "PAGE-001", "value": True})
        mockup = result["mockup_driven"]
        self.assertEqual((mockup["requested"], mockup["effective"]), ("full", "off"))
        self.assertEqual(mockup["source"], "page_override")

    def test_page_can_override_project_html_first_back_to_native(self) -> None:
        result = self.resolve({
            "implementation": {
                "html_first": True,
                "overrides": {"PAGE-002": {"html_first": False}},
            },
        }, "PAGE-002")["settings"]["html_first"]
        self.assertEqual((result["requested"], result["effective"]), (True, False))
        self.assertEqual(result["source"], "page_override")

    def test_invalid_page_id_and_setting_fail_closed(self) -> None:
        with self.assertRaises(build_project_status.ProjectUiConfigError):
            self.resolve({}, "Region_Overview")
        with self.assertRaises(build_project_status.ProjectUiConfigError):
            self.resolve({"implementation": {"html_first": "true"}})


class PageDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="mxagile-board-discovery-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.status = {"project": {"active_targets": {"items": []}, "revision_ledger": {"items": []}}, "verification": {"gallery": [], "gallery_state": "available"}, "findings": {"availability": "available", "items": []}}

    def write(self, path, text):
        file = self.root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")

    def unit(self, name, kind, **properties):
        import struct
        def encode(record):
            parts = []
            for key, value in record.items():
                if isinstance(value, str):
                    raw = value.encode("utf-8")
                    payload, tag = struct.pack("<i", len(raw) + 1) + raw + b"\0", 2
                elif isinstance(value, dict):
                    payload, tag = encode(value), 3
                elif isinstance(value, bool):
                    payload, tag = bytes([value]), 8
                else:
                    raise TypeError(value)
                parts.append(bytes([tag]) + key.encode() + b"\0" + payload)
            body = b"".join(parts) + b"\0"
            return struct.pack("<i", len(body) + 4) + body
        file = self.root / "mprcontents" / f"{name}.mxunit"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(encode({"$Type": kind, "Name": name, **properties}))

    def bridge(self):
        self.unit("Init", "Microflows$Nanoflow", Action={"$Type": "Microflows$JavaScriptActionCallAction", "JavaScriptAction": "Module.Render"})
        self.unit("Render", "JavaScriptActions$JavaScriptAction")
        self.write("javascriptsource/module/actions/Render.js", "const UI = {roots: ['/feature/'], html: 'Page.html', css: 'Page.css', scripts: ['render.js'], host: '.host'};")
        self.write("themesource/module/public/feature/Page.html", '<div class="host">Fragment</div>')
        self.write("themesource/module/public/feature/Page.css", ".host {color: green}")

    def test_transitive_snippet_and_layout_paths_are_projected_without_inventory(self):
        self.bridge()
        self.unit("Content", "Forms$Snippet", Action={"$Type": "Forms$NanoflowAction", "Nanoflow": "Module.Init"})
        self.unit("Shell", "Forms$Layout", Call={"$Type": "Forms$SnippetCall", "Form": "Module.Content"})
        self.unit("RealPage", "Forms$Page", Call={"$Type": "Forms$LayoutCall", "Form": "Module.Shell"})
        pages = serve_project_board.build_page_previews(self.root, self.status)
        by_name = {page["page_name"]: page for page in pages["items"]}
        self.assertEqual(by_name["RealPage"]["implementation"]["classification"], "HTML_FIRST_VIA_SNIPPET")
        self.assertEqual(by_name["Content"]["implementation"]["classification"], "HTML_FIRST_VIA_RENDER_BRIDGE")
        self.assertEqual(by_name["RealPage"]["inventory_state"], "MISSING_IN_INVENTORY")
        self.assertIn("Module.Render", json.dumps(by_name["RealPage"]["implementation"]["paths"]))

    def test_layout_only_hybrid_native_and_excluded_are_distinct(self):
        self.bridge()
        self.unit("Shell", "Forms$Layout", Action={"$Type": "Forms$NanoflowAction", "Nanoflow": "Module.Init"})
        self.unit("ViaLayout", "Forms$Page", Call={"$Type": "Forms$LayoutCall", "Form": "Module.Shell"})
        self.unit("Hybrid", "Forms$Page", Call={"$Type": "Forms$LayoutCall", "Form": "Module.Shell"}, Input={"$Type": "Forms$TextBox"})
        self.unit("Native", "Forms$Page")
        self.write("planning/ui-inventory/PAGE-NATIVE.yaml", "page_id: PAGE-NATIVE\npage_name: Native\nartifact_status: KANONISCHE_PRODUKTIVE_PAGE\n")
        self.unit("Disabled", "Forms$Page", Excluded=True)
        pages = {page["page_name"]: page for page in serve_project_board.build_page_previews(self.root, self.status)["items"]}
        self.assertEqual(pages["ViaLayout"]["implementation"]["classification"], "HTML_FIRST_VIA_LAYOUT")
        self.assertEqual(pages["Hybrid"]["implementation"]["classification"], "HTML_FIRST_HYBRID")
        self.assertEqual(pages["Native"]["implementation"]["classification"], "MENDIX_NATIVE")
        self.assertEqual(pages["Native"]["lifecycle"], "KANONISCHE_PRODUKTIVE_PAGE")
        self.assertEqual(pages["Disabled"]["lifecycle"], "UNREACHABLE")

    def test_commented_or_string_example_manifest_is_not_implementation_evidence(self):
        self.bridge()
        source = "javascriptsource/module/actions/Render.js"
        for text in ["const ignored = true; // const UI = {roots: ['/feature/'], html: 'Page.html'};", 'const note = "const UI = {roots: [\'/feature/\'], html: \'Page.html\'};";', 'const UI = {note: "roots: [\'/feature/\'], html: \'Page.html\'"};', "const matcher = /const UI = {roots: ['feature'], html: 'Page.html'};/;"]:
            with self.subTest(text=text):
                self.write(source, text)
                self.assertEqual(serve_project_board._bridge_assets(self.root, "Module.Render"), [])

    def test_inventory_alias_never_resolves_by_similar_name(self):
        self.unit("Navigation_Real", "Forms$Snippet")
        self.write("planning/ui-inventory/PAGE-ALIAS.yaml", "page_id: PAGE-ALIAS\npage_name: Navigation_Sidebar\n")
        page = next(page for page in serve_project_board.build_page_previews(self.root, self.status)["items"] if page["page_id"] == "PAGE-ALIAS")
        self.assertEqual(page["implementation"]["classification"], "UNKNOWN")
        self.assertEqual(page["lifecycle"], "INVENTORY_ONLY")

    def test_product_authority_is_not_an_old_inventory_reference(self):
        self.write("planning/ui-inventory/PAGE-OLD.yaml", "page_id: PAGE-OLD\npage_name: Old\nsource_mockup: input-resources/ui-ux/old.html\n")
        self.status["project"]["revision_ledger"]["items"] = [{"revision_id": "REV-039", "active_target": True, "artifact_path": "input-resources/ui-ux/current.html"}]
        page = serve_project_board.build_page_previews(self.root, self.status)["items"][0]
        self.assertEqual(page["current_authority"]["items"][0]["revision_id"], "REV-039")
        self.assertTrue(page["reference"]["stale"])
        self.assertEqual(page["reference"]["path"], "input-resources/ui-ux/old.html")

    def authority_fixture(self):
        for revision in (5, 37, 39):
            path = f"planning/revisions/REV-{revision:03}.yaml"
            self.write(path, f"revision_id: REV-{revision:03}\nmockup_id: portal\nrevision: {revision}\nactive_target: {'true' if revision == 39 else 'false'}\nlifecycle_status: {'REFINED_TARGET' if revision == 39 else 'SUPERSEDED_TARGET'}\nrefinement_status: ACCEPTED\nartifact_path: input-resources/ui-ux/ref-{revision}.html\n" + ("intake:\n  result: PARTIAL\n  partial_reason: Page bindings pending\nconsumer_readiness:\n  runtime_verified: false\n" if revision == 39 else ""))
            self.status["project"]["revision_ledger"]["items"].append({"revision_id": f"REV-{revision:03}", "active_target": revision == 39, "canonical_path": path, "artifact_path": f"input-resources/ui-ux/ref-{revision}.html"})
            self.status["project"]["active_targets"]["items"].append({"canonical_path": f"input-resources/ui-ux/ref-{revision}.html", "screen_ids": [f"PAGE-{revision}"], "authority_sources": [{"source_type": "ui_inventory"}]})
            self.write(f"planning/ui-inventory/PAGE-{revision}.yaml", f"page_id: PAGE-{revision}\nsource_mockup: input-resources/ui-ux/ref-{revision}.html\n" + ("target_revision: REV-039\n" if revision == 39 else ""))
        return serve_project_board.build_authority_projection(self.root, self.status)

    def test_authority_and_legacy_bindings_are_separate_and_contract_gap_blocks_promotion(self):
        projection = self.authority_fixture()
        self.assertEqual([item["revision_id"] for item in projection["current_product_authority"]["items"]], ["REV-039"])
        self.assertEqual([item["authority_role"] for item in projection["references"]], ["SUPERSEDED_TARGET", "SUPERSEDED_TARGET", "PAGE_REFERENCE"])
        self.assertEqual(projection["binding_coverage"]["current_revision_binding"], 0)
        self.assertEqual(projection["binding_coverage"]["blocked_binding"], 3)
        path = self.root / "planning/revisions/REV-039.yaml"
        path.write_text(path.read_text().replace("result: PARTIAL", "result: COMPLETE"))
        projection = serve_project_board.build_authority_projection(self.root, self.status)
        self.assertEqual(projection["binding_coverage"]["current_revision_binding"], 1)
        self.write("planning/ui-inventory/PAGE-39.yaml", "page_id: PAGE-39\ntarget_revision: REV-039\nsource_mockup: input-resources/ui-ux/ref-5.html\n")
        self.assertEqual(serve_project_board.build_authority_projection(self.root, self.status)["binding_coverage"]["current_revision_binding"], 0)

    def test_authority_endpoint_exposes_one_product_target_and_separate_references(self):
        self.authority_fixture()
        server = serve_project_board.ProjectBoardServer(self.root, ROOT / ".mxagile/board", 0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        with patch.object(serve_project_board.ProjectBoardHandler, "_status", return_value=self.status):
            thread.start()
            try:
                with urlopen(f"http://127.0.0.1:{server.server_port}/api/authority") as response:
                    projection = json.load(response)
                self.assertEqual(projection["current_product_authority"]["items"][0]["revision_id"], "REV-039")
                self.assertEqual(len(projection["references"]), 3)
                self.assertEqual(projection["binding_coverage"]["blocked_binding"], 3)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)

    def test_archived_reference_identity_uses_declared_metadata_and_flags_hash_mismatch(self):
        self.authority_fixture()
        self.write("input-resources/ui-ux/archive/reference.html", '<script id="mocketeer-spec" type="application/json">{"mockup":{"id":"portal","revision":5}}</script>')
        path = self.root / "planning/revisions/REV-005.yaml"
        path.write_text(path.read_text() + "artifact_hash: sha256:" + "a" * 64 + "\n")
        target = self.status["project"]["active_targets"]["items"][0]
        target.update(canonical_path="input-resources/ui-ux/archive/reference.html", content_hash="sha256:" + "b" * 64)
        reference = serve_project_board.build_authority_projection(self.root, self.status)["references"][0]
        self.assertEqual(reference["revision_id"], "REV-005")
        self.assertEqual(reference["identity_hash_state"], "MISMATCH")
        self.write(target["canonical_path"], '<script id="mocketeer-spec">{"mockup":[]}</script>')
        self.assertIsNone(serve_project_board.build_authority_projection(self.root, self.status)["references"][0]["revision_id"])

    def test_direct_source_and_explicit_backup_superseded_status(self):
        self.write("themesource/module/public/feature/Page.html", "<div>direct</div>")
        for number, lifecycle in enumerate(("BACKUP", "SUPERSEDED")):
            self.write(f"planning/ui-inventory/PAGE-{number}.yaml", f"page_id: PAGE-{number}\nhtml_source: themesource/module/public/feature/Page.html\nartifact_status: {lifecycle}\n")
        pages = serve_project_board.build_page_previews(self.root, self.status)["items"]
        self.assertEqual({page["lifecycle"] for page in pages}, {"BACKUP", "SUPERSEDED"})
        self.assertTrue(all(page["implementation"]["classification"] == "HTML_FIRST_DIRECT" for page in pages))

    def test_composed_preview_loads_css_and_blocks_scripts_and_mutation_in_browser(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Playwright unavailable; preview browser acceptance NOT verified")
        self.bridge()
        self.unit("RealPage", "Forms$Page", Action={"$Type": "Forms$NanoflowAction", "Nanoflow": "Module.Init"})
        self.write("planning/ui-inventory/PAGE-REAL.yaml", "page_id: PAGE-REAL\npage_name: RealPage\n")
        self.write("themesource/module/public/feature/Page.html", '<div class="host"><button>Mutation</button><script>document.body.dataset.executed="yes"</script></div>')
        server = serve_project_board.ProjectBoardServer(self.root, ROOT / ".mxagile/board", 0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as playwright:
                try:
                    browser = playwright.chromium.launch(headless=True)
                except Exception as exc:
                    self.skipTest(f"Browser unavailable; preview acceptance NOT verified: {type(exc).__name__}")
                page = browser.new_page()
                page.goto(f"http://127.0.0.1:{server.server_port}/design-preview/PAGE-REAL/")
                frame = page.frame_locator("iframe")
                frame.locator("button").wait_for()
                self.assertEqual(frame.locator(".host").last.evaluate("node => getComputedStyle(node).color"), "rgb(0, 128, 0)")
                self.assertTrue(frame.locator("button").is_disabled())
                self.assertIn("system-ui", frame.locator("body").evaluate("node => getComputedStyle(node).fontFamily"))
                self.assertIsNone(frame.locator("body").get_attribute("data-executed"))
                self.assertIn("COMPOSED DESIGN PREVIEW", page.locator("header").inner_text())
                browser.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

    def test_missing_css_and_bridge_cache_invalidation_are_visible(self):
        self.bridge()
        self.unit("RealPage", "Forms$Page", Action={"$Type": "Forms$NanoflowAction", "Nanoflow": "Module.Init"})
        self.write("planning/ui-inventory/PAGE-REAL.yaml", "page_id: PAGE-REAL\npage_name: RealPage\n")
        page = serve_project_board.build_page_previews(self.root, self.status, "PAGE-REAL")["items"][0]
        self.assertEqual(page["html_source"]["preview_class"], "COMPOSED_DESIGN_PREVIEW")
        (self.root / "themesource/module/public/feature/Page.css").unlink()
        page = serve_project_board.build_page_previews(self.root, self.status, "PAGE-REAL")["items"][0]
        self.assertEqual(page["html_source"]["preview_class"], "RAW_FRAGMENT_PREVIEW")
        self.assertTrue(any(item["kind"] == "stylesheet" and item["availability"] == "missing" for item in page["html_source"]["dependencies"]))

    def test_bound_evidence_is_stale_against_product_authority_not_legacy_page_reference(self):
        self.write("planning/ui-inventory/PAGE-OLD.yaml", "page_id: PAGE-OLD\npage_name: Old\n")
        self.status["project"]["revision_ledger"]["items"] = [{"revision_id": "REV-039", "active_target": True, "artifact_path": "input-resources/ui-ux/current.html"}]
        self.status["verification"]["gallery"] = [{"screen_id": "PAGE-OLD", "reference_path": "input-resources/ui-ux/rev37.html", "historical": False, "parity_result": "PASS", "dimensions": {"role_parity": "PASS", "visual_whole_screen_parity": "PASS"}, "parity_resolution": {"status": "RESOLVED", "target_freshness": "CURRENT"}, "captures": []}]
        page = serve_project_board.build_page_previews(self.root, self.status)["items"][0]
        self.assertEqual(page["evidence_status"]["state"], "HISTORICAL")
        self.assertEqual(page["parity_status"], "STALE")
        self.assertFalse(page["evidence_status"]["dimensions"]["visual"])

    def test_not_loaded_bound_evidence_is_not_reported_missing(self):
        self.write("planning/ui-inventory/PAGE-001.yaml", "page_id: PAGE-001\npage_name: First\n")
        self.status["verification"].update({"gallery_state": "not_loaded", "evidence": {"entries": [{"screen_id": "PAGE-001"}]}})
        page = serve_project_board.build_page_previews(self.root, self.status)["items"][0]
        self.assertEqual(page["evidence_status"]["state"], "NOT_LOADED")
        self.assertIsNone(page["evidence_status"]["dimensions"]["runtime"])

    def test_duplicate_local_names_preserve_both_model_artifacts(self):
        self.unit("Duplicate", "Forms$Page")
        file = self.root / "mprcontents/Duplicate.mxunit"
        file.rename(file.with_name("OtherModule.mxunit"))
        self.unit("Duplicate", "Forms$Page", Excluded=True)
        pages = serve_project_board.build_page_previews(self.root, self.status)["items"]
        self.assertEqual(len(pages), 2)
        self.assertEqual(len({page["page_id"] for page in pages}), 2)
        self.assertEqual({page["lifecycle"] for page in pages}, {"MISSING_IN_INVENTORY", "UNREACHABLE"})

    def test_composed_preview_uses_bridge_css_but_never_executes_javascript(self):
        self.bridge()
        self.unit("RealPage", "Forms$Page", Action={"$Type": "Forms$NanoflowAction", "Nanoflow": "Module.Init"})
        self.write("planning/ui-inventory/PAGE-REAL.yaml", "page_id: PAGE-REAL\npage_name: RealPage\nhtml_source: themesource/module/public/feature/Page.html\n")
        page = next(page for page in serve_project_board.build_page_previews(self.root, self.status)["items"] if page["page_id"] == "PAGE-REAL")
        self.assertEqual(page["html_source"]["preview_class"], "COMPOSED_DESIGN_PREVIEW")
        dependencies = page["html_source"]["dependencies"]
        self.assertTrue(any(item["kind"] == "stylesheet" and item["availability"] == "available" for item in dependencies))
        self.assertTrue(any(item["kind"] == "javascript" and item["availability"] == "missing" and item["preview_behavior"] == "blocked" for item in dependencies))


class BoardHttpTests(unittest.TestCase):
    def test_integrated_query_routes_preserve_activity_and_preview_boundaries(self):
        with tempfile.TemporaryDirectory(prefix='mxagile-board-route-merge-') as temporary:
            root = Path(temporary)
            write_board_fixture(root)
            server = serve_project_board.ProjectBoardServer(root, ROOT / '.mxagile/board', 0)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            with patch.object(serve_project_board.ProjectBoardHandler, '_status', return_value={'ui_settings': {}}), \
                 patch.object(serve_project_board, 'build_page_previews', return_value={'availability': 'available', 'items': []}), \
                 patch.object(server.status_cache, 'get_gallery', return_value={'items': []}), \
                 patch.object(server.run_activity, 'response', return_value={'items': []}):
                thread.start()
                try:
                    base = f'http://127.0.0.1:{server.server_port}'
                    for route in ('/api/run-activity?limit=1', '/api/page-previews?evidence=1'):
                        with self.subTest(route=route), urlopen(base + route) as response:
                            self.assertEqual(response.status, 200)
                    for route in ('/api/status?limit=1', '/api/page-previews?evidence=2',
                                  '/api/run-activity?unknown=1', '/api/run-activity?limit=1&limit=2'):
                        with self.subTest(route=route), self.assertRaises(HTTPError) as failure:
                            urlopen(base + route)
                        failure.exception.close()
                        self.assertEqual(failure.exception.code, 400)
                finally:
                    self.stop_server(server, thread)

    def test_keyboard_filters_refresh_deep_links_and_compact_large_gallery(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Playwright unavailable; browser acceptance NOT verified")
        with tempfile.TemporaryDirectory(prefix="mxagile-board-browser-") as temporary:
            root = Path(temporary)
            write_board_fixture(root)
            self.hub_project(root)
            import base64
            image = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aG1sAAAAASUVORK5CYII=")
            for index in range(65):
                (root / f"planning/evidence/screenshots/set1/shot-{index:03}.png").write_bytes(image)
            server = serve_project_board.ProjectBoardServer(root, ROOT / ".mxagile/board", 0)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with sync_playwright() as playwright:
                    try:
                        browser = playwright.chromium.launch(headless=True)
                    except Exception as exc:
                        self.skipTest(f"Browser unavailable; acceptance NOT verified: {type(exc).__name__}")
                    page = browser.new_page(viewport={"width": 375, "height": 900})
                    errors = []
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    base = f"http://127.0.0.1:{server.server_port}"
                    authority_fixture = PageDiscoveryTests()
                    authority_fixture.root = root / "authority-fixture"
                    authority_fixture.status = {"project": {"active_targets": {"items": []}, "revision_ledger": {"items": []}}}
                    authority_data = authority_fixture.authority_fixture()
                    page.route("**/api/authority", lambda route: route.fulfill(json=authority_data))
                    page.goto(base + "/#overview")
                    page.wait_for_selector(".active-authority-card")
                    self.assertEqual(page.locator(".active-authority-card").count(), 1)
                    self.assertIn("REV-039", page.locator(".active-authority-card").inner_text())
                    self.assertNotIn("REV-005", page.locator(".active-authority-card").inner_text())
                    self.assertNotIn("REV-037", page.locator(".active-authority-card").inner_text())
                    self.assertIn("0 aktuelle Revision-Bindings", page.locator(".active-authority-card").inner_text())
                    self.assertFalse(page.locator(".historical-references").evaluate("element => element.open"))
                    page.locator(".historical-references > summary").click()
                    self.assertIn("REV-005", page.locator(".historical-references").inner_text())
                    self.assertIn("REV-037", page.locator(".historical-references").inner_text())
                    page.goto(base + "/#pages")
                    page.wait_for_selector(".page-filters")
                    page.locator('[name="q"]').fill("Seite Eins")
                    self.assertEqual(page.locator(".page-card").count(), 1)
                    page.locator('[name="q"]').press("Tab")
                    self.assertEqual(page.evaluate("document.activeElement.name"), "scope")
                    self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 375)
                    page.reload()
                    page.wait_for_selector(".page-card-title")
                    self.assertEqual(page.locator('[name="q"]').input_value(), "Seite Eins")
                    page.locator(".page-card-title").click()
                    page.wait_for_selector(".reported-gallery")
                    self.assertEqual(page.locator(".thumb img:visible").count(), 0)
                    page.locator(".reported-gallery > summary").focus()
                    page.keyboard.press("Enter")
                    self.assertEqual(page.locator(".thumb img:visible").count(), 2)
                    page.locator(".thumb-more > summary").click()
                    page.wait_for_function("() => document.querySelectorAll('.thumb-more[open] .thumb img').length === 64")
                    self.assertEqual(page.locator(".thumb img:visible").count(), 66)
                    self.assertIn("KEINE gebundene Evidence", page.locator(".thumb-head").inner_text())
                    self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 375)
                    page.locator('#view > a').first.click()
                    page.wait_for_selector(".page-card-title")
                    self.assertEqual(page.locator('[name="q"]').input_value(), "Seite Eins")
                    page.goto(base + "/#page/PAGE-ONE")
                    page.wait_for_selector(".hub-header")
                    self.assertIn("#pages/PAGE-ONE", page.url)
                    page.locator(".skip-link").focus()
                    page.keyboard.press("Enter")
                    self.assertEqual(page.evaluate("document.activeElement.id"), "main-content")
                    self.assertIn("#pages/PAGE-ONE", page.url)
                    self.assertFalse(errors, errors)
                    browser.close()
            finally:
                self.stop_server(server, thread)

    def test_page_hub_uses_current_active_revision_and_reports_inventory_drift(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mxagile-board-reference-drift-") as temporary:
            root = Path(temporary)
            inventory = root / "planning/ui-inventory/PAGE-001.yaml"
            inventory.parent.mkdir(parents=True)
            inventory.write_text(
                "page_id: PAGE-001\npage_name: Navigation_Sidebar\nmockup_name: Portal\n"
                "target_revision: REV-005\ntarget_mockup: planning/target-mockups/Portal/_history/REV-005/index.html\n",
                encoding="utf-8",
            )
            active_path = "planning/target-mockups/Portal/_history/REV-037/index.html"
            status = {
                "project": {"active_targets": {"items": [{
                    "mockup_name": "Portal", "availability": "available", "revision_id": "REV-037",
                    "canonical_path": active_path, "screen_ids": [],
                    "inventory_drift": {"state": "mismatch", "mismatched_screen_ids": ["PAGE-001"], "unknown_screen_ids": []},
                }]}},
                "verification": {"gallery": [], "gallery_state": "available", "parity_reports": [], "evidence": {"entries": []}},
                "findings": {"availability": "available", "items": []},
                "runtime": {"recorded_readiness": None},
            }
            with patch.object(serve_project_board, "resolve_project_ui_settings", return_value={"settings": {
                "html_first": {"effective": False, "scope": "project"},
                "mockup_driven": {"effective": "guided", "scope": "project"},
            }}), patch.object(serve_project_board, "resolve_reference_file", return_value=Path(temporary) / "reference.html"):
                preview = serve_project_board.build_page_previews(root, status)["items"][0]
                hub = serve_project_board.build_page_hub(root, status, "PAGE-001", bound_runs=[], timeline_events=[])
            self.assertEqual(preview["reference"]["path"], active_path)
            self.assertEqual(preview["reference"]["active_revision"], "REV-037")
            self.assertEqual(preview["reference"]["inventory_revision"], "REV-005")
            self.assertEqual(preview["reference"]["inventory_drift"], "mismatch")
            self.assertIn("ACTIVE_TARGET_INVENTORY_DRIFT", [item["code"] for item in hub["attention"]])

    def test_board_launcher_opens_the_bound_port_when_requested(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mxagile-board-launcher-") as temporary:
            root = Path(temporary)
            (root / ".mxagile/board").mkdir(parents=True)
            (root / ".mxagile/board/index.html").write_text("<html></html>", encoding="utf-8")
            arguments = ["serve_project_board.py", "--project-root", str(root), "--port", "0", "--open"]
            with patch.object(serve_project_board.sys, "argv", arguments), \
                 patch.object(serve_project_board.ProjectBoardServer, "serve_forever", side_effect=KeyboardInterrupt), \
                 patch.object(serve_project_board.webbrowser, "open", return_value=True) as open_browser:
                self.assertEqual(serve_project_board.main(), 0)
        open_browser.assert_called_once()
        self.assertRegex(open_browser.call_args.args[0], r"^http://127\.0\.0\.1:\d+/$")
        self.assertEqual(open_browser.call_args.kwargs, {"new": 2})

    def test_builder_kit_board_discovery_is_fast_and_does_not_infer_session_delegation(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mxagile-board-builder-kit-") as temporary:
            root = Path(temporary)
            manifest_dir = root / ".mendix-page-designer-html-mode"
            manifest_dir.mkdir()
            (manifest_dir / "manifest.json").write_text(json.dumps({
                "kit": "mendix-ui-builder-kit",
                "agent": "mendix-page-designer-html-mode",
                "version": "9.8.7",
            }), encoding="utf-8")
            agent = root / ".github/agents/mendix-page-designer-html-mode.agent.md"
            agent.parent.mkdir(parents=True)
            agent.write_text("name: mendix-page-designer-html-mode\n", encoding="utf-8")
            started = time.perf_counter()
            result = serve_project_board.resolve_builder_kit_status(root)
            elapsed = time.perf_counter() - started
        self.assertLess(elapsed, 0.1)
        self.assertTrue(result["installed"])
        self.assertEqual(result["version"], "9.8.7")
        self.assertTrue(result["agent_files_available"]["vscode_copilot"])
        self.assertIsNone(result["agent_available_for_harness"])
        self.assertIsNone(result["agent_delegable"])

    def test_open_board_observes_requirement_changes_without_manual_refresh(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mxagile-board-live-refresh-") as temporary:
            root = Path(temporary)
            write_board_fixture(root)
            ui_root = root / ".mxagile/board"
            ui_root.mkdir(parents=True)
            server = serve_project_board.ProjectBoardServer(root, ui_root, 0, background_refresh=True)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base_url = f"http://127.0.0.1:{server.server_port}"
            try:
                with urlopen(f"{base_url}/api/revision") as response:
                    initial_revision = json.loads(response.read())["source_fingerprint"]

                requirement = root / "requirements/REQ-001.yml"
                requirement.write_text(
                    requirement.read_text(encoding="utf-8").replace("Fixture requirement 1", "Updated requirement"),
                    encoding="utf-8",
                )

                deadline = time.monotonic() + 6
                observed_revision = initial_revision
                while time.monotonic() < deadline and observed_revision == initial_revision:
                    time.sleep(0.1)
                    with urlopen(f"{base_url}/api/revision") as response:
                        payload = json.loads(response.read())
                    if payload["projection_state"]["state"] == "FRESH":
                        observed_revision = payload["source_fingerprint"]
                self.assertNotEqual(observed_revision, initial_revision)
            finally:
                self.stop_server(server, thread)

    def start_server(self, root: Path):
        ui_root = root / ".mxagile/board"
        ui_root.mkdir(parents=True, exist_ok=True)
        server = serve_project_board.ProjectBoardServer(root, ui_root, 0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        return server, thread

    def stop_server(self, server, thread) -> None:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)

    def test_status_uses_shared_resolver_for_project_and_page_values(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mxagile-board-ui-settings-") as temporary:
            root = Path(temporary)
            inventory = root / "planning/ui-inventory/Region_Overview.yaml"
            inventory.parent.mkdir(parents=True)
            inventory.write_text(
                "page_id: PAGE-001\npage_name: Overview\n"
                "source_mockup: input-resources/ui-ux/Overview.html\n"
                "html_source: themesource/Module/public/overview/Overview.html\n",
                encoding="utf-8",
            )
            source = root / "themesource/Module/public/overview/Overview.html"
            source.parent.mkdir(parents=True)
            source.write_text("<!doctype html><title>Overview</title>", encoding="utf-8")
            reference = root / "input-resources/ui-ux/Overview.html"
            reference.parent.mkdir(parents=True)
            reference.write_text("<!doctype html><title>Reference</title>", encoding="utf-8")
            (root / "mxagile-project.yaml").write_text(
                "ui:\n"
                "  implementation:\n"
                "    html_first: false\n"
                "    overrides:\n"
                "      PAGE-001:\n"
                "        html_first: true\n"
                "  verification:\n"
                "    mockup_driven: guided\n"
                "    overrides:\n"
                "      PAGE-001:\n"
                "        mockup_driven: full\n",
                encoding="utf-8",
            )
            base_status = {
                "project": {"active_targets": {"items": []}},
                "verification": {"gallery_state": "not_loaded", "gallery": []},
                "findings": {"availability": "available", "items": []},
                "runtime": {"recorded_readiness": {"status": "APPLICATION_REACHABLE"}},
            }
            gallery_result = {
                "source_fingerprint": "sha256:test",
                "gallery_state": "available",
                "screen_id": "PAGE-001",
                "items": [{
                    "screen_id": "PAGE-001", "historical": False,
                    "entry_id": "PAR-001", "run_id": "RUN-001", "parity_result": "PASS",
                    "reference_path": "input-resources/ui-ux/Overview.html",
                    "captures": [{"captured_at": "2026-11-04T10:00:00Z", "runtime_url": "http://localhost:8080"}],
                }],
            }
            preview_status = dict(base_status)
            preview_status["page_previews"] = serve_project_board.build_page_previews(root, preview_status)
            self.assertEqual(preview_status["page_previews"]["availability"], "available")
            server, thread = self.start_server(root)
            server.status_cache.get_summary = Mock(return_value=base_status)
            server.status_cache.get = Mock(return_value={
                **base_status,
                "reconciliation": {"status": "NO_COMMITTED_DELTA", "read_only": True},
            })
            server.status_cache.get_gallery = Mock(return_value=gallery_result)
            try:
                try:
                    with urlopen(f"http://127.0.0.1:{server.server_port}/api/status") as response:
                        payload = json.loads(response.read())
                except HTTPError as error:
                    body = error.read()
                    error.close()
                    self.fail(f"Board status request failed: {body!r}")
                self.assertFalse(payload["ui_settings"]["settings"]["html_first"]["effective"])
                self.assertEqual(payload["reconciliation"]["status"], "NOT_LOADED")
                self.assertNotIn("page_previews", payload)

                with patch.object(serve_project_board, "resolve_builder_kit_status", return_value={
                    "availability": "available",
                    "installed": True,
                    "version": "9.8.7",
                    "agent_available_for_harness": True,
                    "agent_delegable": None,
                }):
                    with urlopen(f"http://127.0.0.1:{server.server_port}/api/page-previews") as response:
                        page_payload = json.loads(response.read())
                self.assertEqual(page_payload["project_settings"]["settings"]["html_first"]["effective"], False)
                self.assertTrue(page_payload["builder_kit"]["installed"])
                self.assertEqual(page_payload["builder_kit"]["version"], "9.8.7")
                self.assertTrue(page_payload["builder_kit"]["agent_available_for_harness"])
                self.assertIsNone(page_payload["builder_kit"]["agent_delegable"])
                page = page_payload["items"][0]
                self.assertEqual(page_payload["availability"], "available")
                self.assertEqual(page["page_id"], "PAGE-001")
                self.assertEqual(page["implementation_mode"], "HTML_FIRST")
                self.assertEqual(page["html_first"]["source"], "page_override")
                self.assertEqual(page["mockup_driven"]["effective"], "full")
                self.assertEqual(page["parity_status"], "NOT_LOADED")
                self.assertEqual(page["authority_conflicts"]["availability"], "not_observable")
                self.assertEqual(page["runtime_status"]["state"], "APPLICATION_REACHABLE")
                self.assertEqual(page["last_verification_evidence"]["status"], "NOT_LOADED")
                self.assertEqual(page["html_source"]["preview_class"], "HTML_DOCUMENT_SOURCE_PREVIEW")
                self.assertIsNotNone(page["html_source"]["preview_url"])

                with urlopen(f"http://127.0.0.1:{server.server_port}/api/gallery?screen_id=PAGE-001") as response:
                    gallery = json.loads(response.read())
                self.assertEqual(gallery["items"][0]["parity_result"], "PASS")
                self.assertEqual(gallery["items"][0]["captures"][0]["runtime_url"], "http://localhost:8080")
                server.status_cache.get_gallery.assert_called_once_with("PAGE-001")

                with urlopen(f"http://127.0.0.1:{server.server_port}/api/reconciliation") as response:
                    reconciliation = json.loads(response.read())
                self.assertEqual(reconciliation["reconciliation"]["status"], "NO_COMMITTED_DELTA")
                self.assertEqual(server.status_cache.get_summary.call_count, 2)
                server.status_cache.get.assert_called_once()
            finally:
                self.stop_server(server, thread)

    def test_design_preview_is_labeled_and_confined_to_declared_feature_folder(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mxagile-board-html-preview-") as temporary:
            root = Path(temporary)
            inventory = root / "planning/ui-inventory/PAGE-001.yaml"
            inventory.parent.mkdir(parents=True)
            inventory.write_text(
                "page_id: PAGE-001\nhtml_source: themesource/Module/public/overview/Overview.html\n",
                encoding="utf-8",
            )
            feature = root / "themesource/Module/public/overview"
            feature.mkdir(parents=True)
            (feature / "Overview.html").write_text(
                '<link rel="stylesheet" href="styles.css"><script src="behavior.js"></script><div>Feature fragment</div>',
                encoding="utf-8",
            )
            (feature / "styles.css").write_text("body { color: green; }", encoding="utf-8")
            (feature / "behavior.js").write_text("document.body.dataset.executed = 'yes';", encoding="utf-8")
            (feature.parent / "outside.css").write_text("body { color: red; }", encoding="utf-8")
            self.assertIsNone(serve_project_board.resolve_design_preview_file(root, "PAGE-001", "../outside.css"))
            preview_status = {
                "project": {"active_targets": {"items": []}},
                "verification": {"gallery": [], "gallery_state": "available"},
                "findings": {"availability": "available", "items": []},
                "runtime": {},
            }
            preview_page = serve_project_board.build_page_previews(root, preview_status)["items"][0]
            dependencies = {item["kind"]: item for item in preview_page["html_source"]["dependencies"]}
            self.assertEqual(preview_page["html_source"]["preview_class"], "RAW_FRAGMENT_PREVIEW")
            self.assertEqual(dependencies["stylesheet"]["availability"], "available")
            self.assertEqual(dependencies["javascript"]["preview_behavior"], "blocked")

            server, thread = self.start_server(root)
            try:
                base_url = f"http://127.0.0.1:{server.server_port}"
                with urlopen(f"{base_url}/design-preview/PAGE-001/") as response:
                    shell = response.read().decode("utf-8")
                    self.assertEqual(response.headers["X-MxAgile-Evidence-Class"], "DESIGN_PREVIEW")
                    self.assertIn("script-src 'none'", response.headers["Content-Security-Policy"])
                self.assertIn("RAW HTML FRAGMENT PREVIEW", shell)
                self.assertNotIn("allow-scripts", shell)
                self.assertIn("/design-preview-source/PAGE-001/Overview.html", shell)
                self.assertIn("NOT MENDIX RUNTIME EVIDENCE", shell)
                with urlopen(f"{base_url}/design-preview-source/PAGE-001/") as response:
                    self.assertIn("<div>Feature fragment</div>", response.read().decode("utf-8"))
                    self.assertEqual(response.headers["X-MxAgile-Evidence-Class"], "DESIGN_PREVIEW")
                with urlopen(f"{base_url}/design-preview-source/PAGE-001/styles.css") as response:
                    self.assertIn("color: green", response.read().decode("utf-8"))
            finally:
                self.stop_server(server, thread)

    def test_timeline_endpoint_validates_parameters_and_never_scans_per_request(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mxagile-board-timeline-api-") as temporary:
            root = Path(temporary)
            server, thread = self.start_server(root)
            try:
                base = f"http://127.0.0.1:{server.server_port}"
                server.timeline._thread.join(timeout=30)
                with urlopen(f"{base}/api/timeline?limit=5&group=decision") as response:
                    self.assertEqual(response.headers["Cache-Control"], "no-store")
                    payload = json.loads(response.read())
                self.assertEqual((payload["events"], payload["total"]), ([], 0))
                self.assertEqual(payload["index"]["state"], "NOT_OBSERVABLE")  # no Git history: nothing is guessed
                for bad in ("bogus=1", "limit=abc", "from=yesterday", "authority=X", "wave=W1&wave=W2", "cursor=1"):
                    with self.assertRaises(HTTPError) as response:
                        urlopen(f"{base}/api/timeline?{bad}")
                    self.assertEqual(response.exception.code, 400, bad)
                    response.exception.close()
            finally:
                self.stop_server(server, thread)

    def hub_project(self, root: Path) -> None:
        def write(relative: str, content: str | bytes) -> None:
            path = root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))

        write("planning/ui-inventory/PAGE-ONE.yaml", "page_id: PAGE-ONE\npage_name: Page_One\ntitle: Seite Eins\nsource_mockup: input-resources/ui-ux/one.html\ntarget_mockup: input-resources/ui-ux/one.html\n")
        write("planning/ui-inventory/PAGE-TWO.yaml", "page_id: PAGE-TWO\npage_name: Page_Two\n")
        write("input-resources/ui-ux/one.html", "<html><body>mockup one</body></html>")
        write("planning/evidence/screenshots/set1/shot-a.png", b"\x89PNG\r\n\x1a\n" + b"0" * 32)
        write("planning/evidence/screenshots/set1/notes.txt", "not an image")
        write("planning/evidence/screenshots/other/secret.png", b"\x89PNG\r\n\x1a\n" + b"1" * 32)
        write("planning/evidence/analysis/set1.md", "# analysis")
        write("planning/parity/SCN-ONE.yaml",
              "# Evidence: planning/evidence/screenshots/set1/ ; analysis: planning/evidence/analysis/set1.md\n"
              "page_id: PAGE-ONE\nscenario_id: SCN-ONE\nverified_at: '2026-11-05'\nevidence_level: browser\n"
              "target_mockup: input-resources/ui-ux/one.html\napp_url: http://localhost:8080/p/one\n"
              "dimensions:\n  visual: {required: true, result: PARTIAL, note: delta}\n  content: {required: true, result: PASS}\noverall_result: PARTIAL\n")
        write("planning/decisions/DEC-001.yml", "ID: DEC-001\ntitle: Choice\nstatus: CONFIRMED\ndecision_type: business\ntopic: x\ndecision_text: y\nowner: PO\n"
              "affected_requirements: [REQ-001]\naffected_screens: [PAGE-ONE]\n")
        write("requirements/REQ-001.yml", "ID: REQ-001\ntitle: A requirement\ndescription: d\nstatus: accepted\n")
        write("planning/tasks/TASK-001.yml", "ID: TASK-001\nspec: SPEC-1\naction: Do it\nstatus: done\nreq: [REQ-001]\n")

    def test_page_hub_serves_only_the_selected_page_and_never_binds_mentioned_captures(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mxagile-board-hub-api-") as temporary:
            root = Path(temporary)
            self.hub_project(root)
            server, thread = self.start_server(root)
            try:
                base = f"http://127.0.0.1:{server.server_port}"
                with urlopen(f"{base}/api/page/PAGE-ONE") as response:
                    hub = json.loads(response.read())
                self.assertEqual((hub["page_id"], hub["title"]), ("PAGE-ONE", "Seite Eins"))
                self.assertNotIn("PAGE-TWO", json.dumps(hub))  # FR-083: nothing of other pages is loaded
                report = hub["parity"]["reports"][0]
                self.assertEqual((report["reported_result"], report["state"]), ("PARTIAL", "REPORTED_UNBOUND"))
                self.assertEqual([item["dimension"] for item in report["dimensions"]], ["visual", "content"])
                self.assertEqual(hub["parity"]["evidence_binding"]["state"], "NOT_RECORDED")
                self.assertEqual(hub["parity"]["model_commit_fingerprint"]["observation_state"], "NOT_RECORDED")
                self.assertIn("PARITY_NOT_BOUND", [item["code"] for item in hub["attention"]])
                groups = hub["visuals"]["captures"]["reported"]
                self.assertEqual([(group["label"], group["total"], group["bound"]) for group in groups], [("set1", 1, False)])
                self.assertEqual(groups[0]["source"], "parity_report_comment")
                self.assertEqual([doc["name"] for doc in hub["visuals"]["captures"]["documents"]], ["set1.md"])
                self.assertEqual([item["id"] for item in hub["context"]["decisions"]], ["DEC-001"])
                self.assertEqual(hub["context"]["requirements"][0]["via"], ["DEC-001"])
                self.assertEqual(hub["context"]["tasks"]["observation_state"], "NOT_OBSERVABLE")
                self.assertEqual(hub["visuals"]["reference"]["availability"], "available")

                # Screenshots are served only when this page's own report mentions them.
                with urlopen(f"{base}{groups[0]['items'][0]['url']}") as response:
                    self.assertEqual(response.headers["Content-Type"], "image/png")
                for forbidden in ("/page-artifact/PAGE-ONE/planning/evidence/screenshots/other/secret.png",
                                  "/page-artifact/PAGE-ONE/planning/evidence/screenshots/set1/notes.txt",
                                  "/page-artifact/PAGE-ONE/planning/parity/SCN-ONE.yaml",
                                  "/page-artifact/PAGE-TWO/planning/evidence/screenshots/set1/shot-a.png",
                                  "/page-artifact/PAGE-ONE/planning/evidence/screenshots/set1/../other/secret.png"):
                    with self.assertRaises(HTTPError) as response:
                        urlopen(f"{base}{forbidden}")
                    self.assertEqual(response.exception.code, 404, forbidden)
                    response.exception.close()

                with urlopen(f"{base}/api/page/PAGE-TWO") as response:
                    second = json.loads(response.read())
                self.assertEqual((second["parity"]["reports"], second["visuals"]["captures"]["reported"]), ([], []))
                self.assertIn("NO_PARITY_REPORT", [item["code"] for item in second["attention"]])
            finally:
                self.stop_server(server, thread)

    def test_page_and_requirement_endpoints_return_404_for_unknown_ids_and_a_requirement_slice(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mxagile-board-slice-api-") as temporary:
            root = Path(temporary)
            self.hub_project(root)
            server, thread = self.start_server(root)
            try:
                base = f"http://127.0.0.1:{server.server_port}"
                for unknown in ("/api/page/PAGE-NOPE", "/api/page/not-a-page", "/api/requirement/REQ-404", "/api/requirement/bad id"):
                    with self.assertRaises(HTTPError) as response:
                        urlopen(f"{base}{unknown.replace(' ', '%20')}")
                    self.assertEqual(response.exception.code, 404, unknown)
                    response.exception.close()
                with urlopen(f"{base}/api/requirement/REQ-001") as response:
                    result = json.loads(response.read())
                self.assertEqual(result["requirement"]["id"], "REQ-001")
                self.assertEqual(result["assessment"]["rule_version"], "delivery-assessment/v1")
                self.assertTrue(result["assessment"]["derived"])
                self.assertEqual([task["id"] for task in result["traceability"]["tasks"]], ["TASK-001"])
                self.assertEqual(result["traceability"]["pages_via_decisions"], ["PAGE-ONE"])
                self.assertEqual([item["id"] for item in result["traceability"]["decisions"]], ["DEC-001"])
            finally:
                self.stop_server(server, thread)

    def test_reference_csp_allows_only_the_board_itself_to_frame(self) -> None:
        """Security decision BRD-F-68: frame-ancestors 'self' for references/previews, 'none' elsewhere, never wider."""
        with tempfile.TemporaryDirectory(prefix="mxagile-board-csp-") as temporary:
            root = Path(temporary)
            self.hub_project(root)
            (root / "planning/ui-inventory/PAGE-THREE.yaml").write_text(
                "page_id: PAGE-THREE\npage_name: Page_Three\nhtml_source: themesource/mod/public/feat/Page.html\n", encoding="utf-8")
            (root / "themesource/mod/public/feat").mkdir(parents=True)
            (root / "themesource/mod/public/feat/Page.html").write_text("<div>fragment</div>", encoding="utf-8")
            (root / ".mxagile/board").mkdir(parents=True, exist_ok=True)
            (root / ".mxagile/board/index.html").write_text("<!doctype html><title>board</title>", encoding="utf-8")
            server, thread = self.start_server(root)
            try:
                base = f"http://127.0.0.1:{server.server_port}"

                def directives(path: str) -> dict[str, list[str]]:
                    with urlopen(f"{base}{path}") as response:
                        policy = response.headers["Content-Security-Policy"]
                    return {part.split()[0]: part.split()[1:] for part in (item.strip() for item in policy.split(";")) if part}

                with urlopen(f"{base}/api/page/PAGE-ONE") as response:
                    reference_url = json.loads(response.read())["visuals"]["reference"]["url"]
                framed = {"reference": directives(reference_url), "design preview": directives("/design-preview/PAGE-THREE/")}
                for name, policy in framed.items():
                    self.assertEqual(policy["frame-ancestors"], ["'self'"], name)
                    joined = " ".join(policy["frame-ancestors"])
                    for broadening in ("*", "http", "data:", "blob:", "127.0.0.1", "localhost"):
                        self.assertNotIn(broadening, joined, f"{name}: frame-ancestors must stay 'self'")
                    self.assertEqual(policy["object-src"], ["'none'"], name)
                    self.assertEqual(policy["base-uri"], ["'none'"], name)
                for path in ("/", "/api/status"):
                    self.assertEqual(directives(path)["frame-ancestors"], ["'none'"], path)
            finally:
                self.stop_server(server, thread)

    def test_health_endpoint_separates_groups_and_serves_older_snapshots(self) -> None:
        diagnostic = {"diagnostic_id": "DX-0000000000000001", "category": "DONE_BASIS_NOT_RECORDED", "severity": "INFO",
                      "blocking": False, "diagnostic_group": "framework_compat", "source_path": None}
        v3 = {"schema_version": 3, "source_fingerprint": "sha256:test",
              "health": {"observation_states": {"findings": "NOT_RECORDED", "capabilities": "NOT_OBSERVABLE"}},
              "compatibility": {"compatibility": "PARTIAL", "repair_status": "NONE", "diagnostics": [diagnostic]}}
        v2 = {"schema_version": 2, "source_fingerprint": "sha256:test"}
        with tempfile.TemporaryDirectory(prefix="mxagile-board-health-api-") as temporary:
            root = Path(temporary)
            server, thread = self.start_server(root)
            try:
                server.status_cache.get_summary = Mock(return_value=v3)
                base = f"http://127.0.0.1:{server.server_port}"
                with urlopen(f"{base}/api/health") as response:
                    self.assertEqual(response.headers["Cache-Control"], "no-store")
                    payload = json.loads(response.read())
                self.assertEqual(payload["observation_states"]["findings"], "NOT_RECORDED")
                self.assertEqual(payload["counts"]["framework_compat"], {"total": 1, "blocking": 0})
                self.assertEqual(payload["counts"]["project_attention"], {"total": 0, "blocking": 0})
                self.assertEqual([item["category"] for item in payload["diagnostics_by_group"]["framework_compat"]], ["DONE_BASIS_NOT_RECORDED"])
                self.assertEqual(payload["level"], "OK")  # NOT_RECORDED / NOT_OBSERVABLE / non-blocking framework items are not data defects
                self.assertEqual(payload["blocking_diagnostics"], 0)
                self.assertIn("projection", payload)

                # An older cached snapshot without health still answers; it never invents states.
                server.status_cache.get_summary = Mock(return_value=v2)
                with urlopen(f"{base}/api/health") as response:
                    legacy = json.loads(response.read())
                self.assertEqual(legacy["observation_states"], {})
                self.assertEqual(legacy["blocking_diagnostics"], 0)

                with self.assertRaises(HTTPError) as response:
                    urlopen(f"{base}/api/health?x=1")
                self.assertEqual(response.exception.code, 400)
                response.exception.close()
            finally:
                self.stop_server(server, thread)

    def test_gallery_endpoint_accepts_only_canonical_page_scope(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mxagile-board-gallery-api-") as temporary:
            root = Path(temporary)
            server, thread = self.start_server(root)
            server.status_cache.get_gallery = Mock(return_value={
                "source_fingerprint": "sha256:test",
                "gallery_state": "available",
                "screen_id": "PAGE-001",
                "items": [{"screen_id": "PAGE-001", "parity_result": "PASS"}],
            })
            try:
                with urlopen(f"http://127.0.0.1:{server.server_port}/api/gallery?screen_id=PAGE-001") as response:
                    payload = json.loads(response.read())
                self.assertEqual(payload["screen_id"], "PAGE-001")
                self.assertEqual(payload["items"][0]["parity_result"], "PASS")
                server.status_cache.get_gallery.assert_called_once_with("PAGE-001")
                with self.assertRaises(HTTPError) as response:
                    urlopen(f"http://127.0.0.1:{server.server_port}/api/gallery?screen_id=Region_Overview")
                self.assertEqual(response.exception.code, 400)
                response.exception.close()
            finally:
                self.stop_server(server, thread)

    def test_capture_route_loads_lazy_gallery_before_allowlisted_file(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mxagile-board-capture-") as temporary:
            root = Path(temporary)
            capture_path = "planning/evidence/screenshots/PAGE-001.png"
            capture_file = root / capture_path
            capture_file.parent.mkdir(parents=True)
            capture_file.write_bytes(b"validated capture")
            server, thread = self.start_server(root)
            server.status_cache.get_summary = Mock(return_value={
                "verification": {"gallery": [], "gallery_state": "not_loaded"},
            })
            server.status_cache.get_gallery = Mock(return_value={
                "gallery_state": "available",
                "items": [{"captures": [{"screenshot_path": capture_path}]}],
            })
            try:
                with urlopen(f"http://127.0.0.1:{server.server_port}/capture/{capture_path}") as response:
                    self.assertEqual(response.read(), b"validated capture")
                server.status_cache.get_gallery.assert_called_once_with()
            finally:
                self.stop_server(server, thread)

    def test_expected_client_disconnect_is_logged_compactly(self) -> None:
        for error_type in (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            with self.subTest(error=error_type.__name__):
                handler = object.__new__(serve_project_board.ProjectBoardHandler)
                handler.wfile = Mock()
                handler.wfile.write.side_effect = error_type("client closed")
                handler.send_response = Mock()
                handler.send_header = Mock()
                handler.end_headers = Mock()
                handler.log_message = Mock()
                handler._send(200, b"payload", "application/json")
                handler.log_message.assert_called_once_with("CLIENT_DISCONNECT")

    def test_unexpected_response_write_error_is_not_swallowed(self) -> None:
        handler = object.__new__(serve_project_board.ProjectBoardHandler)
        handler.wfile = Mock()
        handler.wfile.write.side_effect = OSError("unexpected write failure")
        handler.send_response = Mock()
        handler.send_header = Mock()
        handler.end_headers = Mock()
        handler.log_message = Mock()
        with self.assertRaisesRegex(OSError, "unexpected write failure"):
            handler._send(200, b"payload", "application/json")
        handler.log_message.assert_not_called()

    def test_builder_failure_remains_visible_as_503(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mxagile-board-http-") as temporary:
            root = Path(temporary)
            ui_root = root / ".mxagile/board"
            ui_root.mkdir(parents=True, exist_ok=True)
            server = serve_project_board.ProjectBoardServer(root, ui_root, 0)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with patch.object(serve_project_board, "build_status_summary", side_effect=RuntimeError("fixture failure")):
                    with self.assertRaises(HTTPError) as response:
                        urlopen(f"http://127.0.0.1:{server.server_port}/api/status")
                self.assertEqual(response.exception.code, 503)
                payload = json.loads(response.exception.read())
                self.assertEqual(payload["error"], "status_unavailable")
                self.assertEqual(payload["reason"], "RuntimeError")
                response.exception.close()
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)


BOARD_FIXTURE_FILES = {
    # Embedded CS-1 fixture (001-board-redesign T005). Kept inside this mapped test module so the
    # fixture does not introduce unmapped impact paths.
    "mxagile-project.yaml": "name: Board Redesign Fixture\n",
    ".mxagile/version.yaml": 'version: "1.10.0"\n',
    "planning/lifecycle/process-state.yaml": (
        "waves:\n"
        "  W1:\n    phase: done\n    gates:\n"
        "      gate_to_refinement: {result: passed, evaluated: '2026-10-01'}\n"
        "      gate_to_ready: {result: passed, evaluated: '2026-10-02'}\n"
        "  W2:\n    phase: implementing\n    gates:\n"
        "      gate_to_refinement: {result: passed, evaluated: '2026-10-20'}\n"
        "      gate_to_ready: {result: passed, evaluated: '2026-10-21'}\n"
    ),
    "requirements/REQ-001.yml": "ID: REQ-001\ntitle: Fixture requirement 1\ndescription: Fixture.\nstatus: accepted\n",
    "requirements/REQ-002.yml": "ID: REQ-002\ntitle: Fixture requirement 2\ndescription: Fixture.\nstatus: accepted\n",
    "specs/SPEC-001.yml": "ID: SPEC-001\ntitle: Fixture spec\ndescription: Fixture.\nrequirements: [REQ-001, REQ-002]\n",
    "planning/tasks/TASK-001.yml": "ID: TASK-001\nspec: SPEC-001\nreq: [REQ-001]\nwave_id: W1\naction: Done work\nstatus: done\n",
    "planning/tasks/TASK-002.yml": "ID: TASK-002\nspec: SPEC-001\nreq: [REQ-001]\nwave_id: W1\naction: Legacy open item\nstatus: pending\n",
    "planning/findings/FIND-001.yml": (
        "ID: FIND-001\ntitle: Fixture verified finding\ngap_type: CONTENT_GAP\nseverity: COSMETIC\n"
        "lifecycle_status: VERIFIED\nobservation: Label differed.\nwave_id: W1\nrequirement_ids: [REQ-001]\n"
        "source_artifacts:\n  - {source_type: requirement, canonical_path: requirements/REQ-001.yml, artifact_id: REQ-001}\n"
    ),
    "planning/ui-inventory/PAGE-001.yaml": "page_id: PAGE-001\npage_name: Fixture Main\nsource_mockup: input-resources/ui-ux/main.html\n",
    "planning/ui-inventory/PAGE-002.yaml": (
        "page_id: PAGE-002\npage_name: Fixture Page2\nsource_mockup: input-resources/ui-ux/main.html\n"
        "html_source: themesource/fixture/public/page2/Page2.html\n"
    ),
    # Mirrors reference project PAGE-INTERACTION-STATES-REV5: has a page_id but is not a Page (BRD-F-05).
    "planning/ui-inventory/PAGE-INTERACTION-STATES-REV1.yaml": (
        "page_id: PAGE-INTERACTION-STATES-REV1\nsource_mockup: input-resources/ui-ux/main.html\n"
        "interaction_states:\n  - {id: STATE-001, description: Standalone legacy interaction record}\n"
    ),
    # Parity report without comparison identity and without manifest binding (BRD-F-07).
    "planning/parity/SCN-FIXTURE-PAGE2.yaml": (
        "page_id: PAGE-002\nscenario_id: SCN-FIXTURE-PAGE2\nverified_at: '2026-10-25'\nevidence_level: legacy\n"
        "overall_result: PARTIAL\ndimensions:\n"
        "  visual: {result: LEGACY_EVIDENCE}\n  content: {result: LEGACY_EVIDENCE}\n  structure: {result: LEGACY_EVIDENCE}\n"
        "  state: {result: NOT_VERIFIED}\n  interaction: {result: NOT_VERIFIED}\n"
        "  responsive: {result: NOT_VERIFIED}\n  role: {result: NOT_VERIFIED}\n"
    ),
    "input-resources/ui-ux/main.html": "<!doctype html><title>Fixture Main Mockup</title>\n",
    "themesource/fixture/public/page2/Page2.html": "<!doctype html><title>Fixture Page2</title>\n",
}


def write_board_fixture(root: Path) -> None:
    for relative, content in BOARD_FIXTURE_FILES.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="\n")


def git_fixture(root: Path, *args: str) -> str:
    import subprocess
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True).stdout.strip()


class BoardCorrectnessCs1Tests(unittest.TestCase):
    """001-board-redesign CS-1: the Board must not display false or misleading values."""

    start_server = BoardHttpTests.start_server
    stop_server = BoardHttpTests.stop_server

    def test_reconciliation_placeholder_carries_observed_head_and_branch(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mxagile-board-cs1-head-", ignore_cleanup_errors=True) as temporary:
            root = Path(temporary)
            write_board_fixture(root)
            git_fixture(root, "init", "--quiet")
            git_fixture(root, "config", "user.name", "Fixture")
            git_fixture(root, "config", "user.email", "fixture@example.invalid")
            git_fixture(root, "symbolic-ref", "HEAD", "refs/heads/main")
            git_fixture(root, "add", "--all")
            git_fixture(root, "commit", "--quiet", "-m", "Fixture baseline")
            head = git_fixture(root, "rev-parse", "HEAD")
            server, thread = self.start_server(root)
            try:
                with urlopen(f"http://127.0.0.1:{server.server_port}/api/status") as response:
                    payload = json.loads(response.read())
            finally:
                self.stop_server(server, thread)
        reconciliation = payload["reconciliation"]
        self.assertEqual(reconciliation["availability"], "not_loaded")
        self.assertEqual(reconciliation["commit_range"]["status"], "NOT_LOADED")
        self.assertEqual(reconciliation["commit_range"]["to_commit"], head)
        self.assertEqual(reconciliation["commit_range"]["branch_ref"], "refs/heads/main")

    def test_placeholder_without_git_reports_no_head_instead_of_failing(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mxagile-board-cs1-nogit-") as temporary:
            root = Path(temporary)
            with patch.object(serve_project_board, "git_head_and_branch", return_value=(None, None)) as probe:
                server, thread = self.start_server(root)
                server.status_cache.get_summary = Mock(return_value={"verification": {}})
                try:
                    with urlopen(f"http://127.0.0.1:{server.server_port}/api/status") as response:
                        payload = json.loads(response.read())
                    with self.assertRaises(HTTPError) as missing:
                        urlopen(f"http://127.0.0.1:{server.server_port}/source/planning/unknown.yml")
                    missing.exception.close()
                finally:
                    self.stop_server(server, thread)
            # The cheap HEAD probe belongs to /api/status only, never to asset requests.
            self.assertEqual(probe.call_count, 1)
        self.assertIsNone(payload["reconciliation"]["commit_range"]["to_commit"])
        self.assertIsNone(payload["reconciliation"]["commit_range"]["branch_ref"])

    def test_page_previews_exclude_standalone_interaction_artifacts(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mxagile-board-cs1-pages-") as temporary:
            root = Path(temporary)
            write_board_fixture(root)
            status = build_project_status.build_status_summary(root)
            previews = serve_project_board.build_page_previews(root, status)
        page_ids = [item["page_id"] for item in previews["items"]]
        self.assertEqual(page_ids, ["PAGE-001", "PAGE-002"])
        self.assertNotIn("PAGE-INTERACTION-STATES-REV1", page_ids)

    def test_parity_report_without_manifest_binding_is_a_linkable_source(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mxagile-board-cs1-parity-source-") as temporary:
            root = Path(temporary)
            write_board_fixture(root)
            server, thread = self.start_server(root)
            try:
                with urlopen(f"http://127.0.0.1:{server.server_port}/api/status") as response:
                    payload = json.loads(response.read())
                with urlopen(
                    f"http://127.0.0.1:{server.server_port}/source/planning/parity/SCN-FIXTURE-PAGE2.yaml"
                ) as response:
                    body = response.read().decode("utf-8")
            finally:
                self.stop_server(server, thread)
        references = [item for item in payload["source_references"]["items"] if item["source_type"] == "parity_report"]
        self.assertEqual([(item["canonical_path"], item["artifact_id"]) for item in references],
                         [("planning/parity/SCN-FIXTURE-PAGE2.yaml", "SCN-FIXTURE-PAGE2")])
        self.assertIn("scenario_id: SCN-FIXTURE-PAGE2", body)

    def test_latest_run_rule_is_single_and_server_side(self) -> None:
        def run(entry: str, run_id: str, captured_at: str, *, historical: bool = False) -> dict:
            return {
                "screen_id": "PAGE-001", "entry_id": entry, "run_id": run_id, "manifest_path": "m.yaml",
                "reference_path": "input-resources/ui-ux/main.html", "revision": "REV-001",
                "historical": historical, "parity_result": "PASS" if not historical else "FAIL",
                "captures": [{"captured_at": captured_at}],
            }
        old_current = run("E1", "R1", "2026-11-01T10:00:00Z")
        new_current = run("E2", "R2", "2026-11-03T10:00:00Z")
        newest_historical = run("E3", "R3", "2026-11-04T10:00:00Z", historical=True)
        self.assertIs(serve_project_board.select_latest_run([old_current, newest_historical, new_current]), new_current)
        self.assertIs(serve_project_board.select_latest_run([newest_historical]), newest_historical)
        self.assertIsNone(serve_project_board.select_latest_run([]))

        cache = serve_project_board.ProjectStatusCache(ROOT)
        with patch.object(cache, "get_summary", return_value={}), \
                patch.object(serve_project_board, "source_metadata_signature", return_value=None), \
                patch.object(serve_project_board, "build_status", return_value={
                    "source_fingerprint": "sha256:test",
                    "verification": {"gallery_state": "available", "gallery": [old_current, newest_historical, new_current]},
                }):
            gallery = cache.get_gallery()
        self.assertEqual(gallery["latest_runs"]["PAGE-001"],
                         {"entry_id": "E2", "run_id": "R2", "manifest_path": "m.yaml", "stale": False})

        status = {
            "project": {"active_targets": {"items": []}},
            "verification": {"gallery_state": "available", "gallery": [old_current, newest_historical, new_current]},
            "findings": {"availability": "available", "items": []},
            "runtime": {"recorded_readiness": None},
        }
        with tempfile.TemporaryDirectory(prefix="mxagile-board-cs1-latest-") as temporary:
            root = Path(temporary)
            write_board_fixture(root)
            previews = serve_project_board.build_page_previews(root, status)
        page = next(item for item in previews["items"] if item["page_id"] == "PAGE-001")
        self.assertEqual((page["last_verification_evidence"]["entry_id"], page["parity_status"]), ("E2", "PASS"))

    def test_board_client_contract_for_cs1_corrections(self) -> None:
        source = (ROOT / ".mxagile/board/board.js").read_text(encoding="utf-8")
        drift = source[source.index("function renderProjectDrift"):source.index("function renderAttention")]
        # BRD-F-01: not-loaded is handled before any watermark/BASELINE mapping.
        self.assertLess(drift.index('availability === "not_loaded"'), drift.index("BASELINE REQUIRED"))
        self.assertNotIn('range.to_commit || "UNKNOWN"', drift)
        # BRD-F-03: terminal findings resolve from history.
        self.assertIn("(status.findings.history || []).find((item) => item.id === id)", source)
        # BRD-F-04: no fabricated zero for mission blockers.
        self.assertNotIn('status.mission.status === "blocked" ? status.mission.blocker_count : 0', source)
        # BRD-F-08: the client uses the server latest-run decision instead of re-deriving it.
        self.assertIn("result.latest_runs", source)
        self.assertNotIn("relevantRuns.at(-1)", source)


if __name__ == "__main__":
    unittest.main()