"""Optional read-only reference checker; M365 performs the same review from source.

This is not a JavaScript interpreter or a business-authority resolver. STATIC_PASS
means declared static review plus checked references, never executable behavior.
"""
import argparse
import hashlib
import itertools
import json
import re
from html.parser import HTMLParser
from pathlib import Path


class Source(HTMLParser):
    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.ids, self.controls, self.scripts, self.contracts = {}, [], [], []
        self.target = None
        self.duplicate_ids = []
        self.external_scripts = False
        self.module_scripts = False
        self.feed(html)
        self.close()
        code = '\n'.join(''.join(script) for script in self.scripts)
        bound_ids = re.findall(r'''getElementById\(\s*['"]([^'"]+)['"]\s*\)\s*\.(?:addEventListener|on\w+)''', code)
        known_controls = {attrs.get('id') for _, attrs in self.controls}
        for identity in bound_ids:
            if identity in self.ids and identity not in known_controls:
                self.controls.append(('event-bound', self.ids[identity]))
                known_controls.add(identity)

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        identity = attrs.get('id')
        if identity:
            if identity in self.ids:
                self.duplicate_ids.append(identity)
            self.ids[identity] = attrs
        if tag == 'script':
            self.external_scripts |= bool(attrs.get('src'))
            self.target = []
            if identity == 'mocketeer-spec':
                self.contracts.append(self.target)
            elif attrs.get('type') in {None, '', 'text/javascript', 'application/javascript', 'module'}:
                self.scripts.append(self.target)
                self.module_scripts |= attrs.get('type') == 'module'
        if (tag in {'button', 'a', 'input', 'select', 'textarea'} and attrs.get('type') != 'hidden') or attrs.get('role') == 'button' or ('contenteditable' in attrs and attrs['contenteditable'] != 'false') or attrs.get('data-mx-action') or any(key.startswith('on') for key in attrs):
            self.controls.append((tag, attrs))

    def handle_data(self, text):
        if self.target is not None:
            self.target.append(text)

    def handle_endtag(self, tag):
        if tag == 'script':
            self.target = None


def functions(code):
    """Extract bounded traditional function bodies, skipping quoted braces/comments."""
    result = {}
    masked = re.sub(r'''"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`|/\*[\s\S]*?\*/|//[^\n]*''', lambda match: ' ' * len(match.group()), code)
    for match in re.finditer(r'\bfunction\s+(\w+)\s*\([^)]*\)\s*\{', masked):
        depth, pos, start = 1, match.end(), match.end()
        token = re.compile(r'''(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`|/\*[\s\S]*?\*/|//[^\n]*|[{}])''')
        for item in token.finditer(code, pos):
            value = item.group()
            depth += (1 if value == '{' else -1 if value == '}' else 0)
            if depth == 0:
                result[match.group(1)] = code[start:item.start()]
                break
    return result


def fragment_in(fragment, code):
    token = re.compile(r'''"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`|/\*[\s\S]*?\*/|//[^\n]*|[\w$]+|===|!==|==|!=|=>|[^\s]''')
    def tokens(text):
        return [item.group() for item in token.finditer(text) if not item.group().startswith(('//', '/*'))]
    needle, haystack = tokens(fragment or ''), tokens(code)
    return bool(needle) and any(haystack[index:index + len(needle)] == needle for index in range(len(haystack) - len(needle) + 1))


def unknown(value):
    if isinstance(value, dict):
        return any(unknown(item) for item in value.values())
    if isinstance(value, list):
        return any(unknown(item) for item in value)
    return value is None or value == 'UNKNOWN'


def actions(contract):
    return [action for screen in contract.get('screens', []) for action in screen.get('actions', []) if action.get('status') not in {'SUPERSEDED', 'REJECTED'}]


def effects(contract):
    return {effect['effect_id']: effect for screen in contract.get('screens', []) for state in screen.get('interaction_states', []) for effect in state.get('effects', []) if 'effect_id' in effect}


