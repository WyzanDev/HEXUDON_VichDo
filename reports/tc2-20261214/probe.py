"""Read-only diagnostics on existing host replays. Run from the project root with python -B."""
import hashlib, json, sys, zipfile
from collections import Counter
from pathlib import Path

pkg = Path('deliverables/hexudon-trongtai-20261209/hexudon-tt')
sys.path.insert(0, str(pkg/'HEXA_4U'))
from hexa.game import Game, ROAD_STEPS
from hexa.traffic import others_scenario

def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

files = ['trongtai/arbiter.py','HEXA_4U/hexa/traffic.py','HEXA_4U/hexa/game.py',
         'HEXA_4U/hexa4u/core/hexa4u.cpp','solution/src/solve.cpp']
with zipfile.ZipFile('deliverables/PROCON_TT.zip') as z:
    for f in files:
        assert (pkg/f).read_bytes()==z.read('PROCON_TT/hexudon-tt/'+f)
print(json.dumps({f:sha(pkg/f) for f in files}))

def load(frames,roads):
    return Counter(a['cell'] for f in frames for a in f['agents'] if a['cell'] in roads)

def forecast(g, d, road, hist):
    o0,o1=others_scenario(g,d,road,hist[d-1],hist[d-2],2,1000+d)
    return g.statuses_from_stays(hist[d]+Counter(o1),hist[d-1]+Counter(o0))

tot=Counter()
for p in sorted(Path('external/host_20261207/hexudon_host_20261207/storage/replays').glob('????????-*.json')):
    x=json.loads(p.read_text())
    if 'huy' not in x['teams']: continue
    g=Game.from_config(x['map_config'])
    assert len(x['teams'])==g.players
    acts={(a['day'],a['team_id']):a['plan'] for a in x['gactions']['actions']}
    days=x['replay']['days']
    assert len(days)==g.days
    roads=set(g.roads)
    brands={s['pos']:s['brand'] for s in g.spots if s['stocks']>0}
    ceiling=set(brands.values())
    row=Counter()
    own,allteams={},{}
    for name in ['host','tt']:
        own[name]={-1:Counter(),-2:Counter()}
        allteams[name]={-1:Counter()}
    def traffic(d):
        return {int(k):v for k,v in days[d]['road_condition'].items()}
    for d,day in enumerate(days):
        rr=traffic(d)
        assert set(rr)==roads and day['day']==d
        for name in allteams: allteams[name][d]=Counter()
        for t in day['teams']:
            fr=t['frames']
            assert len(fr)==g.day_steps[d]+1
            h=load(fr[:-1],roads)
            b=load(fr[2:],roads)
            if t['submitted']:
                calculated=g.server_stays([a['cell'] for a in fr[0]['agents']],acts[d,t['team_id']],rr,g.day_steps[d])
                assert calculated==b,(p,d,t['team_id'])
            for name,cnt in [('host',h),('tt',b)]:
                allteams[name][d]+=cnt
                if t['team_id']=='huy': own[name][d]=cnt
            if t['team_id']=='huy':
                got={brands[c] for f in fr for c in f['collected']}
                assert len(got)==t['types']
                if got!=ceiling:
                    print(p.stem[:8],d,'submitted',t['submitted'],'steps',day['steps'],'missing',sorted(ceiling-got),'types',t['kinds'],'score',x['result']['detail']['huy'])
        if d+1==len(days): continue
        target=traffic(d+1)
        row['transitions']+=1
        row['cells']+=len(roads)
        for name,hist in allteams.items():
            pred=g.statuses_from_stays(hist[d],hist[d-1])
            row['oracle_'+name]+=sum(pred[c]!=target[c] for c in roads)
        t1=next(t for t in days[d+1]['teams'] if t['team_id']=='huy')
        if not t1['submitted']:continue
        # Count departures, not ticks waiting or repeated frames of one slow move.
        used=Counter(a['cell'] for u,v in zip(t1['frames'],t1['frames'][1:]) for a,b in zip(u['agents'],v['agents'])
                     if a['cell']!=b['cell'] and a['cell'] in roads)
        row['departures']+=sum(used.values())
        row['slow']+=sum(k for c,k in used.items() if target[c])
        preds={name:forecast(g,d,rr,hist) for name,hist in own.items()}
        preds['persist']=rr
        preds['own']=g.statuses_from_stays(own['host'][d],own['host'][d-1])
        for name,pred in preds.items():
            row['err_'+name]+=sum(k for c,k in used.items() if pred[c]!=target[c])
            row['abs_'+name]+=sum(k*abs(ROAD_STEPS[pred[c]]-ROAD_STEPS[target[c]]) for c,k in used.items())
            row['under_'+name]+=sum(k for c,k in used.items() if pred[c]<target[c])
        if t1['types']<len(ceiling):
            print('incoming',d+1,'moves',sum(used.values()),'errors', {n:sum(k for c,k in used.items() if pr[c]!=target[c]) for n,pr in preds.items()},'TT underestimated',[(c,k,preds['tt'][c],target[c]) for c,k in used.items() if preds['tt'][c]<target[c]])
    print(p.stem,sha(p),dict(row))
    tot+=row
print('TOTAL',dict(tot))
