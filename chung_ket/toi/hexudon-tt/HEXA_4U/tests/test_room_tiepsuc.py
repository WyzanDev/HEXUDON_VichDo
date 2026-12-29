"""Tests for the room adapter to the bundled Tiếp Sức (tiepsuc) planner."""

import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
ROOM = ROOT / 'room'
SCRIPT = ROOM / 'solver' / 'tiepsuc.py'


def adapter():
    spec = importlib.util.spec_from_file_location('room_tiepsuc_test', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_should_emit_all_branches():
    should_emit = adapter().should_emit
    assert should_emit({'event': 'done'}, 0, -1)
    assert not should_emit({'event': 'done'}, 0, 0)
    assert should_emit({'event': 'done'}, 1, 0)
    assert should_emit({'event': 'cp', 'stage': 'greedy'}, 0, -1)
    assert should_emit({'event': 'cp', 'stage': 'continuation'}, 0, -1)
    assert should_emit({'event': 'cp', 'stage': 'coordinated'}, 0, -1)
    assert should_emit({'event': 'cp', 'stage': 'route_pool'}, 0, -1)
    assert not should_emit({'event': 'cp', 'stage': 'other'}, 0, -1)
    assert not should_emit({'event': 'cp', 'stage': 'greedy'}, 1, -1)
    assert not should_emit({'event': 'cp', 'stage': 'greedy'}, 0, 0)
    assert not should_emit({'event': 'unknown'}, 0, -1)


def test_memory_inputs_day_zero_and_nomatch():
    module = adapter()
    assert module.memory_inputs({}, 0, []) == (set(), [], None, 'day0')
    assert module.memory_inputs({'days': {}}, 1, []) == (set(), None, None, 'nomatch')
    mem = {'days': {'0': {'base': {}, 'candidates': [{'end_agents': [[0, 1, 2]], 'brands': [3]}]}}}
    assert module.memory_inputs(mem, 1, [[0, 2, 2]]) == (set(), None, None, 'nomatch')


def test_memory_inputs_match_without_continuation():
    module = adapter()
    agents = [[0, 9, 5]]
    mem = {'days': {'0': {'base': {'brands': [1], 'history': []}, 'candidates': [
        {'end_agents': agents, 'brands': [2], 'traffic': {'4': 3}, 'continuation': None, 'tier': 1}]}}}
    assert module.memory_inputs(mem, 1, agents) == ({1, 2}, [{'4': 3}], None, 'matched')


def test_memory_inputs_continuation_and_wrong_day():
    module = adapter()
    agents = [[1, 7, 4]]
    base = {'brands': [10], 'history': [{'1': 1}, {'2': 1}]}
    good = {'end_agents': agents, 'brands': [20], 'traffic': {'3': 2}, 'continuation': {'day': 1, 'actions': []}, 'tier': 0}
    mem = {'days': {'0': {'base': base, 'candidates': [good]}}}
    assert module.memory_inputs(mem, 1, agents) == ({10, 20}, [{'2': 1}, {'3': 2}], good['continuation'], 'matched')
    good['continuation'] = {'day': 7, 'actions': []}
    assert module.memory_inputs(mem, 1, agents) == ({10, 20}, [{'2': 1}, {'3': 2}], None, 'matched')


def test_memory_inputs_continuation_precedes_tier_then_latest():
    module = adapter()
    agents = [[0, 8, 3]]
    candidates = [
        {'end_agents': agents, 'brands': [1], 'traffic': {}, 'continuation': None, 'tier': 99},
        {'end_agents': agents, 'brands': [2], 'traffic': {}, 'continuation': {'day': 1}, 'tier': 1},
        {'end_agents': agents, 'brands': [3], 'traffic': {}, 'continuation': {'day': 1}, 'tier': 2},
        {'end_agents': agents, 'brands': [4], 'traffic': {}, 'continuation': {'day': 1}, 'tier': 2},
    ]
    mem = {'days': {'0': {'base': {'brands': [], 'history': None}, 'candidates': candidates}}}
    assert module.memory_inputs(mem, 1, agents) == ({4}, [{}], {'day': 1}, 'matched')


def test_memory_inputs_ignore_refueler_fuel_but_not_patrol_fuel():
    module = adapter()
    predicted = [[0, 8, 3], [1, 9, 100]]
    mem = {'days': {'0': {'base': {'brands': [], 'history': []}, 'candidates': [
        {'end_agents': predicted, 'brands': [2], 'traffic': {}, 'continuation': None, 'tier': 0}]}}}
    assert module.memory_inputs(mem, 1, [[0, 8, 3], [1, 9, 0]])[3] == 'matched'
    assert module.memory_inputs(mem, 1, [[0, 8, 2], [1, 9, 100]])[3] == 'nomatch'
    assert module.memory_inputs(mem, 1, [[0, 8, 3], [1, 10, 100]])[3] == 'nomatch'


def test_memory_inputs_null_history_after_later_day_uses_only_candidate_traffic():
    module = adapter()
    agents = [[0, 8, 3]]
    mem = {'days': {'1': {'base': {'brands': [1], 'history': None}, 'candidates': [
        {'end_agents': agents, 'brands': [2], 'traffic': {'5': 1}, 'continuation': None, 'tier': 0}]}}}
    assert module.memory_inputs(mem, 2, agents) == ({1, 2}, [{'5': 1}], None, 'matched')


def test_corrupt_memory_loads_empty_and_atomic_save_round_trips(tmp_path):
    module = adapter()
    path = tmp_path / 'memory.json'
    path.write_text('{broken', encoding='utf-8')
    empty = module.load_memory(path, 'game', {'field': 1})
    assert empty == module.empty_memory('game', {'field': 1})
    mem = dict(empty)
    mem['days'] = {'0': {'base': {'brands': [4]}, 'candidates': []}}
    module.save_memory(path, mem)
    assert module.load_memory(path, 'game', {'field': 1}) == mem
    assert not Path(str(path) + '.tmp').exists()


def _synthetic_state(day=0, agents=None):
    sample = json.loads((ROOT / 'examples' / 'snapshot.json').read_text(encoding='utf-8'))
    state = {'schema_version': 'hexudon.snapshot/v1', 'game_id': 'tiepsuc-local-test', 'responses': {}}
    for name in ('config', 'board', 'day', 'state'):
        state['responses'][name] = {'ok': True, 'status': 200,
                                    'data': json.loads(json.dumps(sample['responses'][name]['data']))}
    cells = [
        [0, 0, 1, 0, 0, 0, 0, 0],
        [0, 2, 1, 0, 3, 0, 0, 0],
        [0, 0, 0, 0, 0, 0, 0, 0],
        [1, 0, 2, 0, 0, 1, 0, 0],
        [1, 0, 0, 3, 0, 0, 0, 0],
        [0, 0, 0, 1, 0, 0, 0, 0],
        [0, 0, 0, 0, 0, 0, 0, 0],
        [0, 0, 0, 0, 0, 0, 0, 0],
    ]
    map_data = {'height': 8, 'width': 8, 'cells': cells}
    spots = [{'pos': 5, 'brand': 10, 'stocks': 2}, {'pos': 20, 'brand': 20, 'stocks': 2},
             {'pos': 34, 'brand': 30, 'stocks': 2}]
    config = state['responses']['config']['data']
    config.update({'game_id': state['game_id'], 'map': map_data, 'spots': spots, 'daySteps': [30, 30],
                   'fuelLimit': 30, 'fuelLimits': 30, 'busyThreshold': 0.5, 'jammedThreshold': 0.5,
                   'agents': [0, 0, 1]})
    board = state['responses']['board']['data']
    board.update({'game_id': state['game_id'], **map_data, 'spots': spots, 'is_practice': True})
    day_data = state['responses']['day']['data']
    day_data.update({'game_id': state['game_id'], 'day': day, 'steps': 30,
                     'traffics': [{'pos': r * 8 + c, 'status': 0} for r, row in enumerate(cells)
                                  for c, terrain in enumerate(row) if terrain == 1],
                     'agents': agents or [{'kind': 0, 'type': 0, 'pos': 0, 'fuel': 30},
                                          {'kind': 0, 'type': 0, 'pos': 16, 'fuel': 30},
                                          {'kind': 1, 'type': 1, 'pos': 63, 'fuel': 0}]})
    state['responses']['state']['data'].update({'game_id': state['game_id'], 'status': 'in_progress', 'day': day})
    return state


def _run_adapter(mode, state, memory_dir, timeout=120):
    command = [sys.executable, str(SCRIPT), mode]
    if mode == 'day':
        command += ['--tiers', 'quick3', '--memory', str(memory_dir)]
    return subprocess.run(command, cwd=ROOM, input=json.dumps(state), capture_output=True, text=True,
                          timeout=timeout)


@pytest.fixture(scope='module')
def tiepsuc_available():
    if not (ROOM / 'solver' / 'tiepsuc' / 'solve.py').exists() or not shutil.which('g++'):
        pytest.skip('tiepsuc package or g++ is unavailable')


def test_types_cli_emits_valid_answer(tiepsuc_available):
    state = _synthetic_state()
    state['responses'].pop('day')
    state['responses']['state']['data']['status'] = 'selecting_agents'
    result = _run_adapter('types', state, None)
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    assert len(lines) == 1
    body = json.loads(lines[0])
    cfg = {'game_id': state['game_id']}
    assert send_module().validate_body(cfg, state, body)[0]


def send_module():
    spec = importlib.util.spec_from_file_location('room_send_tiepsuc_test', ROOM / 'send.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_day_cli_streams_valid_candidates_and_reuses_memory(tiepsuc_available, tmp_path):
    memory = tmp_path / 'memory'
    state0 = _synthetic_state()
    result0 = _run_adapter('day', state0, memory)
    assert result0.returncode == 0, result0.stdout + result0.stderr
    lines = [json.loads(line) for line in result0.stdout.splitlines()]
    assert lines
    cfg = {'game_id': state0['game_id']}
    for body in lines:
        assert send_module().validate_body(cfg, state0, body)[0]
    mem_path = memory / adapter().memory_filename(state0['game_id'])
    mem = json.loads(mem_path.read_text(encoding='utf-8'))
    assert mem['days']['0']['candidates']
    last = mem['days']['0']['candidates'][-1]
    state1 = _synthetic_state(day=1, agents=[{'kind': k, 'type': k, 'pos': p, 'fuel': f}
                                             for k, p, f in last['end_agents']])
    result1 = _run_adapter('day', state1, memory)
    assert result1.returncode == 0, result1.stdout + result1.stderr
    assert 'tiepsuc memory: matched' in result1.stderr
