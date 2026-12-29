"""Bounded DP Select + order perturbations, checked with the full fleet simulator."""
import hashlib
import os
from pathlib import Path
import random
import shutil
import subprocess

from hexudon.solvers.hybrid import HybridPlan
from hexudon.patrol.patrol_dp import command_boundaries, prefix_commands, refuel_boundaries
from hexudon.cover.route_master import observed_rendezvous
from hexudon.core.simulator import InvalidPlan, simulate_day

_BINARY = None


def ensure_native():
    global _BINARY
    if _BINARY is None:
        root = Path(__file__).resolve().parents[2]
        source = root/'hexudon/native/src/select_route.cpp'
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        binary = root/'build/native'/('select-route-'+digest[:16])
        binary.parent.mkdir(parents=True, exist_ok=True)
        if not binary.exists():
            temporary = binary.with_name(binary.name+f'.building-{os.getpid()}')
            subprocess.run([shutil.which('g++') or 'g++','-std=c++17','-O3','-DNDEBUG',str(source),'-o',str(temporary)],check=True,capture_output=True)
            temporary.replace(binary)
        _BINARY = binary
    return _BINARY


def solve(prizes, brands, edges, order, steps, fuel, *, initial=0,
          outside_global=0, outside_day=0, width=128, keep=4, work_limit=2_000_000):
    n = len(prizes)
    if not 0 <= n <= 63 or sorted(order) != list(range(n)) or width < 1 or keep < 1:
        raise ValueError('Invalid DP Select dimensions')
    lines = [f'{n} {steps} {fuel} {width} {keep} {work_limit} {outside_global} {outside_day} {initial}',
             ' '.join(map(str,prizes)), ' '.join(map(str,brands)), ' '.join(map(str,order))]
    for row in edges:
        for pair in row:
            lines.append(' '.join(map(str,[len(pair),*(x for e in pair for x in e)])))
    output = subprocess.run([str(ensure_native())],input='\n'.join(lines)+'\n',text=True,
                            capture_output=True,check=True,timeout=8).stdout.splitlines()
    count, cutoff, work, nodes = map(int,output[0].split())
    result = []
    for line in output[1:]:
        values=list(map(int,line.split()));path=list(zip(values[6::2],values[7::2]))
        if len(path)!=values[5]:raise RuntimeError('Incomplete Select route')
        result.append({'score':values[:4],'time':values[4],'path':path})
    if len(result)!=count:raise RuntimeError('Incomplete Select output')
    return result, {'work_units':work,'work_cutoff':bool(cutoff),'nodes':nodes,'binary':ensure_native().name}


def refine(board, agents, roads, steps, incumbent, decoder, *, orders=4, width=128,
           keep=4, seed=0, all_prefixes=True, refuel_boundary_detection=False):
    points=sorted(p for p,s in board.spots.items() if s.stocks>0)
    if len(points)>63:return incumbent, {'status':'unsupported point count'}
    labels=sorted({board.spots[p].brand for p in points});brand_index={b:i for i,b in enumerate(labels)}
    if len(labels)>63:return incumbent, {'status':'unsupported brand count'}
    index={p:i for i,p in enumerate(points)};mask=lambda bs:sum(1<<brand_index[b] for b in set(bs) if b in brand_index)
    rng=random.Random(seed ^ 0xBF58476D1CE4E5B9);best=incumbent;calls=[];improvements=0;evaluated=0
    for i in decoder.patrols:
        actions=[list(r) for r in best.actions]
        trace=simulate_day(board,agents,roads,actions,steps,capture=True)
        boundaries=command_boundaries(board,agents[i],roads,actions[i],steps);prefixes=[boundaries[0]]
        for boundary in refuel_boundaries(board,agents[i],roads,actions[i],trace.frames,i,
                                          account_for_spending=refuel_boundary_detection):
            if boundary[1]<steps and boundary not in prefixes:prefixes.append(boundary)
            if not all_prefixes:break
        others=[j for j in range(len(agents)) if j!=i]
        outside=simulate_day(board,[agents[j] for j in others],roads,[actions[j] for j in others],steps)
        for prefix_index,prefix_time,start in prefixes:
            fixed={f['agents'][i]['cell'] for f in trace.frames[1:prefix_time+1]}|{start}
            prizes=[int(outside.stock[p]>0 and p not in fixed) for p in points]
            initial=sum(1<<index[p] for p in fixed if p in index)
            outside_brands=outside.brands|{board.spots[p].brand for p in fixed if p in board.spots}
            fuel=trace.frames[prefix_time]['agents'][i]['fuel']
            if prefix_time==0 and any(a.kind==1 and a.pos==start for a in agents):fuel=board.fuel_limit
            matrix=[];edges=[]
            for source in [start,*points]:
                row=[];edge_row=[]
                for target in [start,*points]:
                    pair=[decoder.router.route(source,target,economy=e) for e in (False,True)]
                    if pair[0]==pair[1]:pair=pair[:1]
                    row.append(pair)
                    edge_row.append([(r.time,r.fuel,sum(1<<index[p] for p in set(r.cells) if p in index)) if r else (-1,-1,0) for r in pair])
                matrix.append(row);edges.append(edge_row)
            order=[];visited=set(fixed)
            for frame in trace.frames[prefix_time+1:]:
                p=frame['agents'][i]['cell']
                if p in index and p not in visited:order.append(index[p]);visited.add(p)
            # Latent points are present in the order even when not selected by
            # the current route; Select can activate them after a permutation.
            for target in range(len(points)):
                if target in order:continue
                options=[]
                for slot in range(len(order)+1):
                    before=order[slot-1]+1 if slot else 0
                    r=matrix[before][target+1][0]
                    delta=r.time if r else 10**9
                    if slot<len(order):
                        after=order[slot]+1;a=matrix[target+1][after][0];b=matrix[before][after][0]
                        delta+=a.time-b.time if a and b else 10**9
                    options.append((delta,slot))
                order.insert(min(options)[1],target)
            anchor=list(order)
            for iteration in range(orders):
                trial=list(anchor)
                if iteration and len(trial)>2:
                    for _ in range(1+iteration%3):
                        a,b=sorted(rng.sample(range(len(trial)),2))
                        if iteration%2:trial[a:b+1]=reversed(trial[a:b+1])
                        else:trial.insert(b,trial.pop(a))
                routes,diagnostic=solve(prizes,[brand_index[board.spots[p].brand] for p in points],edges,trial,
                    steps-prefix_time,fuel,initial=initial,outside_global=mask(decoder.brands|outside_brands),
                    outside_day=mask(outside_brands),width=width,keep=keep)
                diagnostic.update(patrol=i,prefix_time=prefix_time,order=iteration);calls.append(diagnostic)
                for route in routes:
                    commands=prefix_commands(actions[i],boundaries,prefix_index,prefix_time)
                    previous=0
                    for target,mode in route['path']:
                        commands.extend(matrix[previous][target+1][mode].directions);previous=target+1
                    candidate_actions=[list(r) for r in actions];candidate_actions[i]=commands;evaluated+=1
                    try:result=simulate_day(board,agents,roads,candidate_actions,steps,capture=True)
                    except InvalidPlan:continue
                    candidate=HybridPlan(candidate_actions,result,observed_rendezvous(result,agents));result.frames.clear()
                    if decoder.key(candidate)>decoder.key(best):
                        best=candidate;improvements+=1;anchor=trial
    return best, {'status':'bounded subsequence DP; full-fleet checked','calls':calls,'evaluated':evaluated,'improvements':improvements}