def functional_inventory(contract):
    effect_map = effects(contract)
    inventory = {}
    for action in actions(contract):
        semantic = {key: value for key, value in action.items() if key not in {'implementation_evidence', 'static_review', 'label', 'description', 'authority_refs'}}
        semantic['effect_semantics'] = [effect_map.get(ref) for ref in action.get('effect_refs', [])]
        inventory[action['action_id']] = semantic
    for flow in contract.get('flows', []):
        if flow.get('status') == 'SUPERSEDED':
            continue
        inventory[flow['id']] = {key: value for key, value in flow.items() if key not in {'name', 'description', 'layout'}}
        for step in flow.get('steps', []):
            inventory[step['step_id']] = {key: value for key, value in step.items() if key not in {'label', 'description', 'layout'}}
    return inventory


def authorized(contract, item):
    for entry in contract.get('decisions', []) + contract.get('sources', []):
        if entry.get('id') not in item.get('authority_refs', []):
            continue
        if entry.get('decision_status') != 'CONFIRMED' and entry.get('status') != 'CONFIRMED_BY_STAKEHOLDER':
            continue
        for grant in entry.get('authorizes', []):
            if all(grant.get(key) == item.get(key) for key in ('source_id', 'classification', 'replacement_ref')):
                return True
    return False


def inspect_contract(html, previous_html=None, runtime=None):
    try:
        return _inspect_contract(html, previous_html, runtime)
    except (AttributeError, KeyError, OSError, TypeError, ValueError):
        return {'handoff_ready': False, 'evidence_level': 'STATIC_ONLY',
                'static_contract_verification': 'NOT_DERIVABLE', 'mockup_runtime_verification': 'NOT_OBSERVABLE',
                'consumer_runtime_verification': 'NOT_VERIFIED', 'preservation': {'status': 'UNKNOWN'},
                'required_consumer_verification': [], 'issues': [{'code': 'HANDOFF_INCOMPLETE', 'source_id': 'malformed-contract'}]}


