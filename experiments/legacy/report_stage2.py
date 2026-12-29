"""Summarize offline stage-two trials without pooling best results by game ID."""
from collections import Counter
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'artifacts/research-next'
OUT=ROOT/'artifacts/research-stage2'


def read(path):return json.loads(path.read_text())


def main():
    control=read(BASE/'r6-native-local16-meetings-all/summary.json')
    old={r['game_id']:r for r in control['rows']}
    catalog=read(ROOT/'benchmarks/comparison-v1/dataset.json')
    historical_path=OUT/'old-mock-best.json'
    historical=read(historical_path)['rows'] if historical_path.exists() else {}
    reports=[]
    for bundle in sorted(BASE.iterdir()):
        if '-all-practice-' in bundle.name or '-all-mock_test-' in bundle.name:continue
        if not bundle.name.startswith(('r8-','r9-','r10-','r11-','r12-','r13-','r14-')) or not (bundle/'summary.json').exists():continue
        data=read(bundle/'summary.json');argv=read(bundle/'reproduce-command.json')['argv']
        cases=None
        if '--cases' in argv:
            begin=argv.index('--cases')+1;end=next((i for i in range(begin,len(argv)) if argv[i].startswith('--')),len(argv));cases=set(argv[begin:end])
        eligible=[r for r in catalog if (cases is None or r['group']+'/'+r['question'] in cases)]
        if '--unique-fixtures' in argv:
            seen=set();unique=[]
            for r in eligible:
                if r['sha256'] not in seen:unique.append(r);seen.add(r['sha256'])
            eligible=unique
        ref=Counter();vs_old=Counter();rows=[]
        for row in data['rows']:
            previous=old[row['game_id']]['score'];target=row['reference_best'];score=row['score']
            outcome='unavailable' if target is None else 'win' if score>target else 'tie' if score==target else 'loss'
            before='win' if score>previous else 'tie' if score==previous else 'loss'
            ref[outcome]+=1;vs_old[before]+=1
            rows.append(dict(group=row['group'],question=row['question'],game_id=row['game_id'],score=score,
                             baseline=previous,reference=target,vs_reference=outcome,vs_baseline=before,
                             old_mock_best=historical.get(row['question']) if row['group']=='mock_test' else None,
                             run=row['run'],budget_overruns=row['budget_overruns']))
        reports.append(dict(label=bundle.name,complete=len(rows)==len(eligible),expected_matches=len(eligible),
                            completed_matches=len(rows),seed=data['seed'],settings=data['settings'],
                            versus_reference=dict(ref),versus_baseline=dict(vs_old),rows=rows))
    output=dict(baseline='r6-native-local16-meetings-all',reference='refer/benchmark-by-id-20261110.json',
                deduplication='Practice Q02 is skipped when identical to Q01; no additional inferred Q02 run',
                scope='offline only; development-set experiments; no per-ID oracle selection',experiments=reports)
    OUT.mkdir(exist_ok=True)
    (OUT/'comparison.json').write_text(json.dumps(output,ensure_ascii=False,indent=2)+'\n')
    for r in reports:print(r['label'],f"{r['completed_matches']}/{r['expected_matches']}",'Reference',r['versus_reference'],'baseline',r['versus_baseline'])


if __name__=='__main__':main()
