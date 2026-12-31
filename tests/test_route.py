"""C.1/C.3: immutable routes and stage submissions share the task journal."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest

from buildbible.onboarding.adopt import adopt_project
from buildbible.onboarding import changes
from buildbible.onboarding import checks
from buildbible.onboarding.route import route_state, set_route, stage_target, stage_of
from buildbible.tracks.service import ProductionTracks, TrackLink


def snapshot(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob('*') if p.is_file()}


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.delenv('BUILDBIBLE_TRACKS_DIR', raising=False)
    monkeypatch.setattr(Path, 'home', classmethod(lambda cls: tmp_path / 'home'))
    product = tmp_path / 'product'
    product.mkdir()
    (product / 'TASKS.md').write_text('- [ ] **T1 Continue.**\n', encoding='utf-8')
    companion = tmp_path / 'companion'
    adopt_project(product, companion, db_path=tmp_path / 'bb.db')
    return product, companion


def rail(companion, ident='custom', title='Review', with_middle=False):
    folder = companion / 'rails'
    folder.mkdir(exist_ok=True)
    stages = [{'id': 'first', 'title': title, 'needs': ['review'], 'outputs': ['note'],
               'evidence_types': ['manual_review']}]
    if with_middle:
        stages.append({'id': 'middle', 'title': 'Extra work', 'requires': ['first'],
                       'evidence_types': ['manual_review']})
    stages.append({'id': 'finish', 'title': 'Accept', 'requires': [stages[-1]['id']],
                   'terminal': True, 'evidence_types': ['owner_acceptance']})
    data = {'schema_version': 'bb.track/1', 'id': ident, 'title': title, 'stages': stages}
    (folder / f'{ident}.json').write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    return data


def result(companion, stage, by='owner'):
    return changes._record(companion, by, 'result', stage_target(stage), 'Reviewed',
                           state={'known': True, 'head': 'test-revision', 'changes': None})


def accept(companion, stage):
    submitted = result(companion, stage)
    changes.record_owner_event(companion, 'accept', stage_target(stage), 'Accepted', ref=submitted['id'])
    return submitted


def test_unset_route_is_clear_and_does_not_write(project):
    product, companion = project
    before = snapshot(companion)
    state = route_state(companion)
    assert state['status'] == 'unset' and state['plan'] is None
    assert state['stages'] == [] and state['current'] == [] and state['done'] is False
    assert 'не задан' in state['message']
    assert snapshot(companion) == before


def test_builtin_route_is_pinned_ordered_and_only_first_stage_is_open(project):
    product, companion = project
    before = snapshot(product)
    state = set_route(companion, 'owner', 'Build the application', ['software'])
    expected = ProductionTracks().preview('Build the application', ['software'])
    assert [s['id'] for s in state['stages']] == [s['id'] for s in expected['stages']]
    assert state['current'] == [expected['stages'][0]['id']]
    assert [s['status'] for s in state['stages']] == ['open'] + ['waiting'] * (len(state['stages']) - 1)
    stored = companion / 'route' / f"{state['plan']}.json"
    raw = stored.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == state['plan']
    assert json.loads(raw) == expected
    assert state['route_event']['by'] == 'owner' and not state['done']
    assert snapshot(product) == before
    assert not (companion / 'route' / 'state.json').exists()


def test_cross_track_order_and_blocking_use_explicit_links(project):
    _, companion = project
    state = set_route(companion, 'owner', 'Film with an application', ['software', 'film'],
                      [TrackLink(from_stage='software:tests', to_stage='film:storyboard')])
    stages = {s['id']: s for s in state['stages']}
    order = list(stages)
    assert order.index('software:tests') < order.index('film:storyboard')
    assert 'software:tests' in stages['film:storyboard']['requires']
    assert 'software:tests' in stages['film:storyboard']['blocked_by']
    assert state['done'] is False


def test_custom_route_is_additive_and_repeated_set_reuses_content(project):
    _, companion = project
    rail(companion)
    a = set_route(companion, 'owner', 'My process', ['custom', 'software'])
    path = companion / 'route' / f"{a['plan']}.json"
    before = path.stat().st_mtime_ns
    b = set_route(companion, 'owner', 'My process', ['custom', 'software'])
    assert a['plan'] == b['plan'] and a['route_event']['id'] != b['route_event']['id']
    assert path.stat().st_mtime_ns == before
    assert len(list((companion / 'route').glob('*.json'))) == 1
    assert len(b['history']) == 2
    assert {s['track_id'] for s in b['stages']} == {'custom', 'software'}


def test_progress_uses_shared_work_and_decisions_are_result_scoped(project):
    _, companion = project
    rail(companion)
    set_route(companion, 'owner', 'Work', ['custom'])
    target = stage_target('custom:first')
    changes.record_agent_event(companion, 'builder', 'take', target, 'Started')
    assert route_state(companion)['stages'][0]['status'] == 'in_work'
    submitted = result(companion, 'custom:first', 'agent:builder')
    state = route_state(companion)['stages'][0]
    assert state['status'] == 'submitted' and state['work']['verdict'] == 'not_checked'
    changes.record_owner_event(companion, 'return', target, 'More detail', ref=submitted['id'])
    assert route_state(companion)['stages'][0]['status'] == 'in_work'
    # A revision from the same assigned actor isolates the result-ID rule.
    # A different actor now requires explicit owner handoff (tested separately).
    newer = result(companion, 'custom:first', 'agent:builder')
    changes.record_owner_event(companion, 'accept', target, 'Old decision', ref=submitted['id'])
    assert route_state(companion)['stages'][0]['status'] == 'submitted'
    changes.record_owner_event(companion, 'accept', target, 'Accept new', ref=newer['id'])
    state = route_state(companion)
    assert state['accepted'] == ['custom:first'] and state['current'] == ['custom:finish']
    assert state['done'] is False
    accept(companion, 'custom:finish')
    assert route_state(companion)['done'] is True


def test_manual_evidence_is_visible_but_never_an_automatic_pass(project):
    _, companion = project
    rail(companion)
    set_route(companion, 'owner', 'Manual work', ['custom'])
    changes._record(companion, 'owner', 'evidence', stage_target('custom:first'), 'Looked personally',
                    evidence='manual-example', evidence_kind='manual')
    assert route_state(companion)['stages'][0]['status'] == 'in_work'
    result(companion, 'custom:first')
    state = route_state(companion)['stages'][0]
    assert state['work']['verdict'] == 'not_checked' and state['work']['manual_evidence_count'] == 1


def test_switch_keeps_identity_acceptance_and_removed_stages_in_history(project):
    _, companion = project
    rail(companion)
    first = set_route(companion, 'owner', 'Original', ['custom'])
    accept(companion, 'custom:first')
    accept(companion, 'custom:finish')
    changed = rail(companion, title='Revised description', with_middle=True)
    second = set_route(companion, 'owner', 'Changed', ['custom'])
    assert second['plan'] != first['plan']
    assert 'custom:first' in second['accepted'] and 'custom:finish' in second['accepted']
    assert second['current'] == ['custom:middle']
    # C.1 explicitly preserves acceptance by qualified ID, not definition hash.
    assert second['done'] is True
    third = set_route(companion, 'owner', 'Different route', ['software'])
    assert third['done'] is False and third['accepted'] == []
    removed = {s['id']: s for s in third['removed_stages']}
    assert removed['custom:first']['status'] == 'accepted'
    assert removed['custom:first']['title'] == changed['stages'][0]['title']
    assert len(third['history']) == 3
    assert len(list((companion / 'route').glob('*.json'))) == 3


@pytest.mark.parametrize('by', ['agent:builder', 'agent:owner', '', 'OWNER', None])
def test_agent_cannot_assign_route_and_rejection_writes_nothing(project, by):
    _, companion = project
    before = snapshot(companion)
    with pytest.raises(ValueError, match='owner|владел'):
        set_route(companion, by, 'Not allowed', ['software'])
    assert snapshot(companion) == before


def test_invalid_custom_track_never_replaces_last_route(project):
    _, companion = project
    saved = set_route(companion, 'owner', 'Valid', ['software'])
    rail(companion, 'software')
    with pytest.raises(ValueError, match='Duplicate'):
        set_route(companion, 'owner', 'Conflicting custom ID', ['software'])
    assert route_state(companion)['plan'] == saved['plan']


def test_restart_reads_saved_plan_not_mutated_catalog(project):
    _, companion = project
    rail(companion)
    saved = set_route(companion, 'owner', 'Saved', ['custom'])
    (companion / 'rails' / 'custom.json').unlink()
    code = 'import json,sys; from buildbible.onboarding.route import route_state; print(json.dumps(route_state(sys.argv[1])))'
    child = subprocess.run([sys.executable, '-c', code, str(companion)], capture_output=True, text=True, timeout=20)
    assert child.returncode == 0, child.stderr
    assert json.loads(child.stdout)['plan'] == saved['plan']
    assert len(json.loads(child.stdout)['stages']) == 2


def test_corrupt_plan_or_journal_fails_closed(project):
    _, companion = project
    rail(companion)
    saved = set_route(companion, 'owner', 'Saved', ['custom'])
    plan = companion / 'route' / f"{saved['plan']}.json"
    original = plan.read_bytes()
    plan.write_bytes(original + b' ')
    with pytest.raises(ValueError, match='hash|SHA|поврежд'):
        route_state(companion)
    plan.write_bytes(original)
    with (companion / 'events' / 'events.jsonl').open('ab') as stream:
        stream.write(b'NOT JSON\n')
    with pytest.raises(ValueError, match='journal|Журнал|журнал'):
        route_state(companion)


def test_same_plan_concurrent_writers_publish_complete_plans(project):
    _, companion = project
    rail(companion)
    with ThreadPoolExecutor(max_workers=4) as pool:
        result_states = list(pool.map(lambda _: set_route(companion, 'owner', 'Same', ['custom']), range(4)))
    assert len({s['plan'] for s in result_states}) == 1
    final = route_state(companion)
    assert len(final['history']) == 4
    assert len(list((companion / 'route').glob('*.json'))) == 1


@pytest.mark.requires_windows
@pytest.mark.skipif(os.name != 'nt', reason='the extended-length path prefix exists only on Windows')
def test_extended_length_resolve_result_is_not_an_escape(project, monkeypatch):
    # Windows resolve() can return the same file as //?/D:/... while another thread is
    # creating it; that is the same place, not a path outside the companion.
    _, companion = project
    real = Path.resolve

    def extended(self, *args, **kwargs):
        found = real(self, *args, **kwargs)
        return Path('\\\\?\\' + str(found)) if self.name == 'events.jsonl' else found

    monkeypatch.setattr(Path, 'resolve', extended)
    rail(companion)
    assert set_route(companion, 'owner', 'Same', ['custom'])['status'] == 'active'


def test_route_change_uses_shared_label_and_agent_ack(project):
    _, companion = project
    state = set_route(companion, 'owner', 'Visible change', ['software'])
    pending = changes.pending(companion, 'observer')
    text = changes.render_changes(pending, 'observer')
    assert 'маршрут проекта задан' in text and 'Visible change' in text
    changes.ack(companion, 'observer', [state['route_event']['id']], 'acknowledged')
    assert not changes.pending(companion, 'observer')


@pytest.mark.parametrize('qualified', ['custom:first', 'alpha_2:beta_3'])
def test_stage_id_mapping_is_reversible(qualified):
    assert stage_of(stage_target(qualified)) == qualified


@pytest.mark.parametrize('qualified', ['../escape:x', 'custom:x\n', 'a.b:c', 'a:b:c', 'a:' + 'z' * 90])
def test_invalid_or_unrepresentable_stage_target_is_rejected(qualified):
    with pytest.raises(ValueError):
        stage_target(qualified)


if os.name != 'nt':
    @pytest.mark.parametrize('name', ['rails', 'route'])
    def test_linked_store_outside_companion_is_rejected(project, tmp_path, name):
        _, companion = project
        outside = tmp_path / 'outside'
        outside.mkdir()
        (companion / name).symlink_to(outside, target_is_directory=True)
        with pytest.raises(ValueError):
            set_route(companion, 'owner', 'Must not escape', ['software'])
        assert list(outside.iterdir()) == []


def commit_product(product):
    subprocess.run(['git', 'init', '-q', str(product)], check=True, capture_output=True)
    subprocess.run(['git', '-C', str(product), 'add', '.'], check=True, capture_output=True)
    subprocess.run(['git', '-C', str(product), '-c', 'user.name=BuildBible tests',
                    '-c', 'user.email=tests@example.invalid', 'commit', '-qm', 'Fixture'],
                   check=True, capture_output=True)


def test_submit_manual_stage_follows_shared_work_and_soft_evidence_gaps(project):
    from buildbible.onboarding import route, work

    product, companion = project
    commit_product(product)
    rail(companion)
    before = snapshot(product)
    route.set_route(companion, 'owner', 'Manual route', ['custom'])
    target = stage_target('custom:first')
    assert route.route_state(companion)['stages'][0]['status'] == 'open'
    work.record_manual_work(companion, target, 'take', 'Working on the stage')
    assert route.route_state(companion)['stages'][0]['status'] == 'in_work'
    work.record_manual_work(companion, target, 'evidence', 'Checked the result personally')
    submitted = route.submit_stage(companion, 'owner', 'custom:first', 'Ready for review',
                                   'https://example.invalid/review')
    stage = route.route_state(companion)['stages'][0]
    assert stage['status'] == 'submitted'
    assert submitted['by'] == 'owner' and submitted['actor_type'] == 'human'
    assert stage['work']['result']['id'] == submitted['id']
    assert stage['work']['result']['link'] == 'https://example.invalid/review'
    assert stage['work']['manual_evidence_count'] == 1
    assert stage['work']['verdict'] == 'not_checked'
    assert stage['present_evidence_types'] == []
    # A manual observation is evidence, but without a kind named by its author it
    # proves no declared review/document/report. Never infer domain types.
    assert stage['missing_evidence_types'] == ['manual_review']
    changes.record_owner_event(companion, 'accept', target, 'Accepted with the gap visible',
                               ref=submitted['id'])
    state = route.route_state(companion)
    assert state['accepted'] == ['custom:first']
    assert state['current'] == ['custom:finish'] and not state['done']
    final = route.submit_stage(companion, 'owner', 'custom:finish', 'Finished')
    changes.record_owner_event(companion, 'accept', stage_target('custom:finish'), 'Accepted',
                               ref=final['id'])
    assert route.route_state(companion)['done'] is True
    assert snapshot(product) == before


def test_submit_agent_stage_uses_executed_checks_and_exact_evidence_kinds(project):
    from buildbible.onboarding import route, work

    product, companion = project
    commit_product(product)
    data = rail(companion)
    data['stages'][0]['evidence_types'] = ['automated', 'manual', 'document']
    (companion / 'rails' / 'custom.json').write_text(json.dumps(data), encoding='utf-8')
    set_route(companion, 'owner', 'Verified route', ['custom'])
    target = stage_target('custom:first')
    stage = route_state(companion)['stages'][0]
    assert stage['present_evidence_types'] == []
    assert stage['missing_evidence_types'] == ['automated', 'manual', 'document']
    work.take(companion, 'builder', target)
    command = [sys.executable, '-c', "print('checked')"]
    checks.approve(companion, argv=command)
    check = work.run_check(companion, 'builder', target, command)
    assert check['exit'] == 0
    work.record_manual_work(companion, target, 'evidence', 'Also inspected personally',
                            evidence_type='manual')
    submitted = route.submit_stage(companion, 'agent:builder', 'custom:first', 'Checks passed',
                                   evidence_type='document')
    stage = route_state(companion)['stages'][0]
    assert submitted['by'] == 'agent:builder' and submitted['target'] == target
    assert stage['status'] == 'submitted' and stage['work']['verdict'] == 'checks_passed'
    assert stage['work']['checks_on_result'] == 1
    assert stage['present_evidence_types'] == ['manual', 'document']
    assert stage['missing_evidence_types'] == ['automated']


def test_submit_requires_current_acceptance_and_new_result_needs_new_decision(project):
    from buildbible.onboarding import route

    _, companion = project
    rail(companion)
    set_route(companion, 'owner', 'Work', ['custom'])
    before = snapshot(companion)
    with pytest.raises(ValueError, match='[Сс]начала примите.*custom:first'):
        route.submit_stage(companion, 'agent:builder', 'custom:finish', 'Too early')
    assert snapshot(companion) == before
    first = route.submit_stage(companion, 'agent:builder', 'custom:first', 'First attempt')
    target = stage_target('custom:first')
    changes.record_owner_event(companion, 'accept', target, 'Accepted', ref=first['id'])
    changes.record_owner_event(companion, 'return', target, 'Needs more work', ref=first['id'])
    assert route_state(companion)['stages'][0]['status'] == 'in_work'
    with pytest.raises(ValueError, match='[Сс]начала примите'):
        route.submit_stage(companion, 'owner', 'custom:finish', 'Still blocked')
    second = route.submit_stage(companion, 'agent:builder', 'custom:first', 'Second attempt')
    changes.record_owner_event(companion, 'accept', target, 'Stale acceptance', ref=first['id'])
    assert route_state(companion)['stages'][0]['status'] == 'submitted'
    with pytest.raises(ValueError, match='[Сс]начала примите'):
        route.submit_stage(companion, 'owner', 'custom:finish', 'Cannot use stale acceptance')
    changes.record_owner_event(companion, 'accept', target, 'Accept latest', ref=second['id'])
    final = route.submit_stage(companion, 'owner', 'custom:finish', 'Now allowed')
    assert final['target'] == stage_target('custom:finish')


@pytest.mark.parametrize('stage', ['custom:unknown', 'missing:first', '../escape:x', 'custom:first\n'])
def test_submit_rejects_unknown_or_invalid_stage_without_writing(project, stage):
    from buildbible.onboarding import route

    _, companion = project
    rail(companion)
    set_route(companion, 'owner', 'Work', ['custom'])
    before = snapshot(companion)
    with pytest.raises(ValueError):
        route.submit_stage(companion, 'owner', stage, 'Invalid')
    assert snapshot(companion) == before


@pytest.mark.parametrize('by', ['', None, 'builder', 'OWNER', 'agent:', 'agent:bad/name', 'agent:x\n'])
def test_submit_rejects_invalid_actor_without_writing(project, by):
    from buildbible.onboarding import route

    _, companion = project
    rail(companion)
    set_route(companion, 'owner', 'Work', ['custom'])
    before = snapshot(companion)
    with pytest.raises(ValueError):
        route.submit_stage(companion, by, 'custom:first', 'Invalid')
    assert snapshot(companion) == before


def test_submit_without_route_or_with_invalid_summary_writes_nothing(project):
    from buildbible.onboarding import route

    _, companion = project
    before = snapshot(companion)
    with pytest.raises(ValueError, match='[Мм]аршрут.*не задан'):
        route.submit_stage(companion, 'owner', 'custom:first', 'No route')
    assert snapshot(companion) == before
    rail(companion)
    set_route(companion, 'owner', 'Work', ['custom'])
    before = snapshot(companion)
    for by in ['owner', 'agent:builder']:
        for text in ['', '   ', None, 'x' * 20001]:
            with pytest.raises(ValueError):
                route.submit_stage(companion, by, 'custom:first', text)
        with pytest.raises(ValueError):
            route.submit_stage(companion, by, 'custom:first', 'Bad link', 'file:///private')
    assert snapshot(companion) == before


def test_a_task_with_a_stage_that_is_not_in_the_route_is_told_which_there_are(project):
    from buildbible.onboarding.work import take

    _, companion = project
    with pytest.raises(ValueError, match='Маршрут пуст.*необязательно'):
        take(companion, 'builder', 'T1', stage='custom:first')
    rail(companion)
    set_route(companion, 'owner', 'Work', ['custom'])
    with pytest.raises(ValueError, match='нет этапа .third.*custom:first «Review».*необязательно'):
        take(companion, 'builder', 'T1', stage='third')
    assert take(companion, 'builder', 'T1', stage='custom:first')['task_stage'] == 'custom:first'
