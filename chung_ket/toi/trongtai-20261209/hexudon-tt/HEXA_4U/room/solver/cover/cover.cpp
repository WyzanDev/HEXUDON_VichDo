// Independent coverage-first, rolling-horizon room solver. No network I/O.
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <limits>
#include <mutex>
#include <numeric>
#include <queue>
#include <random>
#include <sstream>
#include <string>
#include <thread>
#include <tuple>
#include <unordered_map>
#include <unordered_set>
#include <vector>
using namespace std;
using Clock = chrono::steady_clock;
static constexpr int INF = 100000000;
struct Spot { int pos, brand, stock; };
struct Agent { int kind, pos, fuel; };
struct Table {
    vector<int> time, fuel;
    vector<signed char> dir;
    vector<uint64_t> masks;
};
struct PlanDay {
    vector<vector<int>> route;
    vector<unsigned char> eco;
    vector<pair<int,int>> meets;
    int night = -1;
};
struct EndDay {
    vector<int> pos, fuel, finish;
    int rpos = -1;
    vector<uint64_t> brands;
};
struct Solution {
    vector<PlanDay> days;
    vector<EndDay> cache;
    double score = -1e100;
};
struct Solver {
    int H=0,W=0,N=0,F=0,D=0,d=0,L=0,P=0,A=0,R=-1,blocks=1;
    int busy=0,jam=0,threads=1,lookFloor=1;
    unsigned seed=1;
    double seconds=14;
    vector<int> terrain,steps,road,targets,targetId,cellBrand,brandValues;
    vector<Spot> spots;
    vector<Agent> agents;
    vector<int> patrols;
    vector<uint64_t> collected;
    vector<int> nb;
    vector<Table> tables;
    string warm;
    Clock::time_point start=Clock::now();
    mutex bestMutex;
    Solution best;
    mutex outputMutex;
    Solution output;
    atomic<uint64_t> outputCoverage{0};
    atomic<double> outputScore{-1e100};
    atomic<uint64_t> evaluations{0};
    atomic<bool> stop{false};
    int failures=0;

