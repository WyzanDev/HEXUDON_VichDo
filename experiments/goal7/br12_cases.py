"""B0: turn the 12 five-team replays (artifacts/br12-20261116) into frozen-opponent cases for pvp_eval.py.

Each row holds huy's observed day start, the served roads, huy's rebuilt actions/traffic and the summed occupancy of
the four other teams (from their rebuilt actions). Writes artifacts/br12-20261116/inputs/<label>.json and
artifacts/br12-20261116/br12-plan.json (same layout as nine-map-topup-plan.json).
"""
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'experiments/goal7'))
sys.path.insert(0, str(ROOT / 'experiments/goal7/pvp-workspace'))
from br12_replay import DATA, load, observation, rebuild  # noqa: E402
from hexudon.models import Agent, road_statuses  # noqa: E402
from hexudon.simulator import next_roads, simulate_day  # noqa: E402

TEAMS = ['luc', 'huy', 'kiet', 'vu', 'ban']
LABELS = ['m1_q1', 'm2_q2', 'm3_q3', 'm4_q4', 'm5_q5', 'm6_samples_q01', 'm7_samples_q07', 'm8_rw_03_ma_pi_leng',
          'm9_rw_01_mekong_delta', 'm10_nightmare_mixed_apocalypse_s1', 'm11_nightmare_no_hub_multicluster_s1',
          'm12_nightmare_pond_labyrinth_rare_brand_s2']


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(label):
    config, board, days, _ = load(label)
    rows_by_team = {t: load(label, t)[3] for t in TEAMS}
    data = dict(config)
    width = data['map']['width']
    cells = data['map']['cells']
    if cells and not isinstance(cells[0], list):
        data['map'] = dict(data['map'], cells=[cells[i*width:(i+1)*width] for i in range(data['map']['height'])])
    rows, history, brands = [], [], set()
    for d, day in enumerate(days):
        traffic, mine = {}, None
        for team in TEAMS:
            row = rows_by_team[team][d]
            obs = observation(day, row)
            actions = rebuild(board, day, row)
            result = simulate_day(board, [Agent.from_json(a) for a in obs['agents']], road_statuses(obs), actions,
                                  day['steps'])
            assert len(result.brands) == row['types'] and result.servings == row['servings'], (label, d, team)
            traffic[team] = result.traffic
            if team == 'huy':
                mine = obs, actions, result
        obs, actions, result = mine
        roads = {int(k): v for k, v in day['road_condition'].items()}
        assert next_roads(board, history) == roads, (label, d)
        opponents = sum((traffic[t] for t in TEAMS if t != 'huy'), Counter())
        rows.append(dict(day=d, agents=obs['agents'], roads={str(k): v for k, v in roads.items()},
                         collected_before=sorted(brands), actions=actions, expected_brands=sorted(result.brands),
                         expected_parts=result.servings,
                         own_traffic={str(k): v for k, v in result.traffic.items()},
                         opponents={str(k): v for k, v in opponents.items()}))
        brands |= result.brands
        history.append(sum(traffic.values(), Counter()))
    detail = json.loads((DATA / f'{label}-result.json').read_text())['detail']['huy']
    live = [detail['distinct_types'], detail['cumulative_daily_types'], detail['total_servings']]
    roles = [a['kind'] for a in rows[0]['agents']]
    case = dict(label=f'br12_{label}', config=data, roles=roles, rows=rows, live_score=live,
                source_sha256={f'{label}-{k}.json': sha(DATA / f'{label}-{k}.json') for k in ('replay', 'config',
                                                                                              'result')},
                opponent_model='Actual per-day occupancy of the four other teams (rebuilt from the server replay), '
                               'frozen for counterfactual evaluation. Future counters are withheld from planning.')
    return case


def main():
    out = DATA / 'inputs'
    out.mkdir(exist_ok=True)
    cases = []
    for label in LABELS:
        case = build(label)
        path = out / f"{case['label']}.json"
        path.write_text(json.dumps(case))
        cases.append(dict(label=case['label'], path=str(path), sha256=sha(path), days=len(case['rows'])))
        print(case['label'], 'live', case['live_score'], 'days', len(case['rows']), 'roles', case['roles'], flush=True)
    (DATA / 'br12-plan.json').write_text(json.dumps(dict(cases=cases), indent=2))


if __name__ == '__main__':
    main()
