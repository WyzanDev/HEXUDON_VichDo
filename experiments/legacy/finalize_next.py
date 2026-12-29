"""Choose one fully tested shared configuration and run an isolated repeat."""
import hashlib,json,shutil,subprocess,sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2];BASE=ROOT/'artifacts/research-next'
sys.path.insert(0,str(ROOT/'experiments'))
from audit_next import audit


def read(p):return json.loads(p.read_text())


def main():
    subprocess.run([str(ROOT/'.venv/bin/python'),str(ROOT/'experiments/legacy/report_native_speed.py')],cwd=ROOT,check=True)
    labels=['r6-native-control-all','r6-native-meetings-all','r6-native-local-meetings-all','r6-native-local16-meetings-all']
    control=read(BASE/'control-v3-configseed/summary.json');old={r['game_id']:r for r in control['rows']}
    assert len(old)==17
    candidates=[]
    for label in labels:
        result=audit(label);summary=read(BASE/label/'summary.json');assert len(summary['rows'])==17
        head_losses=sum(r['score'][:2]<old[r['game_id']]['score'][:2] for r in summary['rows'])
        ref=[r for r in summary['rows'] if r['reference_best'] is not None]
        ref_wins=sum(r['score']>r['reference_best'] for r in ref)
        wins=sum(r['score']>old[r['game_id']]['score'] for r in summary['rows'])
        losses=sum(r['score']<old[r['game_id']]['score'] for r in summary['rows'])
        key=(-head_losses,ref_wins,wins-losses,sum(r['score'][2] for r in ref))
        candidates.append(dict(label=label,head_losses=head_losses,reference_wins=ref_wins,
                               wins_vs_v3=wins,losses_vs_v3=losses,key=key,
                               screen_budget_overruns=result['budget_overruns']))
    chosen=max(candidates,key=lambda x:x['key']);assert chosen['head_losses']==0
    selection=dict(selected=chosen['label'],candidates=candidates,
                   policy='one global config; reject coverage regressions first, then Reference win count, full-suite win/loss balance, Reference portions',
                   limitation='development-set selection, not a held-out result or per-ID solver selector')
    (BASE/'selection.json').write_text(json.dumps(selection,indent=2)+'\n')
    search=read(BASE/chosen['label']/'search.json')
    cfg=read(ROOT/'configs/portfolio-v3.json');cfg['run_name']='portfolio-next-native';cfg['planner']['search']=search
    (ROOT/'configs/portfolio-next-native.json').write_text(json.dumps(cfg,ensure_ascii=False,indent=2)+'\n')
    archive=BASE/'implementation-r7-final';archive.mkdir(exist_ok=False)
    for folder in ['hexudon','experiments/native']:
        for source in (ROOT/folder).glob('*.py' if folder=='hexudon' else '*.cpp'):
            target=archive/'source'/folder/source.name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(source,target)
    for name in ['requirements-lock.txt','requirements.txt','pyproject.toml']:shutil.copyfile(ROOT/name,archive/name)
    shutil.copyfile(ROOT/'experiments/legacy/evaluate_next.py',archive/'evaluate.py')
    shutil.copyfile(ROOT/'refer/benchmark-by-id-20261110.json',archive/'reference.json')
    (archive/'manifest.json').write_text(json.dumps({str(p.relative_to(archive)):hashlib.sha256(p.read_bytes()).hexdigest() for p in archive.rglob('*') if p.is_file()},indent=2)+'\n')
    command=[str(ROOT/'.venv/bin/python'),str(archive/'evaluate.py'),'--label','final-native-verify','--all',
             '--cases','practice/Q01','practice/Q02','practice/Q07','practice/Q10','mock_test/Q06',
             '--search',str(BASE/chosen['label']/'search.json')]
    subprocess.run(command,cwd=ROOT,check=True)
    proof=audit('final-native-verify')
    assert proof['budget_overruns']==0, 'Selected configuration still exceeds budget in isolated validation'
    subprocess.run([str(ROOT/'.venv/bin/python'),str(ROOT/'experiments/legacy/report_next.py'),
                    '--candidate',chosen['label'],'--repeat','final-native-verify'],cwd=ROOT,check=True)
    print('SELECTED',chosen['label'],flush=True)


if __name__=='__main__':main()