    double elapsed() const { return chrono::duration<double>(Clock::now()-start).count(); }
    int neighbor(int u,int a) const {
        static const int dr[6]={-1,-1,0,1,1,0};
        static const int dc[2][6]={{0,1,1,1,0,-1},{-1,0,1,0,-1,-1}};
        int r=u/W+dr[a],c=u%W+dc[(u/W)&1][a];
        return r<0||r>=H||c<0||c>=W ? -1 : r*W+c;
    }
    int timeCost(int model,int u) const {
        if(terrain[u]==0) return 2;
        if(terrain[u]==2) return 3;
        if(terrain[u]==3) return INF;
        int s=model ? max(road[u],lookFloor) : road[u];
        return s==0?1:s==1?2:4;
    }
    int fuelCost(int u) const { return terrain[u]==0?1:2; }
    bool read() {
        string tag;
        if(!(cin>>tag)||tag!="COVER1"||!(cin>>H>>W)||H<=0||W<=0||H*1LL*W>100000) return false;
        N=H*W; terrain.resize(N); for(int &v:terrain)cin>>v;
        cin>>F>>D; if(D<=0||F<0)return false;
        steps.resize(D);for(int &v:steps)cin>>v;
        int S;cin>>S;if(S<0)return false;
        unordered_map<int,int> bm;
        for(int i=0;i<S;i++) {
            Spot s;cin>>s.pos>>s.brand>>s.stock;
            if(s.pos<0||s.pos>=N)return false;
            if(s.stock<=0)continue;
            if(!bm.count(s.brand)){ int b=(int)bm.size();bm[s.brand]=b;brandValues.push_back(s.brand); }
            s.brand=bm[s.brand];spots.push_back(s);
        }
        cin>>A;if(A<0||A>10000)return false;
        agents.resize(A);
        for(int i=0;i<A;i++) {
            cin>>agents[i].kind>>agents[i].pos>>agents[i].fuel;
            if(agents[i].pos<0||agents[i].pos>=N)return false;
            if(agents[i].kind==0)patrols.push_back(i);else if(agents[i].kind==1&&R<0)R=i;
        }
        P=(int)patrols.size();
        cin>>tag>>d;if(tag!="DAY"||d<0||d>=D)return false;
        cin>>tag>>busy>>jam;if(tag!="THRESH")return false;
        int n;cin>>tag>>n;if(tag!="ROADS"||n<0)return false;
        road.assign(N,0);for(int i=0;i<n;i++){int u,s;cin>>u>>s;if(u>=0&&u<N)road[u]=max(0,min(2,s));}
        blocks=max(1,((int)bm.size()+63)/64);collected.assign(blocks,0);
        cin>>tag>>n;if(tag!="COLLECTED"||n<0)return false;
        for(int i=0;i<n;i++){int b;cin>>b;if(bm.count(b)){b=bm[b];collected[b/64]|=1ULL<<(b%64);}}
        int horizon;
        cin>>tag>>seconds>>threads>>horizon>>seed>>lookFloor;if(tag!="PARAMS")return false;
        seconds=max(0.01,seconds);threads=max(1,min(threads,256));lookFloor=max(0,min(2,lookFloor));
        L=max(1,min(horizon,D-d));
        cin>>tag;if(tag!="WARM")return false;
        getline(cin,warm);size_t first=warm.find_first_not_of(" \t\r");warm=first==string::npos?"-":warm.substr(first);
        while(!warm.empty()&&(warm.back()=='\r'||warm.back()=='\n'))warm.pop_back();
        if(!cin)return false;
        targetId.assign(N,-1);cellBrand.assign(N,-1);
        auto add=[&](int u){if(targetId[u]<0){targetId[u]=(int)targets.size();targets.push_back(u);}};
        for(auto &s:spots){add(s.pos);cellBrand[s.pos]=s.brand;}
        for(auto &a:agents)add(a.pos);
        nb.assign(N*6,-1);for(int u=0;u<N;u++)for(int a=0;a<6;a++)nb[u*6+a]=neighbor(u,a);
        return true;
    }
    void tableJob(int job) {
        int ti=job%(int)targets.size(),model=job/(int)targets.size()/2,var=job/(int)targets.size()%2;
        Table &tb=tables[model*2+var];
        size_t base=(size_t)ti*N;
        using Node=tuple<int,int,int>;
        priority_queue<Node,vector<Node>,greater<Node>> q;
        int target=targets[ti];tb.time[base+target]=0;tb.fuel[base+target]=0;q.emplace(0,0,target);
        while(!q.empty()) {
            auto [x,y,v]=q.top();q.pop();
            int vt=tb.time[base+v],vf=tb.fuel[base+v];
            if(x!=(var?vt+2*vf:vt)||y!=(var?vt:vf))continue;
            // Hex adjacency is symmetric; discover u->v's direction explicitly.
            for(int a=0;a<6;a++) {
                int u=nb[v*6+a];if(u<0||terrain[u]==3||terrain[v]==3)continue;
                int nt=vt+timeCost(model,u),nf=vf+fuelCost(u),ot=tb.time[base+u],of=tb.fuel[base+u];
                if(make_pair(var?nt+2*nf:nt,var?nt:nf)>=make_pair(var?ot+2*of:ot,var?ot:of))continue;
                tb.time[base+u]=nt;tb.fuel[base+u]=nf;
                for(int z=0;z<6;z++)if(nb[u*6+z]==v){tb.dir[base+u]=(signed char)z;break;}
                uint64_t *dest=&tb.masks[(base+u)*blocks],*src=&tb.masks[(base+v)*blocks];
                for(int b=0;b<blocks;b++)dest[b]=src[b];
                int brand=cellBrand[v];if(brand>=0)dest[brand/64]|=1ULL<<(brand%64);
                q.emplace(var?nt+2*nf:nt,var?nt:nf,u);
            }
        }
    }
    void precompute() {
        tables.resize(4);size_t len=targets.size()*(size_t)N;
        for(auto &t:tables){t.time.assign(len,INF);t.fuel.assign(len,INF);t.dir.assign(len,-1);t.masks.assign(len*blocks,0);}
        atomic<int> next{0};int jobs=(int)targets.size()*4;
        vector<thread> pool;
        int count=min(jobs,min(threads,max(1,(int)thread::hardware_concurrency())));
        for(int i=0;i<count;i++)pool.emplace_back([&]{for(;;){int j=next++;if(j>=jobs)break;tableJob(j);}});
        for(auto &t:pool)t.join();
    }
    int dist(int model,int var,int u,int v,bool fuel=false) const {
        if(u==v)return 0;
        if(v<0||v>=N||targetId[v]<0)return INF;
        auto &tb=tables[model*2+var];size_t idx=(size_t)targetId[v]*N+u;
        return fuel?tb.fuel[idx]:tb.time[idx];
    }
    void addCell(vector<uint64_t>& mask,int u)const {int b=cellBrand[u];if(b>=0)mask[b/64]|=1ULL<<(b%64);}
    void addPath(vector<uint64_t>& mask,int model,int var,int u,int v)const {
        if(u==v)return;
        const Table &tb=tables[model*2+var];size_t idx=((size_t)targetId[v]*N+u)*blocks;
        for(int b=0;b<blocks;b++)mask[b]|=tb.masks[idx+b];
    }
    static void wait(vector<int>& actions,int n){if(n<=0)return;if(!actions.empty()&&actions.back()<0)actions.back()-=n;else actions.push_back(-n);}
    void traceLeg(vector<int>& actions,int model,int var,int u,int v)const {
        auto &tb=tables[model*2+var];size_t base=(size_t)targetId[v]*N;
        for(int count=0;u!=v&&count<N;count++){int a=tb.dir[base+u];if(a<0)break;actions.push_back(a);u=nb[u*6+a];}
    }
    EndDay initial()const {
        EndDay e;e.rpos=R<0?-1:agents[R].pos;
        for(int i:patrols){e.pos.push_back(agents[i].pos);e.fuel.push_back(agents[i].fuel);}
        return e;
    }
    EndDay decode(const Solution &sol,int k,const EndDay &in,vector<vector<int>> *trace=nullptr)const {
        const PlanDay &pd=sol.days[k];int T=steps[d+k],model=k==0?0:1;
        EndDay out=in;out.brands.assign(blocks,0);out.finish.assign(P,0);
        vector<int> t(P,0),reached(P,-1);vector<unsigned char> timeStop(P,0),fuelStop(P,0);
        int rpos=in.rpos,rt=0;
        if(trace)trace->assign(A,{});
        for(int p=0;p<P;p++){addCell(out.brands,out.pos[p]);if(R>=0&&out.pos[p]==rpos)out.fuel[p]=F;}
        auto leg=[&](int p,int v){
            int u=out.pos[p],var=pd.eco[p];
            if(trace)traceLeg((*trace)[patrols[p]],model,var,u,v);
            addPath(out.brands,model,var,u,v);t[p]+=dist(model,var,u,v);out.fuel[p]-=dist(model,var,u,v,true);out.pos[p]=v;
        };
        auto advance=[&](int p,int upto){
            int limit=min(upto,(int)pd.route[p].size()-1);
            while(!timeStop[p]&&!fuelStop[p]&&reached[p]<limit){
                int s=pd.route[p][reached[p]+1];int v=spots[s].pos,var=pd.eco[p];
                int a=dist(model,var,out.pos[p],v),b=dist(model,var,out.pos[p],v,true);
                if(a>=INF){++reached[p];continue;}
                if(out.fuel[p]<b){fuelStop[p]=1;break;}
                if(t[p]+a>T){timeStop[p]=1;break;}
                leg(p,v);++reached[p];addCell(out.brands,v);out.finish[p]=t[p];
            }
        };
        if(R>=0)for(auto [p,idx]:pd.meets){
            if(p<0||p>=P)continue;
            advance(p,max(idx,reached[p]));int loc=out.pos[p];if(targetId[loc]<0)continue;
            int a=dist(model,0,rpos,loc);if(a>=INF)continue;
            int ra=rt+a,tau=max(ra,t[p]);if(tau>T)continue;
            if(trace){traceLeg((*trace)[R],model,0,rpos,loc);wait((*trace)[R],tau-ra);wait((*trace)[patrols[p]],tau-t[p]);}
            rpos=loc;rt=tau;t[p]=tau;out.fuel[p]=F;fuelStop[p]=0;
        }
        for(int p=0;p<P;p++)advance(p,(int)pd.route[p].size()-1);
        auto partial=[&](int p,int target){
            int var=pd.eco[p];auto &tb=tables[model*2+var];size_t base=(size_t)targetId[target]*N;
            while(out.pos[p]!=target){int u=out.pos[p],a=tb.dir[base+u];if(a<0)break;int cost=timeCost(model,u),fc=fuelCost(u);if(t[p]+cost>T||out.fuel[p]<fc)break;
                if(trace)(*trace)[patrols[p]].push_back(a);
                t[p]+=cost;out.fuel[p]-=fc;out.pos[p]=nb[u*6+a];addCell(out.brands,out.pos[p]);}
        };
        for(int p=0;p<P;p++)if(p!=pd.night&&!fuelStop[p]){
            int target=-1;
            if(timeStop[p]&&reached[p]+1<(int)pd.route[p].size())target=spots[pd.route[p][reached[p]+1]].pos;
            else if(k+1<L&&!sol.days[k+1].route[p].empty())target=spots[sol.days[k+1].route[p][0]].pos;
            if(target<0||dist(model,pd.eco[p],out.pos[p],target)>=INF)continue;
            if(k==0)partial(p,target);
            else if(t[p]+dist(model,pd.eco[p],out.pos[p],target)<=T&&out.fuel[p]>=dist(model,pd.eco[p],out.pos[p],target,true))leg(p,target);
        }
        int q=pd.night;
        if(R>=0&&q>=0&&q<P&&targetId[out.pos[q]]>=0){
            int target=out.pos[q],a=dist(model,0,rpos,target);
            if(a<INF&&rt+a<=T){if(trace)traceLeg((*trace)[R],model,0,rpos,target);rt+=a;rpos=target;out.fuel[q]=F;}
            else if(k==0&&a<INF){auto &tb=tables[0];size_t base=(size_t)targetId[target]*N;
                while(rpos!=target){int a2=tb.dir[base+rpos],cost=timeCost(0,rpos);if(a2<0||rt+cost>T)break;if(trace)(*trace)[R].push_back(a2);rt+=cost;rpos=nb[rpos*6+a2];}}
        }
        out.rpos=rpos;
        // A stationary refueler refills any patrol ending on its cell, including
        // patrols other than the selected overnight partner.
        for(int p=0;p<P;p++)if(R>=0&&out.pos[p]==rpos)out.fuel[p]=F;
        if(trace){for(int p=0;p<P;p++)wait((*trace)[patrols[p]],T-t[p]);if(R>=0)wait((*trace)[R],T-rt);for(int i=0;i<A;i++)if(agents[i].kind!=0&&i!=R)wait((*trace)[i],T);}
        return out;
    }
    static int count(const vector<uint64_t>& bits){int n=0;for(uint64_t b:bits)n+=__builtin_popcountll(b);return n;}
    uint64_t coverageKey(const Solution &sol)const {
        int fresh=0;const auto &brands=sol.cache[0].brands;
        for(int b=0;b<blocks;b++)fresh+=__builtin_popcountll(brands[b]&~collected[b]);
        return (uint64_t(fresh)<<32)|uint64_t(count(brands));
    }
    void considerOutput(const Solution &sol) {
        uint64_t key=coverageKey(sol),seen=outputCoverage.load(memory_order_acquire);
        if(key<seen||(key==seen&&sol.score<=outputScore.load(memory_order_relaxed)))return;
        lock_guard<mutex> guard(outputMutex);
        if(output.cache.empty()||make_pair(key,sol.score)>make_pair(coverageKey(output),output.score)){
            output=sol;
            outputScore.store(sol.score,memory_order_relaxed);
            outputCoverage.store(key,memory_order_release);
        }
    }
    void evaluate(Solution &sol,int changed)const {
        // Day k-1 can pre-position toward the modified day's first route node.
        changed=max(0,changed-1);
        if((int)sol.cache.size()!=L){sol.cache.resize(L);changed=0;}
        EndDay in=changed?sol.cache[changed-1]:initial();
        for(int k=changed;k<L;k++){sol.cache[k]=decode(sol,k,in);in=sol.cache[k];}
        vector<uint64_t> fresh(blocks,0);double score=0;
        static const int weights[]={100,60,40};
        for(int k=0;k<L;k++){
            const EndDay &e=sol.cache[k];score+=(k<3?weights[k]:30)*count(e.brands);
            for(int b=0;b<blocks;b++)fresh[b]|=e.brands[b];
            for(int p=0;p<P;p++)if(steps[d+k]>0)score+=(double)(steps[d+k]-e.finish[p])/steps[d+k]/max(1,P);
        }
        for(int b=0;b<blocks;b++)fresh[b]&=~collected[b];score+=1000*count(fresh);
        if(F>0)for(int p=0;p<P;p++)score+=10.0*min((double)in.fuel[p],F/2.0)/(F/2.0)/max(1,P);
        sol.score=score;
    }
    PlanDay blank()const {PlanDay pd;pd.route.resize(P);pd.eco.assign(P,0);return pd;}
    struct Insertion {int delta,p,idx,s;};
    Insertion insertion(const PlanDay &pd,const EndDay &in,int k,int s,bool requireFit=false)const {
        int model=k==0?0:1;Insertion bestIns{INF,-1,0,s};
        for(int p=0;p<P;p++){
            int routeTime=0,u0=in.pos[p];
            if(requireFit)for(int node:pd.route[p]){int v=spots[node].pos;routeTime=min(INF,routeTime+dist(model,pd.eco[p],u0,v));u0=v;}
            for(int i=0;i<=(int)pd.route[p].size();i++){
            int u=i?spots[pd.route[p][i-1]].pos:in.pos[p],v=spots[s].pos;
            int delta=dist(model,pd.eco[p],u,v);
            if(i<(int)pd.route[p].size()){int end=spots[pd.route[p][i]].pos;delta+=dist(model,pd.eco[p],v,end)-dist(model,pd.eco[p],u,end);}
            if(requireFit&&(routeTime>=INF||routeTime+delta>steps[d+k]))continue;
            if(delta<bestIns.delta)bestIns={delta,p,i,s};
            }
        }
        return bestIns;
    }
    vector<unsigned char> covered(const PlanDay &pd,const EndDay &in)const {
        vector<unsigned char> used(brandValues.size(),0);
        for(int u:in.pos)if(cellBrand[u]>=0)used[cellBrand[u]]=1;
        for(auto &r:pd.route)for(int s:r)used[spots[s].brand]=1;
        return used;
    }
    void recreate(PlanDay &pd,const EndDay &in,int k,mt19937 &rng,bool randomized,bool fitAware=false)const {
        auto used=covered(pd,in);
        while(true){vector<Insertion> options(brandValues.size(),{INF,-1,0,-1});
            bool fallback=false;
            for(int s=0;s<(int)spots.size();s++)if(!used[spots[s].brand]){auto ins=insertion(pd,in,k,s,fitAware);auto &opt=options[spots[s].brand];if(ins.delta<opt.delta)opt=ins;}
            options.erase(remove_if(options.begin(),options.end(),[](const Insertion &i){return i.p<0||i.delta>=INF;}),options.end());
            if(options.empty()&&fitAware){
                fallback=true;
                for(int s=0;s<(int)spots.size();s++)if(!used[spots[s].brand]){auto ins=insertion(pd,in,k,s);if(ins.p>=0&&ins.delta<INF)options.push_back(ins);}
            }
            if(options.empty())break;
            sort(options.begin(),options.end(),[](const Insertion&a,const Insertion&b){return a.delta<b.delta;});
            auto ins=options[randomized&&!fallback?rng()%min(3,(int)options.size()):0];
            pd.route[ins.p].insert(pd.route[ins.p].begin()+ins.idx,ins.s);used[spots[ins.s].brand]=1;
            // Keep one over-budget target for partial pre-positioning, rather
            // than burying feasible nodes under an arbitrarily long route.
            if(fallback)break;
        }
    }
    void greedyMeets(PlanDay &pd,const EndDay &in,int k)const {
        if(R<0||P==0)return;
        int model=k==0?0:1,lowest=INF;pd.night=0;
        struct Need {int time,p,idx;};vector<Need> needs;
        for(int p=0;p<P;p++){
            int fuel=in.pos[p]==in.rpos?F:in.fuel[p],u=in.pos[p],t=0;
            for(int j=0;j<(int)pd.route[p].size();j++){
                int v=spots[pd.route[p][j]].pos,cost=dist(model,pd.eco[p],u,v,true);
                if(cost>=INF)continue;
                if(fuel<cost){needs.push_back({t,p,j-1});fuel=F;}
                fuel-=cost;t+=dist(model,pd.eco[p],u,v);u=v;
            }
            if(fuel<lowest){lowest=fuel;pd.night=p;}
        }
        sort(needs.begin(),needs.end(),[](const Need&a,const Need&b){return a.time<b.time;});
        for(auto n:needs)pd.meets.emplace_back(n.p,n.idx);
    }
    Solution greedy(mt19937 &rng,bool randomized=true)const {
        Solution sol;sol.days.resize(L);for(auto &pd:sol.days)pd=blank();
        EndDay in=initial();
        for(int k=0;k<L;k++){
            recreate(sol.days[k],in,k,rng,randomized,true);greedyMeets(sol.days[k],in,k);
            in=decode(sol,k,in);
        }
        evaluate(sol,0);return sol;
    }
    int randomDay(mt19937 &rng)const {return L==1||rng()%2==0?0:1+rng()%(L-1);}
    int mutate(Solution &sol,mt19937 &rng)const {
        int k=randomDay(rng);PlanDay &pd=sol.days[k];if(P==0)return k;
        int p=rng()%P,q=rng()%P,op=rng()%100;
        auto &r=pd.route[p],&s=pd.route[q];
        auto pick=[&](int n){return (int)(rng()%(unsigned)n);};
        if(op<13){ // relocate
            if(!r.empty()){int i=pick(r.size()),node=r[i];r.erase(r.begin()+i);int j=pick(s.size()+1);s.insert(s.begin()+j,node);}
        }else if(op<22){if(!r.empty()&&!s.empty())swap(r[pick(r.size())],s[pick(s.size())]);
        }else if(op<30){if(r.size()>1){int a=pick(r.size()),b=pick(r.size());if(a>b)swap(a,b);reverse(r.begin()+a,r.begin()+b+1);}
        }else if(op<39){if(!r.empty()){int a=pick(r.size()),len=min(1+pick(3),(int)r.size()-a);vector<int> seg(r.begin()+a,r.begin()+a+len);r.erase(r.begin()+a,r.begin()+a+len);int j=pick(s.size()+1);s.insert(s.begin()+j,seg.begin(),seg.end());}
        }else if(op<51){
            EndDay in=k?sol.cache[k-1]:initial();auto used=covered(pd,in);vector<int> opts;
            for(int i=0;i<(int)spots.size();i++)if(!used[spots[i].brand])opts.push_back(i);
            if(!opts.empty()){auto ins=insertion(pd,in,k,opts[pick(opts.size())]);if(ins.p>=0&&ins.delta<INF)pd.route[ins.p].insert(pd.route[ins.p].begin()+ins.idx,ins.s);}
        }else if(op<59){if(!r.empty())r.erase(r.begin()+pick(r.size()));
        }else if(op<65){if(!r.empty()){int j=pick(r.size()),b=spots[r[j]].brand;vector<int> opts;for(int i=0;i<(int)spots.size();i++)if(spots[i].brand==b)opts.push_back(i);r[j]=opts[pick(opts.size())];}
        }else if(op<70){pd.eco[p]^=1;
        }else if(op<84){
            if(R>=0){int mop=pick(5);
                if(mop==0&&pd.meets.size()<max((size_t)8,spots.size()*2))pd.meets.emplace_back(p,r.empty()?-1:pick(r.size()+1)-1);
                else if(mop==1&&!pd.meets.empty())pd.meets.erase(pd.meets.begin()+pick(pd.meets.size()));
                else if(mop==2&&!pd.meets.empty()){auto &m=pd.meets[pick(pd.meets.size())];m.second=max(-1,min((int)pd.route[m.first].size()-1,m.second+(pick(2)?1:-1)*(1+pick(2))));}
                else if(mop==3&&pd.meets.size()>1)swap(pd.meets[pick(pd.meets.size())],pd.meets[pick(pd.meets.size())]);
                else pd.night=pick(P+1)-1;
            }
        }else if(op<91){
            if(p!=q){int a=pick(r.size()+1),b=pick(s.size()+1);vector<int> tail(r.begin()+a,r.end());r.erase(r.begin()+a,r.end());r.insert(r.end(),s.begin()+b,s.end());s.erase(s.begin()+b,s.end());s.insert(s.end(),tail.begin(),tail.end());}
        }else if(!spots.empty()){
            int center=spots[pick(spots.size())].pos,remove=3+pick(6);vector<tuple<int,int,int>> nodes;
            for(int x=0;x<P;x++)for(int j=0;j<(int)pd.route[x].size();j++)nodes.emplace_back(dist(k==0?0:1,0,spots[pd.route[x][j]].pos,center),x,j);
            sort(nodes.begin(),nodes.end());if((int)nodes.size()>remove)nodes.resize(remove);
            sort(nodes.begin(),nodes.end(),[](auto&a,auto&b){return make_pair(get<1>(a),get<2>(a))>make_pair(get<1>(b),get<2>(b));});
            for(auto n:nodes){int x=get<1>(n),j=get<2>(n);pd.route[x].erase(pd.route[x].begin()+j);}
            EndDay in=k?sol.cache[k-1]:initial();recreate(pd,in,k,rng,true);
        }
        return k;
    }
    bool loadWarm(Solution &sol)const {
        if(warm=="-")return false;
        ifstream f(filesystem::u8path(warm));string magic;int oldDay,oldL,oldP,oldH,oldW,oldS;
        if(!(f>>magic>>oldDay>>oldL>>oldP>>oldH>>oldW>>oldS)||magic!="COVERW1"||oldDay!=d-1||oldL<1||oldL>D||oldP!=P||oldH!=H||oldW!=W||oldS<0||oldS>100000)return false;
        // The caller's hashed filename binds the game; this additional geometry
        // signature rejects unrelated maps while allowing spot removal/stock 0.
        uint64_t sig;if(!(f>>sig)||sig!=fingerprint())return false;
        vector<PlanDay> days(oldL);
        unordered_map<int,int> byCell;for(int i=0;i<(int)spots.size();i++)byCell[spots[i].pos]=i;
        for(auto &pd:days){pd=blank();
            for(int p=0;p<P;p++){int eco,n;if(!(f>>eco>>n)||n<0||n>100000)return false;pd.eco[p]=eco==1;
                for(int i=0;i<n;i++){int u;if(!(f>>u))return false;if(byCell.count(u))pd.route[p].push_back(byCell[u]);}}
            int n;if(!(f>>n)||n<0||n>100000)return false;
            for(int i=0;i<n;i++){int p,j;if(!(f>>p>>j))return false;if(p>=0&&p<P)pd.meets.emplace_back(p,max(-1,min(j,(int)pd.route[p].size()-1)));}
            if(!(f>>pd.night)||pd.night<-1||pd.night>=P)return false;
        }
        for(int k=0;k<L&&k+1<oldL;k++)sol.days[k]=move(days[k+1]);
        evaluate(sol,0);return true;
    }
    uint64_t fingerprint()const {
        uint64_t h=1469598103934665603ULL;auto mix=[&](uint64_t n){h^=n;h*=1099511628211ULL;};
        mix(H);mix(W);mix(F);for(int x:terrain)mix(x);for(int x:steps)mix(x);return h;
    }
    void saveWarm(const Solution &sol)const {
        if(warm=="-")return;
        string tmp=warm+".tmp";ofstream f(filesystem::u8path(tmp),ios::trunc);if(!f)return;
        f<<"COVERW1 "<<d<<' '<<L<<' '<<P<<' '<<H<<' '<<W<<' '<<spots.size()<<' '<<fingerprint()<<'\n';
        for(auto &pd:sol.days){for(int p=0;p<P;p++){f<<(int)pd.eco[p]<<' '<<pd.route[p].size();for(int s:pd.route[p])f<<' '<<spots[s].pos;f<<'\n';}
            f<<pd.meets.size();for(auto m:pd.meets)f<<' '<<m.first<<' '<<m.second;f<<'\n'<<pd.night<<'\n';}
        f.close();if(!f){error_code ec;filesystem::remove(filesystem::u8path(tmp),ec);return;}
        // C rename replaces atomically on POSIX. Windows needs MoveFileEx.
#ifdef _WIN32
        atomicReplace(tmp,warm);
#else
        if(rename(tmp.c_str(),warm.c_str())){error_code ec;filesystem::remove(filesystem::u8path(tmp),ec);}
#endif
    }
#ifdef _WIN32
    static void atomicReplace(const string &tmp,const string &path);
#endif
    bool replay(const vector<vector<int>>& actions,vector<uint64_t>& brands)const {
        int T=steps[d];vector<int> pos(A),fuel(A),idx(A),remaining(A),target(A,-1),pending(A),stock(N,0);
        vector<unordered_set<int>> visited(A);brands.assign(blocks,0);
        for(auto s:spots)stock[s.pos]=s.stock;
        auto collect=[&](int i){int u=pos[i];if(agents[i].kind!=0||cellBrand[u]<0||!visited[i].insert(u).second)return;if(stock[u]>0){stock[u]--;addCell(brands,u);}};
        for(int i=0;i<A;i++){pos[i]=agents[i].pos;fuel[i]=agents[i].fuel;collect(i);}
        auto refill=[&]{for(int i=0;i<A;i++)if(agents[i].kind==0&&fuel[i]<F)for(int j=0;j<A;j++)if(agents[j].kind==1&&pos[i]==pos[j]){fuel[i]=F;break;}};
        for(int t=0;t<T;t++){
            refill();
            for(int i=0;i<A;i++)if(remaining[i]==0){
                if(idx[i]>=(int)actions[i].size())return false;
                int a=actions[i][idx[i]++];target[i]=-1;pending[i]=0;
                if(a<0){if(a==numeric_limits<int>::min())return false;remaining[i]=-a;}
                else {
                    if(a>5||terrain[pos[i]]==3)return false;int v=nb[pos[i]*6+a];if(v<0||terrain[v]==3)return false;
                    int fc=fuelCost(pos[i]);if(agents[i].kind==0&&fuel[i]<fc)return false;
                    remaining[i]=timeCost(0,pos[i]);target[i]=v;if(agents[i].kind==0)pending[i]=fc;
                }
            }
            for(int i=0;i<A;i++)if(--remaining[i]==0&&target[i]>=0){fuel[i]-=pending[i];pending[i]=0;pos[i]=target[i];collect(i);}
            refill();
        }
        for(int i=0;i<A;i++)if(remaining[i]!=0||idx[i]!=(int)actions[i].size())return false;
        return true;
    }
    bool emit(const Solution &sol,bool final) {
        vector<vector<int>> actions;EndDay e=decode(sol,0,initial(),&actions);vector<uint64_t> brands;
        if(!replay(actions,brands)||brands!=e.brands){if(failures++<3)cerr<<"cover: skipped plan failing internal replay/coverage check\n";return false;}
        vector<uint64_t> fresh=brands;for(int b=0;b<blocks;b++)fresh[b]&=~collected[b];
        cout<<"{\"actions\":[";
        for(int i=0;i<A;i++){if(i)cout<<',';cout<<'[';for(int j=0;j<(int)actions[i].size();j++){if(j)cout<<',';cout<<actions[i][j];}cout<<']';}
        cout<<"],\"brands\":"<<count(brands)<<",\"new\":"<<count(fresh)<<",\"horizon\":[";
        for(int k=0;k<L;k++){if(k)cout<<',';cout<<count(sol.cache[k].brands);}
        cout<<"],\"score\":"<<fixed<<setprecision(6)<<sol.score<<",\"t\":"<<elapsed()<<",\"final\":"<<(final?"true":"false")<<"}\n"<<flush;
        return true;
    }
    void search(int id,const Solution &warmSol,bool hasWarm) {
        mt19937 rng(seed+(unsigned)id);uniform_real_distribution<double> uniform(0,1);
        uint64_t localEvals=0;bool first=true;
        while(!stop&&elapsed()<seconds){
            double roundStart=elapsed(),budget=max(.02,seconds*.25),roundEnd=min(seconds,roundStart+budget);
            Solution current;
            if(first&&hasWarm&&(id%2==0))current=warmSol;
            else if(uniform(rng)<.7){lock_guard<mutex> guard(bestMutex);current=best;}
            else current=greedy(rng,true);
            first=false;
            {lock_guard<mutex> guard(bestMutex);if(current.score>best.score)best=current;}
            considerOutput(current);
            while(!stop){
                if((localEvals&127)==0&&elapsed()>=roundEnd)break;
                Solution next=current;int changed=mutate(next,rng);evaluate(next,changed);++localEvals;
                double phase=max(0.0,min(1.0,(elapsed()-roundStart)/budget)),temperature=30*pow(.01,phase),delta=next.score-current.score;
                if(delta>=0||uniform(rng)<exp(delta/temperature)){current=move(next);
                    considerOutput(current);
                    if(current.score>bestScore.load(memory_order_relaxed)){lock_guard<mutex> guard(bestMutex);if(current.score>best.score){best=current;bestScore.store(best.score,memory_order_relaxed);}}}
            }
        }
        evaluations.fetch_add(localEvals);
    }
    atomic<double> bestScore{-1e100};
    int run() {
        precompute();double tableTime=elapsed();
        mt19937 rng(seed);best=greedy(rng,false);Solution warmSol=best;bool hasWarm=loadWarm(warmSol);
        considerOutput(best);if(hasWarm)considerOutput(warmSol);
        if(hasWarm&&warmSol.score>best.score)best=warmSol;
        bestScore=best.score;
        emit(output,false);saveWarm(best);double lastEmit=elapsed(),emittedScore=output.score;uint64_t emittedCoverage=coverageKey(output);
        cerr<<"cover: tables="<<fixed<<setprecision(4)<<tableTime<<"s targets="<<targets.size()<<" horizon="<<L<<" threads="<<threads<<'\n';
        vector<thread> pool;for(int i=0;i<threads;i++)pool.emplace_back([&,i]{search(i,warmSol,hasWarm);});
        while(elapsed()<seconds){
            this_thread::sleep_for(chrono::milliseconds(10));Solution snapshot;bool update=false;
            {lock_guard<mutex> guard(outputMutex);uint64_t key=coverageKey(output);if(make_pair(key,output.score)>make_pair(emittedCoverage,emittedScore)&&(elapsed()-lastEmit>=.5||key>emittedCoverage)){snapshot=output;update=true;}}
            if(update&&emit(snapshot,false)){
                emittedScore=snapshot.score;emittedCoverage=coverageKey(snapshot);lastEmit=elapsed();
                {lock_guard<mutex> guard(bestMutex);snapshot=best;}saveWarm(snapshot);
            }
        }
        stop=true;for(auto &t:pool)t.join();emit(output,true);saveWarm(best);
        double searchTime=max(.000001,elapsed()-tableTime);
        cerr<<"cover: evaluations="<<evaluations<<" evaluations/s="<<fixed<<setprecision(0)<<evaluations/searchTime<<" per-thread="<<evaluations/searchTime/threads<<" search_seconds="<<setprecision(4)<<searchTime<<" replay_failures="<<failures<<'\n';
        return 0;
    }
};
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
void Solver::atomicReplace(const string &tmp,const string &path) {
    auto wide=[](const string &s){int n=MultiByteToWideChar(CP_UTF8,0,s.data(),(int)s.size(),nullptr,0);wstring w(n,L'\0');MultiByteToWideChar(CP_UTF8,0,s.data(),(int)s.size(),w.data(),n);return w;};
    auto from=wide(tmp),to=wide(path);
    if(!MoveFileExW(from.c_str(),to.c_str(),MOVEFILE_REPLACE_EXISTING|MOVEFILE_WRITE_THROUGH)){error_code ec;filesystem::remove(filesystem::u8path(tmp),ec);}
}
#endif
int main(){ios::sync_with_stdio(false);cin.tie(nullptr);try{Solver s;if(!s.read()){cerr<<"cover: invalid COVER1 input\n";return 1;}return s.run();}catch(const exception &e){cerr<<"cover: "<<e.what()<<'\n';return 1;}}
