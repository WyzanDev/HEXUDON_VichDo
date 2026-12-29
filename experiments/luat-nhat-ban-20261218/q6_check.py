# Replays the official Japanese Q&A supplement example (Q6) through the BTC host simulator.
# Usage: python3 -I q6_check.py <path to src/ of hexudon_host_20261207 or a patched copy>
# On the unmodified host it fails with insufficient_fuel (host checks fuel at command start; Japan checks at arrival).
import sys
sys.path.insert(0, sys.argv[1])
from core.simulator import GameConfig, DayState, simulate_day
cells=(1,1,0,0)
cfg=GameConfig(height=1,width=4,cells=cells,spots=((2,0,4),),agents=(0,0,0,0,2,3,3,2),day_steps=(6,),fuel_limit=3,raw={})
st=DayState(day=0,step_limit=6,positions=(0,0,0,0,2,3,3,2),fuels=(3,)*7+(0,),types=(0,)*7+(1,),road_state={0:0,1:1})
acts=[[2,2,2,-1],[-1,2,2,2],[-2,2,2,-1],[-3,2,-2],[5,5,-2],[5,5,-2],[-2,5,5],[5,5,-2]]
names="ABCDEFG"+"R"
# official answer (Q&A supplement, final column)
official=dict(pos=[3,3,2,1,0,1,1,0],fuel=[0,0,1,1,3,1,1],udon=[1,1,0,0,1,1,0],stays={0:12,1:17,2:12,3:7})
for mode in ("server","cli"):
    try:
        r=simulate_day(cfg,st,acts,mode=mode,record_frames=True,record_collection_events=True)
    except Exception as e:
        print(mode,"ERROR",getattr(e,'reason',e),getattr(e,'context','')); continue
    per=[0]*8
    for fr in r.get('frames',[]):
        for ev in fr.get('collection_events',[]): per[ev['agent']]+=1
    print(f"[{mode}] pos={r['positions']} fuel={r['fuels'][:7]} udon/agent={per[:7]} road_stay(host)={r['road_stay']}")
# HEXA server_stays rule: positions after steps 2..N (exclude after step 1), mid-move at source
def track(start,a,steps,status):
    pos=start; tr=[]
    for x in a:
        if x<0: dur,nxt=-x,pos
        else:
            dur=( {0:1,1:2,2:4}[status.get(pos,0)] if cells[pos]==1 else 2); nxt=pos+(1 if x==2 else -1)
        tr+= [pos]*(dur-1)+[nxt]; pos=nxt
    tr+=[pos]*max(0,steps-len(tr)); return tr
hexa={};jp={}
for s,a in zip(st.positions,acts):
    tr=track(s,a,6,{0:0,1:1})
    for c in tr[1:6]: hexa[c]=hexa.get(c,0)+1
    for c in tr[0:6]: jp[c]=jp.get(c,0)+1
print("HEXA server_stays (all cells):",dict(sorted(hexa.items())))
print("after steps 1..N  (all cells):",dict(sorted(jp.items())))
print("OFFICIAL Japan:",official)