def _inspect_contract(html, previous_html=None, runtime=None):
    source = Source(html)
    issues = []
    def issue(code, ref):
        issues.append({'code': code, 'source_id': ref})
    report = {'handoff_ready': False, 'evidence_level': 'STATIC_ONLY', 'static_contract_verification': 'NOT_DERIVABLE',
              'mockup_runtime_verification': 'NOT_OBSERVABLE', 'consumer_runtime_verification': 'NOT_VERIFIED',
              'preservation': {'status': 'UNKNOWN', 'functional_delta': []},
              'required_consumer_verification': [], 'issues': issues,
              'verification_scope': 'DECLARED_STATIC_REVIEW_AND_SOURCE_REFERENCE_CHECKS'}
    if len(source.contracts) != 1 or source.ids.get('mocketeer-spec', {}).get('type') != 'application/json':
        issue('HANDOFF_INCOMPLETE', 'mocketeer-spec')
        return report
    try:
        contract = json.loads(''.join(source.contracts[0]))
        active = actions(contract)
        revision = contract['mockup']['revision']
        inventory = functional_inventory(contract)
    except (ValueError, KeyError, TypeError):
        issue('HANDOFF_INCOMPLETE', 'contract')
        return report
    if contract.get('schema_version') not in {1, '1', '1.0', '1.1'}:
        issue('HANDOFF_INCOMPLETE', 'unsupported-schema-version')
    if not active:
        issue('HANDOFF_INCOMPLETE', 'screens.actions')
    code = '\n'.join(''.join(script) for script in source.scripts)
    bodies = functions(code)
    all_ids = set(source.ids)
    for duplicate in source.duplicate_ids:
        issue('STATIC_DEFECT', duplicate)
    if source.module_scripts and any(any(key.startswith('on') for key in control) for _, control in source.controls):
        issue('STATIC_SUSPICIOUS', 'module-to-inline-binding')
    if source.external_scripts or re.search(r'\b(?:eval|Function|fetch|import)\s*\(|getElementById\(\s*[^\s\'\"]|querySelector\(\s*[^\s\'\"]', code):
        issue('STATIC_SUSPICIOUS', 'dynamic-or-external-code')
    for ref in re.findall(r'''(?:getElementById\(\s*['"]|querySelector\(\s*['"]#)([^'"]+)''', code):
        if ref not in all_ids:
            issue('STATIC_DEFECT', ref)
    native = {'if', 'for', 'while', 'switch', 'catch', 'function', 'Number', 'String', 'Boolean', 'parseInt', 'parseFloat', 'alert', 'confirm', 'setTimeout', 'setInterval'}
    inline_calls = ' '.join(value or '' for _, control in source.controls for key, value in control.items() if key.startswith('on'))
    for call in re.findall(r'(?<![\w.])\b(\w+)\s*\(', code + '\n' + inline_calls):
        if call not in bodies and call not in native:
            issue('NOT_DERIVABLE', call)
    role_ids = {role.get('id') for role in contract.get('roles', [])}
    screen_ids = {screen.get('id') for screen in contract.get('screens', [])}
    state_ids = {state.get('state_id') for screen in contract.get('screens', []) for state in screen.get('interaction_states', [])}
    permission_map = {item.get('id'): item for item in contract.get('permissions', [])}
    req_ids = {item.get('id') for item in contract.get('requirements', []) if item.get('status') in {'CONFIRMED_BY_SOURCE', 'CONFIRMED_BY_STAKEHOLDER'}}
    effect_map = effects(contract)
    action_ids = {action.get('action_id') for action in active}
    if len(action_ids) != len(active):
        issue('HANDOFF_INCOMPLETE', 'duplicate-action-id')
    action_fields = ('action_id', 'control_id', 'screen_ref', 'state_refs', 'trigger', 'actors', 'scope', 'preconditions', 'permission_refs', 'validation', 'effect_refs', 'persistence', 'history', 'undo', 'success', 'failure', 'navigation_targets', 'negative_behavior', 'req_refs', 'classification', 'static_review', 'implementation_evidence')
    effect_fields = ('required_action', 'entity', 'operation', 'scope', 'direct_effects', 'dependent_effects', 'history_audit', 'undo', 'derived_calculations', 'affected_screens', 'affected_states', 'source_ids')
    classified_controls = set()
    for action in active:
        ref = action.get('action_id', 'unknown-action')
        if any(key not in action or unknown(action[key]) for key in action_fields if key != 'implementation_evidence') or 'implementation_evidence' not in action:
            issue('HANDOFF_INCOMPLETE', ref)
            continue
        list_fields = ('state_refs', 'actors', 'preconditions', 'permission_refs', 'validation', 'effect_refs', 'navigation_targets', 'req_refs')
        if any(not isinstance(action[key], list) for key in list_fields) or any(not action[key] for key in ('trigger', 'scope', 'success', 'failure', 'negative_behavior')) or any(not isinstance(action[key], dict) or not action[key].get('mode') for key in ('persistence', 'history', 'undo')):
            issue('HANDOFF_INCOMPLETE', ref)
            continue
        control_id = action['control_id']
        classified_controls.add(control_id)
        control = source.ids.get(control_id)
        if not control or control.get('data-mx-action') != ref:
            issue('CONTRACT_ONLY', ref)
        if action['screen_ref'] not in screen_ids or not action['state_refs'] or not set(action['state_refs']) <= state_ids:
            issue('STATE_MISMATCH', ref)
        if not action['scope'] or not action['actors'] or not set(action['actors']) <= role_ids:
            issue('ROLE_MISMATCH', ref)
        if not action['req_refs'] or not set(action['req_refs']) <= req_ids:
            issue('AUTHORITY_REQUIRED', ref)
        if not action['permission_refs'] or not set(action['permission_refs']) <= set(permission_map) or any(not any(permission_map.get(p, {}).get('role_ref') == actor and permission_map[p].get('effect') == 'ALLOW' and permission_map[p].get('explicit') is True and permission_map[p].get('scope') == action['scope'] for p in action['permission_refs']) for actor in action['actors']):
            issue('ROLE_MISMATCH', ref)
        if action['static_review'].get('result') != 'STATIC_PASS' or action['static_review'].get('revision') != revision:
            issue('MOCKUP_VERIFICATION_REQUIRED', ref)
        for target in action['navigation_targets']:
            if target not in all_ids:
                issue('STATIC_DEFECT', target)
        if action['undo'].get('action_ref') and action['undo']['action_ref'] not in action_ids:
            issue('STATIC_DEFECT', ref + '.undo')
        category = action['classification']
        if category not in {'FUNCTIONAL', 'UI_ONLY', 'VISUAL_ONLY', 'INTENTIONALLY_INERT', 'NAVIGATION_ONLY'}:
            issue('HANDOFF_INCOMPLETE', ref)
        evidence = action['implementation_evidence']
        handler = evidence.get('handler')
        if category in {'INTENTIONALLY_INERT', 'VISUAL_ONLY'}:
            grant = {'source_id': ref, 'classification': category, 'authority_refs': action.get('authority_refs', [])}
            if not action.get('inert_reason') or not authorized(contract, grant):
                issue('AUTHORITY_REQUIRED', ref)
            bound_inert = re.search(r'''getElementById\(\s*['"]''' + re.escape(control_id) + r'''['"]\s*\)\s*\.(?:addEventListener|on\w+)''', code)
            if bound_inert or (control and (any(key.startswith('on') for key in control) or control.get('href') not in {None, '', '#'})):
                issue('BEHAVIOR_MISMATCH', ref)
        elif category == 'NAVIGATION_ONLY':
            if not control or control.get('href', '').lstrip('#') not in action['navigation_targets']:
                issue('STATIC_DEFECT', ref)
        else:
            if not handler or handler not in bodies or not bodies[handler].strip():
                issue('CONTRACT_ONLY', ref)
            event = {'click': 'click', 'input': 'input', 'change': 'change', 'submit': 'submit', 'dblclick': 'dblclick'}.get(action['trigger'])
            direct = control and event and re.search(r'\b' + re.escape(handler or 'MISSING') + r'\s*\(', control.get('on' + event, '') or '')
            binding = evidence.get('binding_source', '')
            delegated = event and handler and fragment_in(binding, code) and re.search(r'''getElementById\(\s*['"]''' + re.escape(control_id) + r'''['"]\s*\)\s*\.addEventListener\(\s*['"]''' + re.escape(event) + r'''['"]\s*,\s*''' + re.escape(handler) + r'\s*\)', binding)
            if not direct and not delegated:
                issue('MOCKUP_VERIFICATION_REQUIRED', ref)
            if not fragment_in(evidence.get('role_guard'), bodies.get(handler, '')):
                issue('ROLE_MISMATCH', ref)
        if not set(evidence.get('input_ids', [])) <= all_ids:
            issue('STATIC_DEFECT', ref + '.inputs')
        if category == 'FUNCTIONAL' and not action['effect_refs']:
            issue('HANDOFF_INCOMPLETE', ref + '.effects')
        for effect_ref in action['effect_refs']:
            effect = effect_map.get(effect_ref, {})
            if any(key not in effect or unknown(effect[key]) for key in effect_fields) or effect.get('operation') not in {'CREATE', 'UPDATE', 'DELETE', 'ARCHIVE', 'RESTORE', 'COMMIT', 'NONE'}:
                issue('HANDOFF_INCOMPLETE', effect_ref)
            if effect.get('scope') != action['scope'] or not set(effect.get('affected_states', [])) <= state_ids or not set(effect.get('affected_screens', [])) <= screen_ids or not set(effect.get('source_ids', [])) <= req_ids | {item.get('id') for item in contract.get('decisions', []) if item.get('decision_status') == 'CONFIRMED'}:
                issue('STATE_MISMATCH', effect_ref)
            if set(evidence.get('effect_sources', {})) - set(action['effect_refs']):
                issue('MOCKUP_ONLY', ref + '.effects')
            fragment = evidence.get('effect_sources', {}).get(effect_ref)
            if category not in {'INTENTIONALLY_INERT', 'VISUAL_ONLY'} and not fragment_in(fragment, bodies.get(handler, '')):
                issue('BEHAVIOR_MISMATCH', effect_ref)
            for actor, state in itertools.product(action['actors'], action['state_refs']):
                report['required_consumer_verification'].append({'action_ref': ref, 'role_ref': actor, 'scope': action['scope'], 'state_ref': state, 'effect_ref': effect_ref, 'expected_effect': effect, 'required_layers': ['MODEL', 'RUNTIME', 'FRONTEND']})
        if not action['effect_refs']:
            for actor, state in itertools.product(action['actors'], action['state_refs']):
                report['required_consumer_verification'].append({'action_ref': ref, 'role_ref': actor, 'scope': action['scope'], 'state_ref': state, 'effect_ref': None, 'expected_effect': category, 'required_layers': ['FRONTEND']})
    referenced_effects = {ref for action in active for ref in action.get('effect_refs', [])} | {ref for flow in contract.get('flows', []) for step in flow.get('steps', []) for ref in step.get('effect_refs', [])}
    for ref, effect in effect_map.items():
        if effect.get('status') not in {'SUPERSEDED', 'REJECTED'} and ref not in referenced_effects:
            issue('CONTRACT_ONLY', ref)
    for tag, control in source.controls:
        if control.get('id') not in classified_controls:
            issue('MOCKUP_ONLY', control.get('id', tag + ':missing-stable-id'))
    flow_schema = Path(__file__).resolve().parents[3] / '.mxagile/schemas/business-flow.schema.json'
    step_types = set(json.loads(flow_schema.read_text(encoding='utf-8-sig'))['definitions']['flow_step']['properties']['type']['enum']) if contract.get('flows') else set()
    for flow in contract.get('flows', []):
        if flow.get('status') == 'SUPERSEDED':
            continue
        step_ids = {step.get('step_id') for step in flow.get('steps', [])}
        if not step_ids or len(step_ids) != len(flow.get('steps', [])):
            issue('HANDOFF_INCOMPLETE', flow.get('id'))
        for step in flow.get('steps', []):
            if step.get('type') not in step_types:
                issue('HANDOFF_INCOMPLETE', step.get('step_id'))
            if step.get('type') == 'user_action':
                linked = next((item for item in active if item['action_id'] == step.get('action_ref')), {})
                if not linked or step.get('actor_role') not in linked.get('actors', []) or step.get('screen_ref') != linked.get('screen_ref'):
                    issue('ROLE_MISMATCH', step.get('step_id'))
                if not step.get('req_refs') or not set(step['req_refs']) <= req_ids:
                    issue('AUTHORITY_REQUIRED', step.get('step_id'))
            if step.get('action_ref') and step['action_ref'] not in action_ids or step.get('screen_ref') and step['screen_ref'] not in screen_ids:
                issue('STATIC_DEFECT', step.get('step_id'))
            for transition in step.get('transitions', []):
                target = transition.get('to')
                if not target or target not in step_ids:
                    issue('STATIC_DEFECT', target or step.get('step_id'))
        for terminal in [flow.get('result'), *flow.get('error_paths', [])]:
            if terminal and terminal not in step_ids:
                issue('STATIC_DEFECT', terminal)
    if contract.get('preservation', {}).get('status') != 'PASS':
        issue('MOCKUP_VERIFICATION_REQUIRED', 'preservation.status')
    delta = contract.get('preservation', {}).get('functional_delta', [])
    if previous_html:
        baseline_source = Source(previous_html)
        try:
            baseline = json.loads(''.join(baseline_source.contracts[0]))
            old_inventory = functional_inventory(baseline)
            if not actions(baseline) or contract['mockup'].get('previous_revision') != baseline['mockup']['revision'] or revision <= baseline['mockup']['revision'] or contract['mockup'].get('id') != baseline['mockup'].get('id'):
                raise ValueError('unbound baseline')
        except (KeyError, IndexError, TypeError, ValueError):
            issue('HANDOFF_INCOMPLETE', 'preservation.baseline')
            old_inventory = {}
        declared = {item.get('source_id'): item for item in delta}
        if len(declared) != len(delta) or not old_inventory or set(declared) != set(old_inventory):
            issue('HANDOFF_INCOMPLETE', 'preservation.functional_delta')
        for ref, old_value in old_inventory.items():
            item = declared.get(ref, {'source_id': ref, 'classification': 'UNKNOWN'})
            status = item.get('classification')
            same = inventory.get(ref) == old_value
            acceptable = status == 'PRESERVED' and same
            if status in {'INTENTIONALLY_CHANGED', 'INTENTIONALLY_REMOVED', 'SUPERSEDED'} and authorized(contract, item):
                acceptable = status == 'INTENTIONALLY_CHANGED' and ref in inventory and not same or status == 'INTENTIONALLY_REMOVED' and ref not in inventory or status == 'SUPERSEDED' and ref not in inventory and item.get('replacement_ref') in inventory
            if not acceptable:
                failure = 'MISSING_UNEXPECTEDLY' if ref not in inventory or not same else 'MOCKUP_VERIFICATION_REQUIRED' if status == 'UNKNOWN' else 'AUTHORITY_REQUIRED'
                issue(failure, ref)
            report['preservation']['functional_delta'].append({**item, 'verified': bool(acceptable)})
    elif revision != 1 or contract['mockup'].get('previous_revision'):
        issue('HANDOFF_INCOMPLETE', 'preservation.baseline')
    preservation_codes = {'MISSING_UNEXPECTEDLY', 'AUTHORITY_REQUIRED'}
    if previous_html:
        preservation_codes |= {'CONTRACT_ONLY', 'STATE_MISMATCH', 'ROLE_MISMATCH', 'STATIC_DEFECT', 'BEHAVIOR_MISMATCH'}
    failed_preservation = contract.get('preservation', {}).get('status') == 'FAILED' or any(item['code'] in preservation_codes for item in issues)
    unknown_preservation = any(str(item['source_id']).startswith('preservation.') for item in issues) or any(item.get('classification') == 'UNKNOWN' for item in delta)
    report['preservation']['status'] = 'FAILED' if failed_preservation else 'UNKNOWN' if unknown_preservation else 'PASS'
    for item in contract.get('open_questions', []) + contract.get('conflicts', []) + contract.get('assumptions', []):
        if item.get('blocks_implementation') and item.get('status') not in {'RESOLVED', 'REJECTED'}:
            issue('AUTHORITY_REQUIRED', item.get('id', 'unresolved-question'))
    static_issues = list(issues)
    if runtime:
        expected = hashlib.sha256(html.encode('utf-8')).hexdigest()
        bound = runtime.get('execution_capability') is True and runtime.get('source_sha256') == expected and runtime.get('revision') == revision and runtime.get('run_ref')
        coverage_fields = ('action_ref', 'role_ref', 'scope', 'state_ref', 'effect_ref')
        observations = {tuple(item.get(key) for key in coverage_fields): item for item in runtime.get('observations', [])}
        expected_coverage = {tuple(item.get(key) for key in coverage_fields) for item in report['required_consumer_verification']}
        category_by_action = {item['action_id']: item['classification'] for item in active}
        if bound:
            report['runtime_observations'] = runtime['observations']
        if not bound:
            issue('MOCKUP_VERIFICATION_REQUIRED', 'runtime.binding')
        elif any(item.get('result') == 'DEFECT' for item in observations.values()):
            report['mockup_runtime_verification'] = 'DEFECT'
            issue('BEHAVIOR_MISMATCH', 'runtime')
        elif expected_coverage == set(observations) and len(observations) == len(runtime.get('observations', [])) and all(item.get('result') == ('INTENTIONALLY_INERT' if category_by_action[item['action_ref']] in {'INTENTIONALLY_INERT', 'VISUAL_ONLY'} else 'PASS') and item.get('observation') for item in observations.values()):
            report['mockup_runtime_verification'] = 'INTENTIONALLY_INERT' if all(item['result'] == 'INTENTIONALLY_INERT' for item in observations.values()) else 'PASS'
            report['evidence_level'] = 'MOCKUP_RUNTIME_VERIFIED'
            report['runtime_evidence_origin'] = 'EXTERNAL_HARNESS'
    report['static_contract_verification'] = 'STATIC_DEFECT' if static_issues else 'STATIC_PASS'
    if static_issues and all(item['code'] in {'NOT_DERIVABLE', 'STATIC_SUSPICIOUS', 'MOCKUP_VERIFICATION_REQUIRED'} for item in static_issues):
        report['static_contract_verification'] = 'STATIC_SUSPICIOUS'
    report['handoff_ready'] = not issues
    return report


