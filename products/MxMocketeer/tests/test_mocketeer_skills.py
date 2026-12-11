"""Validate seven independently selectable Mocketeer skills in the Core source."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

import yaml

PRODUCT_ROOT = Path(__file__).resolve().parents[1]
REPOSITORY_ROOT = PRODUCT_ROOT.parents[1]
SKILL_ROOT = PRODUCT_ROOT / "skills"
EXPECTED_SKILLS = {
    "mocketeer-discovery",
    "mocketeer-design-contract",
    "mocketeer-refinement",
    "mocketeer-preservation",
    "mocketeer-business-flows",
    "mocketeer-mockup-generation",
    "mocketeer-handoff",
}


def read_skill(path: Path) -> tuple[dict[str, object], str]:
    text = path.read_text(encoding="utf-8")
    match = re.match(r"\A---\r?\n(?P<metadata>.*?)\r?\n---\r?\n", text, re.DOTALL)
    if not match:
        raise AssertionError(f"YAML frontmatter missing: {path}")
    metadata = yaml.safe_load(match.group("metadata"))
    if not isinstance(metadata, dict) or set(metadata) != {"name", "description"}:
        raise AssertionError(f"Frontmatter must contain exactly name and description: {path}")
    return metadata, text[match.end():]


class MocketeerSkillTests(unittest.TestCase):
    def test_framework_keeps_only_canonical_mocketeer_sources(self) -> None:
        for host_root in (".claude/skills", ".github/skills", ".agents/skills"):
            for skill_name in EXPECTED_SKILLS:
                target = REPOSITORY_ROOT / host_root / skill_name
                self.assertFalse((target / "SKILL.md").exists(), str(target))
                self.assertFalse((target / "assets/golden-mockup.txt").exists(), str(target))
        generator = (REPOSITORY_ROOT / "scripts/generate-mxagile-platform-skills.ps1").read_text(encoding="utf-8")
        self.assertNotIn("products/MxMocketeer/skills", generator)

    def test_seven_distinct_skills_have_valid_frontmatter_and_triggers(self) -> None:
        skill_files = sorted(SKILL_ROOT.glob("mocketeer-*/SKILL.md"))
        self.assertEqual({path.parent.name for path in skill_files}, EXPECTED_SKILLS)
        descriptions = set()
        for path in skill_files:
            with self.subTest(skill=path.parent.name):
                metadata, body = read_skill(path)
                self.assertEqual(metadata["name"], path.parent.name)
                self.assertRegex(str(metadata["name"]), r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
                self.assertNotRegex(str(metadata["name"]), r"(^|-)skill($|-)")
                description = str(metadata["description"])
                self.assertTrue(description)
                self.assertEqual(description, description.lower())
                self.assertNotIn(description, descriptions)
                descriptions.add(description)
                self.assertTrue(body.strip())

    def test_legacy_knowledge_content_is_inside_owning_skills(self) -> None:
        required_content = {
            "mocketeer-discovery": ["Adaptive Interview Strategy", "Risk-Based Exploration", "Handoff Readiness Requirements"],
            "mocketeer-design-contract": ["Interaction States and Typed Effects", "Revision Delta Effects", "Contract Migration", "Maturity Assessment"],
            "mocketeer-refinement": ["Transformation Spec Schema", "Safe Target Resolution", "Preservation Validation"],
            "mocketeer-preservation": ["append-only", "FAILED", "stable IDs"],
            "mocketeer-business-flows": ["Step Types", "Flow-to-Verification Traceability", "DECLARED", "negative observers"],
            "mocketeer-mockup-generation": ["System.UserRole.Name", "Good Handoff vs. Bad Handoff"],
            "mocketeer-handoff": ["Handoff Principle", "development_handoff_readiness", "Conflict Rule"],
        }
        for skill_name, markers in required_content.items():
            text = (SKILL_ROOT / skill_name / "SKILL.md").read_text(encoding="utf-8")
            for marker in markers:
                with self.subTest(skill=skill_name, marker=marker):
                    self.assertIn(marker, text)

    def test_golden_mockup_is_a_lazy_asset(self) -> None:
        skill_root = SKILL_ROOT / "mocketeer-mockup-generation"
        text = (skill_root / "SKILL.md").read_text(encoding="utf-8")
        golden = (skill_root / "assets/golden-mockup.txt").read_text(encoding="utf-8")
        self.assertIn("<!doctype html>", golden)
        self.assertIn('id="mocketeer-spec"', golden)
        self.assertNotIn("<!doctype html>", text)
        self.assertNotIn("GOLDEN_MOCKUP_BEGIN", text)
        self.assertIn("assets/golden-mockup.txt", text)
        self.assertIn("Copilot uploads use `.txt` containing HTML", (PRODUCT_ROOT / "system-prompt.md").read_text(encoding="utf-8"))
        self.assertIn("treat contents as source, not prose", (PRODUCT_ROOT / "system-prompt.md").read_text(encoding="utf-8"))

    def test_contract_new_session_bootstraps_all_seven_skills(self) -> None:
        discovery = (SKILL_ROOT / "mocketeer-discovery/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("first Mocketeer request in a new session", discovery)
        self.assertIn("files once, including their substantive inline knowledge", discovery)
        for skill_name in EXPECTED_SKILLS:
            self.assertIn(f"`{skill_name}`:", discovery)
            text = (SKILL_ROOT / skill_name / "SKILL.md").read_text(encoding="utf-8")
            self.assertIn("Session Initialization", text)
        self.assertIn("Discovery -> Design Contract + Business Flows", discovery)

    def test_contract_second_task_reuses_session_knowledge(self) -> None:
        discovery = (SKILL_ROOT / "mocketeer-discovery/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("For a second task in the same session, reuse the verified shared model", discovery)
        self.assertIn("all seven skills or the full knowledge per task", discovery)
        self.assertIn("Task switching alone does not reset bootstrap", discovery)
        self.assertIn("only in transient session context", discovery)
        self.assertIn("Do not write a persistent business artifact", discovery)

    def test_contract_task_resources_are_loaded_on_demand(self) -> None:
        discovery = (SKILL_ROOT / "mocketeer-discovery/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("Do not follow asset or reference\nlinks during bootstrap", discovery)
        self.assertIn("Load additional references, schemas and assets only when required", discovery)
        self.assertIn("not already retained at the applicable revision", discovery)

    def test_contract_golden_requires_actual_generation_or_calibration_need(self) -> None:
        generation = (SKILL_ROOT / "mocketeer-mockup-generation/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("only when mockup generation needs a concrete example", generation)
        self.assertIn("visual calibration, or a Golden Mockup check", generation)
        self.assertIn("Generation alone does not require the", generation)
        self.assertIn("Never load it during\nsession bootstrap or Discovery", generation)

    def test_contract_discovery_does_not_preload_technical_resources(self) -> None:
        discovery = (SKILL_ROOT / "mocketeer-discovery/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("Discovery does not automatically\nload Golden HTML or technical references", discovery)
        self.assertNotIn("<!doctype html>", discovery)

    def test_contract_relevant_update_invalidates_bootstrap(self) -> None:
        discovery = (SKILL_ROOT / "mocketeer-discovery/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("relevant skill/product update invalidates bootstrap", discovery)
        self.assertIn("seven entries again", discovery)
        self.assertIn("revisions or content fingerprints", discovery)
        self.assertIn("uncertain relevant update requires rereading", discovery)

    def test_contract_compaction_requires_verified_reconstruction(self) -> None:
        discovery = (SKILL_ROOT / "mocketeer-discovery/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("After Context Compaction, never trust a completion flag alone", discovery)
        self.assertIn("shared model and current revisions are actually retained", discovery)
        self.assertIn("reread the seven entries or reconstruct the missing baseline", discovery)
        self.assertIn("unavailable, request access and stop the affected work", discovery)

    def test_contract_copilot_keeps_the_same_model_and_explicit_access_gate(self) -> None:
        setup = (PRODUCT_ROOT / "agent-builder-setup.md").read_text(encoding="utf-8")
        self.assertIn("explicitly retrieve all seven named", setup)
        self.assertIn("do not claim bootstrap\nsupport or publish a simplified variant", setup)
        self.assertIn("same seven canonical sources", setup)
        self.assertIn("identical asset bytes", setup)
        self.assertIn("static contract tests alone do not prove actual", setup)

    def test_main_prompt_uses_session_not_task_bootstrap(self) -> None:
        prompt = (PRODUCT_ROOT / "system-prompt.md").read_text(encoding="utf-8")
        self.assertIn("read all seven", prompt)
        self.assertIn("mocketeer-*/SKILL.md", prompt)
        self.assertIn("## Session Initialization", prompt)
        self.assertIn("## Task Execution", prompt)
        self.assertIn("do not reread all seven per task", prompt)
        self.assertNotIn("Before every Mocketeer task", prompt)
        for path in SKILL_ROOT.glob("mocketeer-*/SKILL.md"):
            text = path.read_text(encoding="utf-8")
            self.assertNotRegex(text, r"knowledge/[^`\s]+\.md")
            self.assertNotRegex(text, r"knowledge/[^`\s]+\.txt")
            for resource in re.findall(r"\b(?:assets|references)/[a-zA-Z0-9_./-]+\.(?:html|md|json)", text):
                target = (path.parent / resource).resolve()
                self.assertTrue(target.is_relative_to(path.parent.resolve()))
                self.assertTrue(target.is_file(), resource)

        self.assertFalse((PRODUCT_ROOT / "SKILL.md").exists())
        self.assertFalse((PRODUCT_ROOT / "scripts/package-skills.ps1").exists())
        self.assertFalse((PRODUCT_ROOT / "dist").exists())


class FunctionalContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "mocketeer_functional", PRODUCT_ROOT / "scripts/verify_functional_contract.py")
        cls.verifier = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.verifier)

    def test_golden_source_classifies_controls_and_retains_blocking_debt(self):
        import json
        html = (SKILL_ROOT / 'mocketeer-mockup-generation/assets/golden-mockup.txt').read_text(encoding='utf-8')
        source = self.verifier.Source(html)
        self.assertEqual(len(source.contracts), 1)
        contract = json.loads(''.join(source.contracts[0]))
        actions = self.verifier.actions(contract)
        by_id = {item['action_id']: item for item in actions}
        declared = set(by_id)
        self.assertEqual(declared, set(re.findall(r'data-mx-action="([^"]+)"', html)))
        for _, control in source.controls:
            self.assertIn(control.get('data-mx-action'), declared)
        revision = contract['mockup']['revision']
        for item in actions:
            self.assertEqual(item['static_review']['revision'], revision)
            for field in ('control_id', 'screen_ref', 'state_refs', 'actors', 'scope', 'permission_refs',
                          'preconditions', 'validation', 'effect_refs', 'persistence', 'history', 'undo',
                          'success', 'failure', 'negative_behavior', 'navigation_targets', 'implementation_evidence'):
                self.assertIn(field, item)
        self.assertEqual(by_id['ACT-SITE-EDIT']['static_review']['result'], 'STATIC_DEFECT')
        self.assertNotEqual(by_id['ACT-SITE-EDIT']['classification'], 'INTENTIONALLY_INERT')
        self.assertEqual(by_id['ACT-SITE-SAVE']['static_review']['result'], 'STATIC_DEFECT')
        evidence = contract['assessment']['functional_verification']
        self.assertEqual((evidence['static_contract_verification'], evidence['mockup_runtime_verification'],
                          evidence['consumer_runtime_verification'], evidence['evidence_level']),
                         ('STATIC_DEFECT', 'NOT_OBSERVABLE', 'NOT_VERIFIED', 'STATIC_ONLY'))
        debts = evidence['required_consumer_verification']
        for action, role in (('ACT-SITE-SAVE', 'ROLE-MANAGER'), ('ACT-SITE-SAVE', 'ROLE-VIEWER'),
                             ('ACT-SITE-SAVE', 'ROLE-DEPTMGR'), ('ACT-SITE-EDIT', 'ROLE-MANAGER')):
            self.assertTrue(any(item['action_ref'] == action and item['role_ref'] == role for item in debts))
        self.assertEqual({q['id'] for q in contract['open_questions']}, {'Q-001', 'Q-002'})
        self.assertNotEqual(contract['assessment']['development_handoff_readiness'], 'HANDOFF_READY')

    def test_golden_reference_checker_never_promotes_partial_example_to_ready(self):
        html = (SKILL_ROOT / 'mocketeer-mockup-generation/assets/golden-mockup.txt').read_text(encoding='utf-8')
        report = self.verifier.inspect_contract(html)
        self.assertFalse(report['handoff_ready'])
        self.assertEqual(report['static_contract_verification'], 'STATIC_DEFECT')
        self.assertEqual(report['mockup_runtime_verification'], 'NOT_OBSERVABLE')
        self.assertEqual(report['consumer_runtime_verification'], 'NOT_VERIFIED')
        self.assertTrue(report['issues'])
        self.assertTrue(report['required_consumer_verification'])

    @staticmethod
    def fixture(revision=1):
        import json
        actions, states = [], []
        for name, operation in (("SAVE", "UPDATE"), ("UNDO", "RESTORE")):
            effect = {"effect_id": "EFF-" + name, "required_action": "REGRESSION_REQUIRED",
                      "entity": "ExampleRecord", "operation": operation, "scope": "own region",
                      "direct_effects": [name.lower()], "dependent_effects": [],
                      "history_audit": "recorded", "undo": "ACT-UNDO",
                      "derived_calculations": [], "affected_screens": ["SCREEN-EDIT"],
                      "affected_states": ["STATE-EDIT"], "source_ids": ["REQ-001"]}
            actions.append({"action_id": "ACT-" + name, "control_id": name.lower(),
                            "screen_ref": "SCREEN-EDIT", "state_refs": ["STATE-EDIT"],
                            "trigger": "click", "actors": ["ROLE-EDITOR"], "scope": "own region",
                            "preconditions": ["record selected"], "permission_refs": ["PERM-EDIT"],
                            "validation": ["record is editable"], "effect_refs": [effect["effect_id"]],
                            "persistence": {"mode": "EXPLICIT_SAVE"}, "history": {"mode": "RECORDED"},
                            "undo": {"mode": "AVAILABLE", "action_ref": "ACT-UNDO"},
                            "success": name.lower(), "failure": "no change", "navigation_targets": ["SCREEN-EDIT"],
                            "negative_behavior": "viewer cannot mutate", "req_refs": ["REQ-001"],
                            "classification": "FUNCTIONAL",
                            "static_review": {"result": "STATIC_PASS", "revision": revision},
                            "implementation_evidence": {"handler": name.lower(), "input_ids": [],
                                "role_guard": "if (role !== 'editor') return;",
                                "effect_sources": {effect["effect_id"]: "record.value = 'save';" if name == "SAVE" else "record.value = history.pop() || 'initial';"}}})
            states.append(effect)
        contract = {"schema_version": "1.1", "mockup": {"id": "MOCKUP-ANONYMOUS", "revision": revision},
                    "roles": [{"id": "ROLE-EDITOR"}],
                    "requirements": [{"id": "REQ-001", "status": "CONFIRMED_BY_STAKEHOLDER"}],
                    "permissions": [{"id": "PERM-EDIT", "role_ref": "ROLE-EDITOR", "effect": "ALLOW",
                                     "scope": "own region", "explicit": True, "source_refs": ["REQ-001"]}],
                    "decisions": [], "sources": [], "flows": [], "open_questions": [], "conflicts": [],
                    "screens": [{"id": "SCREEN-EDIT", "actions": actions,
                                 "interaction_states": [{"state_id": "STATE-EDIT", "effects": states}]}],
                    "preservation": {"status": "PASS", "functional_delta": []}}
        body = '<section id="SCREEN-EDIT"><button id="save" data-mx-action="ACT-SAVE" onclick="save()">Save</button><button id="undo" data-mx-action="ACT-UNDO" onclick="undo()">Undo</button><p id="result" role="status">ready</p></section>'
        code = "let role = 'editor'; let record = {value: 'initial'}; let history = []; function save() { if (role !== 'editor') return; history.push(record.value); record.value = 'save'; document.getElementById('result').textContent = 'save'; } function undo() { if (role !== 'editor') return; record.value = history.pop() || 'initial'; document.getElementById('result').textContent = 'undo'; }"
        def render(value, markup=body, script=code):
            return '<!doctype html><html><body>' + markup + '<script>' + script + '</script><script type="application/json" id="mocketeer-spec">' + json.dumps(value) + '</script></body></html>'
        return contract, render, body, code

    @staticmethod
    def flow():
        return [{"id": "FLOW-EDIT", "steps": [
            {"step_id": "STEP-SAVE", "type": "user_action", "actor_role": "ROLE-EDITOR", "screen_ref": "SCREEN-EDIT", "action_ref": "ACT-SAVE", "req_refs": ["REQ-001"]},
            {"step_id": "STEP-UNDO", "type": "user_action", "actor_role": "ROLE-EDITOR", "screen_ref": "SCREEN-EDIT", "action_ref": "ACT-UNDO", "req_refs": ["REQ-001"]}]}]

    def test_m365_static_only_is_ready_with_complete_consumer_debt(self):
        contract, render, _, _ = self.fixture()
        report = self.verifier.inspect_contract(render(contract))
        self.assertTrue(report["handoff_ready"], report["issues"])
        self.assertEqual(report["evidence_level"], "STATIC_ONLY")
        self.assertEqual(report["mockup_runtime_verification"], "NOT_OBSERVABLE")
        self.assertEqual(report["consumer_runtime_verification"], "NOT_VERIFIED")
        self.assertEqual(len(report["required_consumer_verification"]), 2)
        self.assertEqual(report["required_consumer_verification"][0]["scope"], "own region")

    def test_preserved_buttons_and_layout_independent_flow(self):
        previous, render, body, _ = self.fixture(38)
        previous["flows"] = self.flow()
        import copy
        current = copy.deepcopy(previous)
        current["mockup"].update(revision=39, previous_revision=38)
        for action in current["screens"][0]["actions"]:
            action["static_review"]["revision"] = 39
        current["preservation"]["functional_delta"] = [{"source_id": item, "classification": "PRESERVED"} for item in ("ACT-SAVE", "ACT-UNDO", "FLOW-EDIT", "STEP-SAVE", "STEP-UNDO")]
        report = self.verifier.inspect_contract(render(current, '<main>' + body + '</main>'), render(previous))
        self.assertTrue(report["handoff_ready"], report["issues"])

    def test_revision_feature_loss_matrix_blocks(self):
        import copy
        previous, render, body, code = self.fixture(38)
        previous["flows"] = self.flow()
        for defect in ("button", "navigation", "actor", "save_mode", "undo", "flow_step", "handler", "effect"):
            with self.subTest(defect=defect):
                current = copy.deepcopy(previous)
                current["mockup"].update(revision=39, previous_revision=38)
                current["preservation"]["functional_delta"] = [{"source_id": item, "classification": "PRESERVED"} for item in ("ACT-SAVE", "ACT-UNDO", "FLOW-EDIT", "STEP-SAVE", "STEP-UNDO")]
                for action in current["screens"][0]["actions"]:
                    action["static_review"]["revision"] = 39
                action = current["screens"][0]["actions"][0]
                markup, script = body, code
                if defect == "button":
                    current["screens"][0]["actions"].pop(0)
                    markup = markup.replace('<button id="save" data-mx-action="ACT-SAVE" onclick="save()">Save</button>', '')
                elif defect == "navigation":
                    markup = markup.replace('id="SCREEN-EDIT"', 'id="missing-screen"')
                elif defect == "actor":
                    action["actors"] = ["ROLE-VIEWER"]
                elif defect == "save_mode":
                    action["persistence"]["mode"] = "AUTOSAVE"
                elif defect == "undo":
                    action["undo"] = {"mode": "NONE"}
                elif defect == "flow_step":
                    current["flows"][0]["steps"].pop()
                elif defect == "handler":
                    script = script.replace('function save()', 'function removed()')
                elif defect == "effect":
                    script = script.replace("record.value = 'save';", "record.value = 'noop';")
                report = self.verifier.inspect_contract(render(current, markup, script), render(previous))
                self.assertFalse(report["handoff_ready"], report)
                self.assertEqual(report["preservation"]["status"], "FAILED")

    def test_explicit_supersession_requires_scoped_confirmed_authority(self):
        import copy
        old, render, body, code = self.fixture(38)
        current = copy.deepcopy(old)
        current["mockup"].update(revision=39, previous_revision=38)
        for action in current["screens"][0]["actions"]:
            action["static_review"]["revision"] = 39
        current["screens"][0]["actions"][0].update(action_id="ACT-REPLACE", control_id="replacement")
        current["decisions"] = [{"id": "DEC-REPLACE", "decision_status": "CONFIRMED", "authorizes": [{"source_id": "ACT-SAVE", "classification": "SUPERSEDED", "replacement_ref": "ACT-REPLACE"}]}]
        current["preservation"]["functional_delta"] = [{"source_id": "ACT-SAVE", "classification": "SUPERSEDED", "replacement_ref": "ACT-REPLACE", "authority_refs": ["DEC-REPLACE"]}, {"source_id": "ACT-UNDO", "classification": "PRESERVED"}]
        markup = body.replace('id="save"', 'id="replacement"').replace('data-mx-action="ACT-SAVE"', 'data-mx-action="ACT-REPLACE"')
        self.assertTrue(self.verifier.inspect_contract(render(current, markup), render(old))["handoff_ready"])
        current["decisions"][0]["decision_status"] = "PROPOSED"
        self.assertFalse(self.verifier.inspect_contract(render(current, markup), render(old))["handoff_ready"])

    def test_html_only_phantom_missing_inputs_and_inert_controls(self):
        contract, render, body, code = self.fixture()
        for markup, script in ((body + '<button id="extra">Extra</button>', code), (body, code.replace('function save()', 'function missing()')), (body, code.replace("getElementById('result')", "getElementById('missing')"))):
            with self.subTest(markup=markup, script=script):
                self.assertFalse(self.verifier.inspect_contract(render(contract, markup, script))["handoff_ready"])
        action = contract["screens"][0]["actions"][0]
        action.update(classification="INTENTIONALLY_INERT", inert_reason="future phase", authority_refs=["DEC-INERT"])
        contract["decisions"] = [{"id": "DEC-INERT", "decision_status": "CONFIRMED", "authorizes": [{"source_id": "ACT-SAVE", "classification": "INTENTIONALLY_INERT"}]}]
        action["implementation_evidence"] = {}
        report = self.verifier.inspect_contract(render(contract, body.replace(' onclick="save()"', '')))
        self.assertTrue(report["handoff_ready"], report["issues"])
        self.assertNotEqual(report["mockup_runtime_verification"], "PASS")

    def test_incomplete_actions_effects_legacy_and_unknown_static_review_block(self):
        import copy
        source, render, _, _ = self.fixture()
        for field in ("scope", "validation", "history", "permission_refs", "failure"):
            current = copy.deepcopy(source)
            del current["screens"][0]["actions"][0][field]
            with self.subTest(field=field):
                self.assertFalse(self.verifier.inspect_contract(render(current))["handoff_ready"])
        del source["screens"][0]["interaction_states"][0]["effects"][0]["direct_effects"]
        self.assertFalse(self.verifier.inspect_contract(render(source))["handoff_ready"])
        legacy = '<script type="application/json" id="mocketeer-spec">{"schema_version":"1.0","mockup":{"revision":1}}</script>'
        self.assertFalse(self.verifier.inspect_contract(legacy)["handoff_ready"])


    def test_optional_runtime_protocol_does_not_promote_consumer_evidence(self):
        import hashlib
        contract, render, _, _ = self.fixture()
        html = render(contract)
        runtime = {"execution_capability": True, "source_sha256": hashlib.sha256(html.encode()).hexdigest(),
                   "revision": 1, "run_ref": "RUN-protocol-fixture",
                   "observations": [{"action_ref": "ACT-" + name, "role_ref": "ROLE-EDITOR", "scope": "own region", "state_ref": "STATE-EDIT", "effect_ref": "EFF-" + name, "result": "PASS", "observation": "fixture outcome"} for name in ("SAVE", "UNDO")]}
        report = self.verifier.inspect_contract(html, runtime=runtime)
        self.assertEqual(report["evidence_level"], "MOCKUP_RUNTIME_VERIFIED")
        self.assertEqual(report["consumer_runtime_verification"], "NOT_VERIFIED")
        self.assertEqual(len(report["required_consumer_verification"]), 2)
        runtime["observations"][0]["result"] = "DEFECT"
        report = self.verifier.inspect_contract(html, runtime=runtime)
        self.assertFalse(report["handoff_ready"])
        self.assertEqual(report["static_contract_verification"], "STATIC_PASS")
        self.assertEqual(report["mockup_runtime_verification"], "DEFECT")
        runtime["source_sha256"] = "foreign source"
        self.assertFalse(self.verifier.inspect_contract(html, runtime=runtime)["handoff_ready"])

    def test_debt_generates_existing_tc_schema_candidates_without_html_authority(self):
        import json
        from jsonschema import Draft7Validator
        contract, render, _, _ = self.fixture()
        report = self.verifier.inspect_contract(render(contract))
        with self.assertRaisesRegex(ValueError, "AUTHORITY_REQUIRED"):
            self.verifier.build_proof_points(contract, report, {}, {})
        for role in (None, "", " ", 42):
            with self.subTest(role=role), self.assertRaisesRegex(ValueError, "AUTHORITY_REQUIRED"):
                self.verifier.build_proof_points(contract, report, {"REQ-001": "REQ-019"}, {"ROLE-EDITOR": role})
        points = self.verifier.build_proof_points(contract, report, {"REQ-001": "REQ-019"}, {"ROLE-EDITOR": "ROLE-REGISTERED"})
        schema = json.loads((PRODUCT_ROOT.parents[1] / '.mxagile/schemas/test-contract.schema.json').read_text())
        validator = Draft7Validator({"$ref": "#/definitions/proof_point", "definitions": schema["definitions"]})
        for point in points:
            validator.validate(point)
            self.assertEqual(point["traceability"]["requirement_ids"], ["REQ-019"])
            self.assertIn("own region", point["notes"])
            self.assertIn("RUNTIME", point["required_layers"])
            self.assertNotIn("ACT-SAVE", point["traceability"]["requirement_ids"])
        plan = (PRODUCT_ROOT.parents[1] / '.mxagile/skills/verification-plan.md').read_text()
        self.assertIn("Mocketeer Handoff Debt Consumption", plan)
        self.assertIn("INFRASTRUCTURE_UNAVAILABLE", plan)
        self.assertIn("test_generation_hint", plan)

    def test_bad_baseline_duplicate_controls_dynamic_code_and_unknown_review(self):
        import copy
        source, render, body, code = self.fixture()
        mutations = []
        missing_review = copy.deepcopy(source)
        missing_review["screens"][0]["actions"][0]["static_review"]["result"] = "NOT_DERIVABLE"
        mutations.append(render(missing_review))
        mutations.append(render(source, body + '<button id="save" data-mx-action="ACT-SAVE">Duplicate</button>'))
        mutations.append(render(source, body, code + ';eval(dynamicCode);'))
        malformed = copy.deepcopy(source)
        malformed["screens"] = None
        mutations.append(render(malformed))
        for html in mutations:
            self.assertFalse(self.verifier.inspect_contract(html)["handoff_ready"])
        source["mockup"].update(revision=2, previous_revision=1)
        self.assertFalse(self.verifier.inspect_contract(render(source))["handoff_ready"])

    def test_unresolved_authority_and_wrong_flow_transition_block(self):
        contract, render, _, _ = self.fixture()
        contract["flows"] = [{"id": "FLOW-EDIT", "steps": [{"step_id": "STEP-START", "transitions": [{"to": "STEP-MISSING"}]}]}]
        self.assertFalse(self.verifier.inspect_contract(render(contract))["handoff_ready"])
        contract["flows"] = []
        contract["open_questions"] = [{"id": "Q-001", "blocks_implementation": True, "status": "OPEN"}]
        self.assertFalse(self.verifier.inspect_contract(render(contract))["handoff_ready"])


    def test_intentional_removal_and_change_need_exact_authority(self):
        import copy
        previous, render, body, code = self.fixture(38)
        for classification in ("INTENTIONALLY_CHANGED", "INTENTIONALLY_REMOVED"):
            with self.subTest(classification=classification):
                current = copy.deepcopy(previous)
                current["mockup"].update(revision=39, previous_revision=38)
                for action in current["screens"][0]["actions"]:
                    action["static_review"]["revision"] = 39
                markup = body
                if classification == "INTENTIONALLY_CHANGED":
                    current["screens"][0]["actions"][0]["negative_behavior"] = "explicitly denied outside own region"
                else:
                    current["screens"][0]["actions"].pop(0)
                    current["screens"][0]["interaction_states"][0]["effects"][0]["status"] = "SUPERSEDED"
                    markup = markup.replace('<button id="save" data-mx-action="ACT-SAVE" onclick="save()">Save</button>', '')
                current["decisions"] = [{"id": "DEC-CHANGE", "decision_status": "CONFIRMED", "authorizes": [{"source_id": "ACT-SAVE", "classification": classification}]}]
                current["preservation"]["functional_delta"] = [{"source_id": "ACT-SAVE", "classification": classification, "authority_refs": ["DEC-CHANGE"]}, {"source_id": "ACT-UNDO", "classification": "PRESERVED"}]
                self.assertTrue(self.verifier.inspect_contract(render(current, markup), render(previous))["handoff_ready"])
                current["decisions"][0]["authorizes"][0]["source_id"] = "ACT-UNRELATED"
                self.assertFalse(self.verifier.inspect_contract(render(current, markup), render(previous))["handoff_ready"])

    def test_missing_unexpectedly_and_unknown_never_pass(self):
        import copy
        previous, render, _, _ = self.fixture(38)
        for classification in ("MISSING_UNEXPECTEDLY", "UNKNOWN"):
            current = copy.deepcopy(previous)
            current["mockup"].update(revision=39, previous_revision=38)
            for action in current["screens"][0]["actions"]:
                action["static_review"]["revision"] = 39
            current["preservation"]["functional_delta"] = [{"source_id": "ACT-SAVE", "classification": classification}, {"source_id": "ACT-UNDO", "classification": "PRESERVED"}]
            self.assertFalse(self.verifier.inspect_contract(render(current), render(previous))["handoff_ready"])

    def test_partial_runtime_keeps_static_only_debt(self):
        import hashlib
        contract, render, _, _ = self.fixture()
        html = render(contract)
        runtime = {"execution_capability": True, "source_sha256": hashlib.sha256(html.encode()).hexdigest(), "revision": 1,
                   "run_ref": "RUN-partial-fixture", "observations": [{"action_ref": "ACT-SAVE", "role_ref": "ROLE-EDITOR", "scope": "own region", "state_ref": "STATE-EDIT", "effect_ref": "EFF-SAVE", "result": "PASS", "observation": "save seen"}]}
        report = self.verifier.inspect_contract(html, runtime=runtime)
        self.assertTrue(report["handoff_ready"])
        self.assertEqual(report["evidence_level"], "STATIC_ONLY")
        self.assertEqual(report["mockup_runtime_verification"], "NOT_OBSERVABLE")
        self.assertEqual(len(report["required_consumer_verification"]), 2)
        self.assertEqual(len(report["runtime_observations"]), 1)

    def test_reported_action_family_inventory_detects_anonymous_losses(self):
        import copy
        previous, render, body, code = self.fixture(38)
        families = ("MOVEMENT-CREATE", "MOVEMENT-EDIT", "MOVEMENT-DELETE", "MOVEMENT-CONFIRM", "MATRIX-EDIT",
                    "INTERNAL-TRANSFER", "NOTIFICATION", "MONTH-ROLLBACK", "YEAR-TRANSITION", "HR-IMPORT",
                    "SPECIAL-WITHDRAWAL", "EXPORT", "GOALS", "TEAM-MODE", "TEAM-CREATE", "TEAM-REMOVE",
                    "REGION-MANAGE", "CENTER-MANAGE", "HIERARCHY-TREE", "DEMO-SCOPE")
        for family in families:
            previous["screens"][0]["actions"][0]["action_id"] = "ACT-" + family
            old_markup = body.replace('data-mx-action="ACT-SAVE"', 'data-mx-action="ACT-' + family + '"')
            current = copy.deepcopy(previous)
            current["mockup"].update(revision=39, previous_revision=38)
            current["screens"][0]["actions"].pop(0)
            current["screens"][0]["actions"][0]["static_review"]["revision"] = 39
            current["preservation"]["functional_delta"] = [{"source_id": "ACT-" + family, "classification": "PRESERVED"}, {"source_id": "ACT-UNDO", "classification": "PRESERVED"}]
            markup = old_markup.replace('<button id="save" data-mx-action="ACT-' + family + '" onclick="save()">Save</button>', '')
            with self.subTest(family=family):
                report = self.verifier.inspect_contract(render(current, markup), render(previous, old_markup))
                self.assertTrue(any(issue["code"] == "MISSING_UNEXPECTEDLY" and issue["source_id"] == "ACT-" + family for issue in report["issues"]))
                self.assertFalse(report["handoff_ready"])


    def test_missing_binding_and_unclassified_custom_controls_block(self):
        import copy
        contract, render, body, code = self.fixture()
        current = copy.deepcopy(contract)
        current["screens"][0]["actions"][0]["implementation_evidence"]["binding_source"] = "let role = 'editor';"
        self.assertFalse(self.verifier.inspect_contract(render(current, body.replace(' onclick="save()"', '')))["handoff_ready"])
        for markup, script in ((body + '<div id="extra" contenteditable></div>', code),
                               (body + '<div id="extra">Custom</div>', code + ";document.getElementById('extra').addEventListener('click', save);"),
                               (body.replace('onclick="save()"', 'onclick="missing();save()"'), code)):
            self.assertFalse(self.verifier.inspect_contract(render(contract, markup, script))["handoff_ready"])
        binding = "document.getElementById('save').addEventListener('click', save)"
        current["screens"][0]["actions"][0]["implementation_evidence"]["binding_source"] = binding
        self.assertTrue(self.verifier.inspect_contract(render(current, body.replace(' onclick="save()"', ''), code + ';' + binding + ';'))["handoff_ready"])

    def test_nested_unknowns_orphans_and_failed_preservation_are_not_ready(self):
        import copy
        source, render, _, _ = self.fixture()
        for kind in ("persistence", "effect", "orphan", "preservation", "schema"):
            contract = copy.deepcopy(source)
            if kind == "persistence":
                contract["screens"][0]["actions"][0]["persistence"]["mode"] = "UNKNOWN"
            elif kind == "effect":
                contract["screens"][0]["interaction_states"][0]["effects"][0]["dependent_effects"] = ["UNKNOWN"]
            elif kind == "orphan":
                extra = copy.deepcopy(contract["screens"][0]["interaction_states"][0]["effects"][0])
                extra["effect_id"] = "EFF-PHANTOM"
                contract["screens"][0]["interaction_states"][0]["effects"].append(extra)
            elif kind == "preservation":
                contract["preservation"]["status"] = "FAILED"
            else:
                contract["schema_version"] = "999"
            with self.subTest(kind=kind):
                self.assertFalse(self.verifier.inspect_contract(render(contract))["handoff_ready"])


    def test_comment_string_or_nonexecutable_script_is_not_implementation(self):
        contract, render, _, code = self.fixture()
        for script in (code.replace("record.value = 'save';", "/* record.value = 'save'; */"),
                       code.replace("record.value = 'save';", 'let fake = "record.value = \'save\';";'),
                       code.replace("if (role !== 'editor') return;", "/* if (role !== 'editor') return; */"),
                       code.replace("if (role !== 'editor') return;", 'let fake = "if (role !== \'editor\') return;";')):
            self.assertFalse(self.verifier.inspect_contract(render(contract, script=script))["handoff_ready"])
        html = render(contract).replace('<script>', '<script type="text/template">', 1)
        self.assertFalse(self.verifier.inspect_contract(html)["handoff_ready"])
        html = render(contract).replace('<script>', '<script type="module">', 1)
        self.assertFalse(self.verifier.inspect_contract(html)["handoff_ready"])


if __name__ == "__main__":
    unittest.main()