"""Run independent offline fixtures on separate physical cores with one policy.

No best-of selection: one declared config/seed is used for every fixture, and
each fixture is run exactly once by this coordinator. Q02 is deduplicated.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
from queue import Queue, Empty
import shutil
import subprocess
import sys
import threading

ROOT=Path(__file__).resolve().parents[2];BASE=ROOT/'artifacts/research-next'


def save(path,data):path.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--implementation',type=Path,required=True)
    parser.add_argument('--label',required=True);parser.add_argument('--cores',nargs='+',type=int,default=[0,1,2,3]);parser.add_argument('--seed',type=int,default=20261108)
    parser.add_argument('--cases', nargs='+', help='group/question, e.g. practice/Q08 mock_test/Q18')
    parser.add_argument('--traffic-profiles', type=int, choices=(0, 1, 2, 3), default=0)
    args=parser.parse_args();implementation=args.implementation.resolve();bundle=BASE/args.label;bundle.mkdir(exist_ok=False)
    for folder,pattern in [('hexudon','*.py'),('experiments/native','*.cpp')]:
        for source in (implementation/'source'/folder).glob(pattern):
            dest=bundle/'source'/folder/source.name;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(source,dest)
    for name in ['requirements-lock.txt','requirements.txt','pyproject.toml','evaluate.py','search.json','reference.json']:shutil.copyfile(implementation/name,bundle/name)
    catalog=json.loads((ROOT/'benchmarks/comparison-v1/dataset.json').read_text());seen=set();cases=[]
    for row in catalog:
        if args.cases and row['group']+'/'+row['question'] not in args.cases:continue
        if row['sha256'] in seen:continue
        seen.add(row['sha256']);cases.append(row)
    if not cases:
        parser.error('No matching fixtures')
    jobs=Queue();results=Queue();live={};lock=threading.Lock()
    for row in cases:jobs.put(row)
    output=None;completed={};components=[]
    command=[str(ROOT/'.venv/bin/python'),str(bundle/'evaluate.py'),'--label',args.label+'-repeat','--all','--unique-fixtures','--seed',str(args.seed),'--search',str(bundle/'search.json')]
    traffic_args = ['--traffic-profiles', str(args.traffic_profiles)] if args.traffic_profiles else []
    command.extend(traffic_args)
    if args.cases:
        command.extend(['--cases', *args.cases])
    save(bundle/'reproduce-command.json',{'env':{'PYTHONHASHSEED':'0'},'argv':command,'cwd':str(ROOT),'new_label_required_if_exists':True})
    def worker(core):
        while True:
            try:row=jobs.get_nowait()
            except Empty:return
            label=args.label+'-'+row['group']+'-'+row['question']
            argv=['taskset','-c',str(core),str(ROOT/'.venv/bin/python'),str(implementation/'evaluate.py'),'--label',label,'--all','--unique-fixtures','--seed',str(args.seed),'--cases',row['group']+'/'+row['question'],'--search',str(implementation/'search.json')]
            argv.extend(traffic_args)
            with (bundle/(label+'.log')).open('w') as log:
                process=subprocess.Popen(argv,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
                with lock:live[str(core)]={'pid':process.pid,'case':row['group']+'/'+row['question']};save(bundle/'live.json',live)
                code=process.wait()
                with lock:live.pop(str(core),None);save(bundle/'live.json',live)
            results.put((row,label,code))
    with ThreadPoolExecutor(max_workers=len(args.cores)) as pool:
        futures=[pool.submit(worker,core) for core in args.cores]
        for _ in cases:
            row,label,code=results.get()
            if code:raise RuntimeError(f'{label} failed: see {bundle/(label+".log")}')
            child=json.loads((BASE/label/'summary.json').read_text());assert len(child['rows'])==1
            if output is None:
                output={k:v for k,v in child.items() if k!='rows'};output.update(label=args.label,rows=[],parallel_cores=args.cores,complete_suite=False)
                save(bundle/'config.json',child['settings'])
            assert child['settings']==output['settings'], 'A fixture used a different policy'
            completed[row['game_id']]=child['rows'][0];components.append({'label':label,'summary':str((BASE/label/'summary.json').relative_to(ROOT))})
            output['rows']=[completed[r['game_id']] for r in cases if r['game_id'] in completed]
            output['complete_suite']=args.cases is None and len(completed)==len(cases)
            save(bundle/'summary.json',output);save(bundle/'component_runs.json',components)
            print(f"{len(completed)}/{len(cases)}",row['group'],row['question'],child['rows'][0]['score'],child['rows'][0].get('outcome'),flush=True)
        for f in futures:f.result()
    files={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in bundle.rglob('*') if p.is_file() and p.suffix in ('.py','.cpp')}
    for name in ['config.json','search.json','reference.json','reproduce-command.json','requirements-lock.txt','requirements.txt','pyproject.toml','component_runs.json']:
        p=bundle/name;files[str(p.relative_to(ROOT))]=hashlib.sha256(p.read_bytes()).hexdigest()
    save(bundle/'manifest.json',{'files':files})


if __name__=='__main__':main()