def build_proof_points(contract, report, requirement_map, role_map):
    """Produce TC-schema candidates from intake-validated mappings, never from HTML.

    The consumer owns validation/acceptance of the supplied source-to-canonical
    mappings and ACs, ID allocation, TC activation and later VPL materialization.
    """
    if not report.get('handoff_ready'):
        raise ValueError('HANDOFF_INCOMPLETE')
    action_map = {item['action_id']: item for item in actions(contract)}
    points = []
    for row in report['required_consumer_verification']:
        action = action_map[row['action_ref']]
        requirements = [requirement_map.get(ref) for ref in action['req_refs']]
        if not requirements or any(not isinstance(ref, str) or not re.fullmatch(r'REQ-\d{3,}', ref) for ref in requirements)         or not isinstance(role_map.get(row['role_ref']), str) or not role_map[row['role_ref']].strip():
            raise ValueError('AUTHORITY_REQUIRED: intake-validated mappings required')
        effect = row['expected_effect']
        operation = effect.get('operation', 'EXECUTE') if isinstance(effect, dict) else 'EXECUTE'
        points.append({'id': f'PP-{len(points) + 1:03d}',
                       'claim': f"{role_map[row['role_ref']]}: {row['action_ref']} in {row['scope']} / {row['state_ref']} produces {json.dumps(effect, sort_keys=True)}",
                       'role': role_map[row['role_ref']], 'operation': operation,
                       'authorization_disposition': 'REQUIRED', 'data_state': 'any',
                       'required_layers': row['required_layers'], 'optional_layers': [],
                       'security_dimensions': ['AUTHORIZATION', 'DATA_SCOPE'] if 'RUNTIME' in row['required_layers'] else ['VISIBILITY'],
                       'traceability': {'requirement_ids': list(dict.fromkeys(requirements)),
                                        'design_contract_elements': [row['action_ref'], row['role_ref'], row['state_ref'], *([row['effect_ref']] if row['effect_ref'] else [])]},
                       'notes': json.dumps({'scope': row['scope'], 'state_ref': row['state_ref'], 'persistence': action['persistence'], 'history': action['history'], 'undo': action['undo'], 'success': action['success'], 'failure': action['failure'], 'negative_behavior': action['negative_behavior'], 'source_revision': contract['mockup']['revision']}, sort_keys=True)})
    return points


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('html', type=Path)
    parser.add_argument('--previous', type=Path)
    args = parser.parse_args()
    report = inspect_contract(args.html.read_text(encoding='utf-8-sig'), args.previous.read_text(encoding='utf-8-sig') if args.previous else None)
    print(json.dumps(report, indent=2))
    return 0 if report['handoff_ready'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
