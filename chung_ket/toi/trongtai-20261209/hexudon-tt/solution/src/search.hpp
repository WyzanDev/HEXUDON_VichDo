// Simulated-annealing search over patrol spot sequences and refuel rendezvous (2-day horizon).
#pragma once
#include "planner.hpp"

namespace alpha {

struct Searcher {
    const Ctx& C;
    Evaluator E;
    Rng rng;
    Sol cur, best;
    EvalRes curR, bestR;
    long iters = 0, accepted = 0;
    // telemetry (ALPHA_STATS): counters only, no effect on the search
    static const int NMV = 17;  // insert remove relocate replace swap 2opt legvar insMeet remMeet refMove moveMeet oropt tail cover stop rescue station
    long mvTry[NMV] = {}, mvAcc[NMV] = {}, mvBest[NMV] = {};
    int lastMv = 0;
    double tBest = 0;
    double cycFrac = 0;                          // length of the first cycle as a share of the search (0 = one cooling)
    bool telCurve = false;                       // record the anytime curve (time, brands, servings) of best
    vector<std::array<double, 3>> curve;
    void curvePoint(bool force) {
        if (!telCurve || !bestR.ok) return;
        double t = nowSec();
        if (!force && !curve.empty() && t - curve.back()[0] < 0.1) {
            if (curve.size() >= 2 && curve.back()[1] == bestR.brands && curve.back()[2] == bestR.serv) return;
            curve.back() = {t, (double)bestR.brands, (double)bestR.serv};  // keep the latest value inside a 0.1 s bin
            return;
        }
        curve.push_back({t, (double)bestR.brands, (double)bestR.serv});
    }
    static int mvCat(int mv) {
        return mv >= 106 ? 12 : mv >= 100 ? 11 : mv < 22 ? 0 : mv < 36 ? 1 : mv < 50 ? 2 : mv < 58 ? 3 : mv < 66 ? 4
             : mv < 72 ? 5 : mv < 76 ? 6 : mv < 86 ? 7 : mv < 92 ? 8 : mv < 96 ? 9 : 10;
    }
    vector<int> covCnt;      // today's visit count per spot of cur (valid unless covDirty)
    bool covDirty = true;
    void refreshCov() {
        E.eval(cur);
        covCnt.assign(E.cnt.begin(), E.cnt.begin() + C.nS);
        covDirty = false;
    }

    Searcher(const Ctx& c, uint64_t seed) : C(c), E(&c), rng(seed) { cur = emptySol(); }

    Sol emptySol() const {
        Sol s;
        s.pr.assign(C.nP, {});
        s.rr.assign(C.nR, {});
        if (C.H == 2) {
            for (auto& r : s.pr) r.push_back(WP{BRK, -1, 0});
            for (auto& r : s.rr) r.push_back(RW{BRK, -1, 0});
        }
        return s;
    }

    // ---------- helpers ----------
    int keyBefore(const Sol& s, int i, int p) const {
        for (int q = p - 1; q >= 0; --q) if (s.pr[i][q].key >= 0) return s.pr[i][q].key;
        return C.pStartKey[i];
    }
    int keyFrom(const Sol& s, int i, int p) const {
        for (int q = p; q < (int)s.pr[i].size(); ++q) if (s.pr[i][q].key >= 0) return s.pr[i][q].key;
        return -1;
    }
    int breakIdx(const Sol& s, int i) const {
        for (int q = 0; q < (int)s.pr[i].size(); ++q) if (s.pr[i][q].key < 0) return q;
        return (int)s.pr[i].size();
    }
    // insertion range [lo,hi] for day d
    void dayRange(const Sol& s, int i, int d, int& lo, int& hi) const {
        int b = breakIdx(s, i);
        if (d == 0 || b >= (int)s.pr[i].size()) { lo = 0; hi = b; }
        else { lo = b + 1; hi = s.pr[i].size(); }
    }
    int pickDay() { return (C.H == 2 && rng.nextInt(100) < 35) ? 1 : 0; }
    int bestInsPos(const Sol& s, int i, int k, int lo, int hi, int* deltaOut = nullptr) {
        int bp = lo, bd = INT_MAX;
        for (int p = lo; p <= hi; ++p) {
            int a = keyBefore(s, i, p);
            int nx = keyFrom(s, i, p);
            int d = C.L(0, a, k).t + (nx >= 0 ? C.L(0, k, nx).t - C.L(0, a, nx).t : 0);
            if (d < bd) { bd = d; bp = p; }
        }
        if (deltaOut) *deltaOut = bd;
        return bp;
    }
    int matchedRef(const Sol& s, int i, int w) const {
        int r = s.pr[i][w].ref;
        if (r < 0) return -1;
        int ord = 0;
        for (int q = 0; q < w; ++q) if (s.pr[i][q].ref == r && s.pr[i][q].key >= 0) ++ord;
        const auto& rr = s.rr[r];
        for (int j = 0; j < (int)rr.size(); ++j) if (rr[j].pat == i) { if (ord == 0) return j; --ord; }
        return -1;
    }
    void erasePatrolWP(Sol& s, int i, int w) {
        if (s.pr[i][w].key < 0) return;
        if (s.pr[i][w].ref >= 0) {
            int j = matchedRef(s, i, w);
            int r = s.pr[i][w].ref;
            if (j >= 0) s.rr[r].erase(s.rr[r].begin() + j);
        }
        s.pr[i].erase(s.pr[i].begin() + w);
    }
    int randNonBreak(const vector<WP>& r) {
        if (r.empty()) return -1;
        for (int t = 0; t < 4; ++t) { int w = rng.nextInt(r.size()); if (r[w].key >= 0) return w; }
        return -1;
    }
    // insert meeting: patrol i before index p at key k with refueler r.
    bool insertMeeting(Sol& s, const EvalRes& er, int i, int p, int k, int r, bool asNewWP) {
        int ord = 0;
        for (int q = 0; q < p; ++q) if (s.pr[i][q].ref == r && s.pr[i][q].key >= 0) ++ord;
        const auto& rr = s.rr[r];
        int lo = 0, hi = rr.size();
        int seen = 0;
        for (int j = 0; j < (int)rr.size(); ++j) if (rr[j].pat == i) {
            if (seen == ord - 1) lo = j + 1;
            if (seen == ord) { hi = j; break; }
            ++seen;
        }
        if (lo > hi) return false;
        int tEst = 0;
        bool afterBreak = false;
        for (int q = 0; q < p && q < (int)s.pr[i].size(); ++q) {
            if (s.pr[i][q].key < 0) afterBreak = true;
            if (er.ok && i + 1 < (int)er.pOff.size() && er.pOff[i] + q < er.pOff[i + 1]) tEst = std::max(tEst, er.pArr[er.pOff[i] + q]);
        }
        if (afterBreak) tEst = std::max(tEst, C.dayEnd[0]);
        // the refueler's break position bounds the insertion range by day
        int rb = -1;
        for (int j = 0; j < (int)rr.size(); ++j) if (rr[j].key < 0) rb = j;
        if (rb >= 0) {
            if (afterBreak) lo = std::max(lo, rb + 1); else hi = std::min(hi, rb);
            if (lo > hi) return false;
        }
        int pos = hi;
        if (er.ok && r + 1 < (int)er.rOff.size())
            for (int j = lo; j < hi; ++j) {
                int fl = er.rOff[r] + j;
                if (fl < er.rOff[r + 1] && er.rArr[fl] >= 0 && er.rArr[fl] > tEst) { pos = j; break; }
            }
        s.rr[r].insert(s.rr[r].begin() + pos, RW{k, i, 0});
        if (asNewWP) s.pr[i].insert(s.pr[i].begin() + p, WP{k, r, 0});
        else s.pr[i][p].ref = r;
        return true;
    }


    // ---------- M2a (28/11): refueler stops = runs of consecutive waypoints of one refueler on the same key ----------
    int rDayEnd(const Sol& s, int r) const {  // index of refueler r's break (day-0 waypoints are before it)
        for (int j = 0; j < (int)s.rr[r].size(); ++j) if (s.rr[r][j].key < 0) return j;
        return (int)s.rr[r].size();
    }
    // patrol waypoint index matched with refueler r's waypoint j (inverse of matchedRef), -1 if none
    int matchedPat(const Sol& s, int r, int j) const {
        int i = s.rr[r][j].pat;
        if (i < 0) return -1;
        int ord = 0;
        for (int q = 0; q < j; ++q) if (s.rr[r][q].pat == i) ++ord;
        for (int w = 0; w < (int)s.pr[i].size(); ++w)
            if (s.pr[i][w].ref == r && s.pr[i][w].key >= 0) { if (ord == 0) return w; --ord; }
        return -1;
    }
    // a random day-0 stop [a, b] of refueler r with >= minPat meetings; false if none
    bool pickStop(const Sol& s, int r, int minPat, int& a, int& b) {
        int st[128][2], n = 0, e = rDayEnd(s, r);
        const auto& rr = s.rr[r];
        for (int j = 0; j < e && n < 128;) {
            int k = j, np = 0;
            while (k + 1 < e && rr[k + 1].key == rr[j].key) ++k;
            for (int q = j; q <= k; ++q) if (rr[q].pat >= 0) ++np;
            if (np >= minPat) { st[n][0] = j; st[n][1] = k; ++n; }
            j = k + 1;
        }
        if (n == 0) return false;
        int x = rng.nextInt(n);
        a = st[x][0]; b = st[x][1];
        return true;
    }
    // move refueler r's waypoint j (and its patrol side) to key k; a meeting held at a spot keeps the spot visit half of the
    // time (the meeting becomes a new waypoint right before or after it, whichever detours less)
    void setMeetKey(Sol& s, int r, int j, int k) {
        int w = matchedPat(s, r, j);
        s.rr[r][j].key = k;
        if (w < 0) return;
        int i = s.rr[r][j].pat;
        auto& pr = s.pr[i];
        int old = pr[w].key;
        if (old == k) return;
        if (old < C.nS && rng.nextInt(2)) {
            int a = keyBefore(s, i, w), nx = keyFrom(s, i, w + 1);
            int dB = C.L(0, a, k).t + C.L(0, k, old).t - C.L(0, a, old).t;
            int dA = C.L(0, old, k).t + (nx >= 0 ? C.L(0, k, nx).t - C.L(0, old, nx).t : 0);
            pr[w].ref = -1;
            pr.insert(pr.begin() + (dB <= dA ? w : w + 1), WP{k, r, 0});
        } else pr[w].key = k;
    }
    // drop refueler r's meeting waypoint j and its patrol side (a spot visit stays as a plain visit)
    void dropMeetRW(Sol& s, int r, int j) {
        int w = matchedPat(s, r, j);
        if (w >= 0) {
            int i = s.rr[r][j].pat;
            if (s.pr[i][w].key < C.nS) s.pr[i][w].ref = -1;
            else s.pr[i].erase(s.pr[i].begin() + w);
        }
        s.rr[r].erase(s.rr[r].begin() + j);
    }
    // stop moves (stopMode 2): relocate a stop, merge two consecutive stops, split a patrol off a stop, attach a patrol to a stop
    bool stopMove(Sol& s) {
        const int nR = C.nR;
        int r = rng.nextInt(nR);
        auto& rr = s.rr[r];
        int kind = rng.nextInt(4), a, b;
        if (kind == 0) {  // relocate
            if (!pickStop(s, r, 1, a, b)) return false;
            int k, m = rng.nextInt(3);
            if (m == 0) k = rng.nextInt(C.K);
            else {
                int js[64], nj = 0;
                for (int q = a; q <= b && nj < 64; ++q) if (rr[q].pat >= 0) js[nj++] = q;
                int j = js[rng.nextInt(nj)], w = matchedPat(s, r, j);
                if (w < 0) return false;
                k = m == 1 ? keyBefore(s, rr[j].pat, w) : keyFrom(s, rr[j].pat, w + 1);
            }
            if (k < 0 || k == rr[a].key) return false;
            for (int q = a; q <= b; ++q) setMeetKey(s, r, q, k);
            return true;
        }
        if (kind == 1) {  // merge with the next stop
            if (!pickStop(s, r, 1, a, b)) return false;
            int e = rDayEnd(s, r), c = b + 1;
            if (c >= e) return false;
            while (c + 1 < e && rr[c + 1].key == rr[b + 1].key) ++c;
            bool first = rng.nextInt(2);
            int k = first ? rr[a].key : rr[b + 1].key;
            for (int q = first ? b + 1 : a; q <= (first ? c : b); ++q) setMeetKey(s, r, q, k);
            for (int q = c; q > a; --q) {  // a patrol met twice at the merged stop keeps its first meeting
                int i = rr[q].pat;
                if (i < 0) continue;
                bool dup = false;
                for (int x = a; x < q && !dup; ++x) dup = rr[x].pat == i;
                if (dup) dropMeetRW(s, r, q);
            }
            return true;
        }
        if (kind == 2) {  // split one patrol off a stop to a key next to its meeting, as a stop right before / after
            if (!pickStop(s, r, 2, a, b)) return false;
            int js[64], nj = 0;
            for (int q = a; q <= b && nj < 64; ++q) if (rr[q].pat >= 0) js[nj++] = q;
            int j = js[rng.nextInt(nj)];
            bool l2 = C.P.leaveRule == 2 && rng.nextInt(2) && curR.ok;
            if (l2) {  // L2: the latest-arriving patrol of the stop is met on its way, after the others
                int bt = -1;
                for (int x = 0; x < nj; ++x) {
                    int w2 = matchedPat(s, r, js[x]), pi = rr[js[x]].pat;
                    if (w2 < 0 || curR.pOff.size() <= (size_t)pi + 1) continue;
                    int fl = curR.pOff[pi] + w2;
                    if (fl < curR.pOff[pi + 1] && curR.pArr[fl] > bt) { bt = curR.pArr[fl]; j = js[x]; }
                }
            }
            int i = rr[j].pat, w = matchedPat(s, r, j);
            if (w < 0) return false;
            for (int q = a; q <= b; ++q) if (q != j && rr[q].pat == i) return false;
            int k = (l2 || rng.nextInt(2)) ? keyBefore(s, i, w) : keyFrom(s, i, w + 1);
            if (k < 0 || k == rr[a].key) return false;
            RW x = rr[j];
            rr.erase(rr.begin() + j);
            int jj = l2 ? b : rng.nextInt(2) ? a : b;  // b = one past the stop's end after the erase
            rr.insert(rr.begin() + jj, x);
            setMeetKey(s, r, jj, k);
            return true;
        }
        // attach: a patrol not served at the stop gets a meeting there (half of the time it gives up another meeting first)
        if (!pickStop(s, r, 1, a, b)) return false;
        int i = rng.nextInt(C.nP);
        for (int q = a; q <= b; ++q) if (rr[q].pat == i) return false;
        int k = rr[a].key;
        if (rng.nextInt(2)) {
            int ms[64][2], nm = 0;
            for (int r2 = 0; r2 < nR; ++r2)
                for (int j = 0; j < rDayEnd(s, r2) && nm < 64; ++j)
                    if (s.rr[r2][j].pat == i && !(r2 == r && j >= a && j <= b)) { ms[nm][0] = r2; ms[nm][1] = j; ++nm; }
            if (nm > 0) {
                int x = rng.nextInt(nm);
                if (ms[x][0] == r && ms[x][1] < a) { --a; --b; }
                dropMeetRW(s, ms[x][0], ms[x][1]);
            }
        }
        int jj = b + 1, ordB = 0;
        for (int q = 0; q < jj; ++q) if (rr[q].pat == i) ++ordB;
        auto& pr = s.pr[i];
        int lo = 0, hi = breakIdx(s, i), seen = 0;
        for (int w = 0; w < (int)pr.size(); ++w)
            if (pr[w].ref == r && pr[w].key >= 0) {
                if (seen == ordB - 1) lo = w + 1;
                if (seen == ordB) { hi = std::min(hi, w); break; }
                ++seen;
            }
        if (lo > hi) return false;
        int p = bestInsPos(s, i, k, lo, hi);
        pr.insert(pr.begin() + p, WP{k, r, 0});
        rr.insert(rr.begin() + jj, RW{k, i, 0});
        return true;
    }

    // M2b rescue: a patrol short of fuel gets a refuel meeting before its first deficit (soft mode), or at dawn when it has no
    // meeting today and little fuel (then also a visit of the nearest spot of a brand not covered today right after it)
    bool rescueMove(Sol& s) {
        const int nP = C.nP, nR = C.nR;
        int tg[64], kind[64], nt = 0;
        bool haveNeg = !curR.negAt.empty();
        for (int i = 0; i < nP && nt < 64; ++i) {
            if (haveNeg && curR.negAt[i] >= 0) { tg[nt] = i; kind[nt++] = 0; continue; }
            if (C.pStartFuel[i] * 4 >= C.B->fuelLimit) continue;
            bool meet = false;
            for (int w = 0; w < breakIdx(s, i) && !meet; ++w) meet = s.pr[i][w].ref >= 0;
            if (!meet) { tg[nt] = i; kind[nt++] = 1; }
        }
        if (nt == 0) return false;
        int x = rng.nextInt(nt), i = tg[x];
        auto& pr = s.pr[i];
        int p = 0;
        if (kind[x] == 0) {
            int w = std::min(curR.negAt[i], breakIdx(s, i)), lo = 0;
            for (int q = 0; q < w; ++q) if (pr[q].ref >= 0) lo = q + 1;
            p = lo + rng.nextInt(w - lo + 1);
        }
        int a = keyBefore(s, i, p), nx = keyFrom(s, i, p);
        if (nx >= 0 && p >= breakIdx(s, i)) nx = -1;
        // least-detour key (best half of the time, else one of the 5 best)
        int bk[5], bd[5], nb = 0;
        for (int k = 0; k < C.K; ++k) {
            const Leg& l1 = C.L(0, a, k);
            if (l1.t >= (1 << 20) || l1.f > C.B->fuelLimit) continue;
            int d = l1.t + (nx >= 0 ? C.L(0, k, nx).t - C.L(0, a, nx).t : 0);
            if (kind[x] == 0 && l1.f > std::max(0, C.pStartFuel[i])) d += 2;  // mild preference for keys reachable on the fuel left
            if (nb == 5 && d >= bd[4]) continue;
            int q = nb < 5 ? nb++ : 4;
            bk[q] = k; bd[q] = d;
            for (; q > 0 && bd[q] < bd[q - 1]; --q) { std::swap(bd[q], bd[q - 1]); std::swap(bk[q], bk[q - 1]); }
        }
        if (nb == 0) return false;
        int k = bk[rng.nextInt(2) ? 0 : rng.nextInt(nb)];
        // refueler nearest to k over its day-0 keys (and dawn key)
        int rb = 0, rd = INT_MAX;
        for (int r = 0; r < nR; ++r) {
            int d = C.L(0, C.rStartKey[r], k).t, e = rDayEnd(s, r);
            for (int j = 0; j < e; ++j) d = std::min(d, C.L(0, s.rr[r][j].key, k).t);
            if (rng.nextInt(4) == 0) d += rng.nextInt(10);
            if (d < rd) { rd = d; rb = r; }
        }
        if (!insertMeeting(s, curR, i, p, k, rb, true)) return false;
        if (kind[x] == 1) {  // idle patrol: visit the nearest spot of a brand not covered today
            if (covDirty) refreshCov();
            const Board& b = *C.B;
            vector<char> brCov(std::max(1, b.nBrands), 0);
            for (int q = 0; q < C.nS; ++q) if (covCnt[q] > 0) brCov[b.spots[q].brand] = 1;
            int bs = -1, bt = INT_MAX;
            for (int q = 0; q < C.nS; ++q) {
                if (brCov[b.spots[q].brand]) continue;
                int t = C.L(0, k, q).t + rng.nextInt(4);
                if (t < bt) { bt = t; bs = q; }
            }
            if (bs >= 0) pr.insert(pr.begin() + p + 1, WP{bs, -1, 0});
        }
        return true;
    }

    // M2c (28/11, docs/THIET_KE_M2.md 7.1): consolidate 1-3 consecutive day-0 stops of a refueler into one station at the key
    // c minimizing  sum over the served patrols of d(prev_i, c) + d(c, next_i) - d(prev_i, next_i)  plus half the refueler's
    // own detour d(rPrev, c) + d(c, rNext) - d(rPrev, rNext)  (fastest legs; prev/next = the patrol's / refueler's neighbour
    // keys around the meeting); best key 2/3 of the time, else one of the 3 best. A patrol met twice keeps its first meeting.
    bool stationMove(Sol& s) {
        int r = rng.nextInt(C.nR);
        auto& rr = s.rr[r];
        int e = rDayEnd(s, r);
        int st[128][2], n = 0;
        for (int j = 0; j < e && n < 128;) {
            int k = j;
            while (k + 1 < e && rr[k + 1].key == rr[j].key) ++k;
            st[n][0] = j; st[n][1] = k; ++n;
            j = k + 1;
        }
        if (n == 0) return false;
        int x = rng.nextInt(n), len = 1 + rng.nextInt(3);
        int a = st[x][0], b = st[std::min(n - 1, x + len - 1)][1];
        int pa[64], pp[64], pn[64], np = 0;
        for (int q = a; q <= b && np < 64; ++q) {
            int i = rr[q].pat;
            if (i < 0) continue;
            int w = matchedPat(s, r, q);
            if (w < 0) continue;
            pa[np] = keyBefore(s, i, w); pn[np] = keyFrom(s, i, w + 1); pp[np] = i;
            if (pn[np] >= 0 && w + 1 >= breakIdx(s, i)) pn[np] = -1;
            ++np;
        }
        if (np == 0) return false;
        int rPrev = a > 0 ? rr[a - 1].key : C.rStartKey[r], rNext = b + 1 < e ? rr[b + 1].key : -1;
        int bk[3], bd[3], nb = 0;
        for (int k = 0; k < C.K; ++k) {
            long d = 0;
            for (int q = 0; q < np; ++q) {
                const Leg& l1 = C.L(0, pa[q], k);
                if (l1.t >= (1 << 20)) { d = LONG_MAX / 4; break; }
                d += l1.t + (pn[q] >= 0 ? C.L(0, k, pn[q]).t - C.L(0, pa[q], pn[q]).t : 0);
            }
            if (d >= LONG_MAX / 4) continue;
            const Leg& lr = C.L(0, rPrev, k);
            if (lr.t >= (1 << 20)) continue;
            d += (lr.t + (rNext >= 0 ? C.L(0, k, rNext).t - C.L(0, rPrev, rNext).t : 0)) / 2;
            int di = (int)std::min<long>(d, INT_MAX / 2);
            if (nb == 3 && di >= bd[2]) continue;
            int q = nb < 3 ? nb++ : 2;
            bk[q] = k; bd[q] = di;
            for (; q > 0 && bd[q] < bd[q - 1]; --q) { std::swap(bd[q], bd[q - 1]); std::swap(bk[q], bk[q - 1]); }
        }
        if (nb == 0) return false;
        int c = bk[rng.nextInt(3) ? 0 : rng.nextInt(nb)];
        bool changed = false;
        for (int q = b; q >= a; --q) if (rr[q].pat < 0 && rr[q].key != c) { rr.erase(rr.begin() + q); --b; changed = true; }
        for (int q = a; q <= b; ++q) if (rr[q].key != c) { setMeetKey(s, r, q, c); changed = true; }
        for (int q = b; q > a; --q) {  // a patrol met twice at the station keeps its first meeting
            int i = rr[q].pat;
            if (i < 0) continue;
            bool dup = false;
            for (int y = a; y < q && !dup; ++y) dup = rr[y].pat == i;
            if (dup) { dropMeetRW(s, r, q); changed = true; }
        }
        return changed;
    }

    // ---------- moves ----------
    // ---- LNS / ALNS move (artifacts/alns-20261207/alns_patch.py) ----
    static const int RD = 4, RR = 3;
    double rrW[RD][RR] = {{1, 1, 1}, {1, 1, 1}, {1, 1, 1}, {1, 1, 1}}, rrSc[RD][RR] = {}, rrN[RD][RR] = {};
    int rrSeg = 0, rrLD = 0, rrLR = 0, rrOut = 0, rrDayState = -1;
    bool rrPend = false;
    long rrUse[RD][RR] = {}, rrWin[RD][RR] = {};
    vector<int> rrTime, rrCnt;
    vector<char> rrHas;
    bool rrDayOn() {
        if (rrDayState < 0) {
            rrDayState = 1;
            if (C.P.rrShort > 0 && !C.B->daySteps.empty()) {
                vector<int> d(C.B->daySteps.begin(), C.B->daySteps.end());
                std::sort(d.begin(), d.end());
                double med = d.size() % 2 ? d[d.size() / 2] : 0.5 * (d[d.size() / 2 - 1] + d[d.size() / 2]);
                if (C.S < C.P.rrShort * med) rrDayState = 0;
            }
        }
        return rrDayState == 1;
    }
    void rrFeedback() {
        if (!rrPend) return;
        static const double SC[4] = {0, 13, 9, 33};
        rrSc[rrLD][rrLR] += SC[rrOut]; rrN[rrLD][rrLR] += 1; ++rrUse[rrLD][rrLR]; if (rrOut == 3) ++rrWin[rrLD][rrLR];
        rrPend = false; rrOut = 0;
        if (++rrSeg >= 100) {
            rrSeg = 0;
            for (int d = 0; d < RD; ++d) for (int r = 0; r < RR; ++r) {
                if (rrN[d][r] > 0) rrW[d][r] = std::max(0.05, 0.9 * rrW[d][r] + 0.1 * rrSc[d][r] / rrN[d][r]);
                rrSc[d][r] = 0; rrN[d][r] = 0;
            }
        }
    }
    int rrRouteTime(const Sol& s, int i) const {
        int lo, hi; dayRange(s, i, 0, lo, hi);
        int t = 0, a = C.pStartKey[i];
        for (int q = lo; q < hi; ++q) { int k = s.pr[i][q].key; if (k < 0) continue; t += C.L(0, a, k).t; a = k; }
        return t;
    }
    bool ruinRecreate(Sol& s) {
        const Board& b = *C.B;
        const int nP = C.nP, nS = C.nS, S = C.dayEnd[0];
        int dop = 0, rop = 0;
        if (C.P.rrAdapt) {  // roulette over the operator pairs
            double tot = 0;
            for (int d = 0; d < RD; ++d) for (int r = 0; r < RR; ++r) tot += rrW[d][r];
            double x = rng.nextD() * tot;
            for (int d = 0; d < RD && x >= 0; ++d) for (int r = 0; r < RR; ++r) { x -= rrW[d][r]; if (x < 0) { dop = d; rop = r; break; } }
        }
        rrPend = true; rrLD = dop; rrLR = rop; rrOut = 0;
        struct RV { int d, i, q; };
        vector<RV> all;  // plain day-0 visits with a sort key
        int seed = -1;
        if (dop == 0) {
            int i0 = rng.nextInt(nP), lo, hi; dayRange(s, i0, 0, lo, hi);
            vector<int> plain;
            for (int q = lo; q < hi; ++q) if (s.pr[i0][q].key >= 0 && s.pr[i0][q].key < nS && s.pr[i0][q].ref < 0) plain.push_back(q);
            if (plain.empty()) return false;
            seed = s.pr[i0][plain[rng.nextInt(plain.size())]].key;
        }
        int segI = rng.nextInt(nP);
        for (int i = 0; i < nP; ++i) {
            int l2, h2; dayRange(s, i, 0, l2, h2);
            int prev = C.pStartKey[i];
            for (int q = l2; q < h2; ++q) {
                const WP& w = s.pr[i][q];
                if (w.key < 0) continue;
                int nx = keyFrom(s, i, q + 1);
                if (w.key < nS && w.ref < 0) {
                    int key = 0;
                    if (dop == 0) key = std::min(C.L(0, seed, w.key).t, C.L(0, w.key, seed).t) + rng.nextInt(1 + std::max(0, C.P.rrNoise));
                    else if (dop == 1) key = rng.nextInt(1 << 20);
                    else if (dop == 2) key = (i == segI) ? q : (1 << 20) + q;
                    else {  // worst detour first
                        int det = C.L(0, prev, w.key).t + (nx >= 0 ? C.L(0, w.key, nx).t - C.L(0, prev, nx).t : 0);
                        key = -det * 8 + rng.nextInt(1 + std::max(0, C.P.rrNoise) * 8);
                    }
                    all.push_back({key, i, q});
                }
                prev = w.key;
            }
        }
        if (all.empty()) return false;
        std::sort(all.begin(), all.end(), [](const RV& a, const RV& c) { return a.d < c.d; });
        int k = C.P.rrMin + rng.nextInt(std::max(1, C.P.rrMax - C.P.rrMin + 1));
        k = std::min<int>(k, all.size());
        if (dop == 2) {  // contiguous run of plain visits of route segI, random start
            vector<RV> mine;
            for (auto& v : all) if (v.i == segI) mine.push_back(v);
            if (mine.empty()) return false;
            k = std::min<int>(k, mine.size());
            int segA = rng.nextInt(mine.size() - k + 1);
            all.assign(mine.begin() + segA, mine.begin() + segA + k);
        }
        E.eval(s);  // today's visit counts of the plan before the ruin
        rrCnt.assign(E.cnt.begin(), E.cnt.begin() + nS);
        vector<int> cand;
        vector<vector<int>> rm(nP);
        for (int t = 0; t < k; ++t) {
            int sp = s.pr[all[t].i][all[t].q].key;
            rm[all[t].i].push_back(all[t].q);
            if (rrCnt[sp] > 0) --rrCnt[sp];
            if (std::find(cand.begin(), cand.end(), sp) == cand.end()) cand.push_back(sp);
        }
        for (int i = 0; i < nP; ++i) {
            std::sort(rm[i].rbegin(), rm[i].rend());
            for (int q : rm[i]) s.pr[i].erase(s.pr[i].begin() + q);
        }
        if (C.P.rrCand > 0) {  // nearest spots to the removed ones
            vector<std::pair<int, int>> near;
            for (int sp = 0; sp < nS; ++sp) {
                if (std::find(cand.begin(), cand.end(), sp) != cand.end()) continue;
                int d = INT_MAX;
                for (int c0 = 0; c0 < k && c0 < (int)cand.size(); ++c0) d = std::min(d, C.L(0, cand[c0], sp).t);
                near.push_back({d, sp});
            }
            int m = std::min<int>(C.P.rrCand, near.size());
            std::partial_sort(near.begin(), near.begin() + m, near.end());
            for (int t = 0; t < m; ++t) cand.push_back(near[t].second);
        }
        rrHas.assign((size_t)nP * nS, 0);  // which patrol already visits which spot today (after the ruin)
        rrTime.assign(nP, 0);
        for (int i = 0; i < nP; ++i) {
            int l2, h2; dayRange(s, i, 0, l2, h2);
            for (int q = l2; q < h2; ++q) { int kk = s.pr[i][q].key; if (kk >= 0 && kk < nS) rrHas[(size_t)i * nS + kk] = 1; }
            rrTime[i] = rrRouteTime(s, i);
        }
        for (int guard = 0; guard < 64; ++guard) {
            int bc = -1, bi = -1, bp = -1; double bval = -1e18;
            for (int c = 0; c < (int)cand.size(); ++c) {
                int sp = cand[c];
                if (rrCnt[sp] >= b.spots[sp].stock) continue;
                int d1 = INT_MAX, d2 = INT_MAX, i1 = -1, p1 = -1;
                for (int i = 0; i < nP; ++i) {
                    if (rrHas[(size_t)i * nS + sp]) continue;
                    int l2, h2; dayRange(s, i, 0, l2, h2);
                    int d, p = bestInsPos(s, i, sp, l2, h2, &d);
                    if (rrTime[i] + d > S) continue;
                    if (d < d1) { d2 = d1; d1 = d; i1 = i; p1 = p; } else if (d < d2) d2 = d;
                }
                if (i1 < 0) continue;
                double val;
                if (rop == 0) val = (d2 == INT_MAX ? 1e6 : (double)(d2 - d1)) - 1e-3 * d1;   // regret-2
                else if (rop == 1) val = -(double)d1;                                         // cheapest
                else val = -(double)d1 - rng.nextInt(1 + std::max(0, C.P.rrNoise));          // cheapest, noisy
                if (val > bval) { bval = val; bc = c; bi = i1; bp = p1; }
            }
            if (bc < 0) break;
            int sp = cand[bc];
            s.pr[bi].insert(s.pr[bi].begin() + bp, WP{sp, -1, 0});
            rrHas[(size_t)bi * nS + sp] = 1;
            rrTime[bi] = rrRouteTime(s, bi);
            rrCnt[sp]++;
        }
        return true;
    }

    bool mutate(Sol& s) {
        if (rrPend) rrFeedback();
        int nP = C.nP, nR = C.nR;
        if (nP == 0) return false;
        int mv = rng.nextInt(C.P.extraMoves ? 112 : 100);
        lastMv = mvCat(mv);
        if (C.P.stopMode >= 2 && nR > 0 && rng.nextInt(1000) < C.P.stopMv) { lastMv = 14; return stopMove(s); }
        if (C.P.rescue > 0 && nR > 0 && rng.nextInt(1000) < C.P.rescueMv) { lastMv = 15; return rescueMove(s); }
        if (C.P.stationMv > 0 && nR > 0 && rng.nextInt(1000) < C.P.stationMv) { lastMv = 16; return stationMove(s); }
        if (C.P.meetIns > 0 && nR > 0 && rng.nextInt(1000) < C.P.meetIns) {  // P29 compound: far uncovered brand + refuel before it
            lastMv = 13;  // shares the "cover" telemetry slot (coverMove is off in production)
            if (covDirty) refreshCov();
            const Board& b = *C.B;
            vector<char> brCov(std::max(1, b.nBrands), 0);
            for (int q = 0; q < C.nS; ++q) if (covCnt[q] > 0) brCov[b.spots[q].brand] = 1;
            int cand[256], nc = 0;
            for (int q = 0; q < C.nS && nc < 256; ++q) if (!brCov[b.spots[q].brand]) cand[nc++] = q;
            if (nc == 0) return false;
            int sp = cand[rng.nextInt(nc)];
            int bi = -1, bp = 0, bd = INT_MAX;
            for (int j = 0; j < nP; ++j) {
                int lo, hi, d;
                dayRange(s, j, 0, lo, hi);
                int p = bestInsPos(s, j, sp, lo, hi, &d);
                if (rng.nextInt(3) == 0) d += rng.nextInt(10);  // some diversity in the patrol choice
                if (d < bd) { bd = d; bi = j; bp = p; }
            }
            if (bi < 0) return false;
            s.pr[bi].insert(s.pr[bi].begin() + bp, WP{sp, -1, 0});
            int mp = rng.nextInt(bp + 1);  // meeting at a waypoint position before the new visit
            int k = keyBefore(s, bi, mp);
            if (!insertMeeting(s, curR, bi, mp, k, rng.nextInt(nR), true)) return true;  // keep the plain insertion
            return true;
        }
        if (C.P.fastIns > 0 && rng.nextInt(1000) < C.P.fastIns) {  // P15 compound: fast legs + one more visit
            lastMv = 13;  // shares the "cover" telemetry slot (coverMove is off in production)
            int i = rng.nextInt(nP);
            auto& r = s.pr[i];
            int lo, hi;
            dayRange(s, i, 0, lo, hi);
            bool changed = false;
            for (int q = lo; q < hi; ++q)
                if (r[q].key >= 0 && r[q].var != 0 && (rng.nextInt(2) || hi - lo <= 2)) { r[q].var = 0; changed = true; }
            int bsp = -1, bp = lo, bd = INT_MAX;
            for (int t = 0; t < 8; ++t) {
                int sp = rng.nextInt(C.nS);
                bool on = false;
                for (int q = lo; q < hi && !on; ++q) if (r[q].key == sp) on = true;
                if (on) continue;
                int d, p = bestInsPos(s, i, sp, lo, hi, &d);
                if (d < bd) { bd = d; bp = p; bsp = sp; }
            }
            if (bsp < 0) return changed;
            r.insert(r.begin() + bp, WP{bsp, -1, 0});
            return true;
        }
        if (C.P.coverMove > 0 && rng.nextInt(1000) < C.P.coverMove) {  // insert a spot of a brand not covered today
            lastMv = 13;
            if (covDirty) refreshCov();
            const Board& b = *C.B;
            vector<char> brCov(std::max(1, b.nBrands), 0);
            for (int q = 0; q < C.nS; ++q) if (covCnt[q] > 0) brCov[b.spots[q].brand] = 1;
            int cand[256], nc = 0;
            for (int q = 0; q < C.nS && nc < 256; ++q) if (!brCov[b.spots[q].brand]) cand[nc++] = q;
            if (nc == 0) return false;
            int sp = cand[rng.nextInt(nc)];
            // cheapest insertion over all patrols (day 0)
            int bi = -1, bp = 0, bd = INT_MAX;
            for (int j = 0; j < nP; ++j) {
                int lo, hi, d;
                dayRange(s, j, 0, lo, hi);
                int p = bestInsPos(s, j, sp, lo, hi, &d);
                if (d < bd) { bd = d; bi = j; bp = p; }
            }
            if (bi < 0) return false;
            s.pr[bi].insert(s.pr[bi].begin() + bp, WP{sp, -1, 0});
            return true;
        }
        if (C.P.rrMv > 0 && rrDayOn() && rng.nextInt(1000) < C.P.rrMv) { lastMv = 13; return ruinRecreate(s); }
        int i = rng.nextInt(nP);
        auto& r = s.pr[i];
        if (mv >= 100 && mv < 106) {  // or-opt: move a segment of 1-3 plain visits within the route
            int len = 1 + rng.nextInt(3);
            if ((int)r.size() < len + 1) return false;
            int a = rng.nextInt(r.size() - len + 1);
            for (int q = a; q < a + len; ++q) if (r[q].ref >= 0 || r[q].key < 0) return false;
            vector<WP> seg(r.begin() + a, r.begin() + a + len);
            r.erase(r.begin() + a, r.begin() + a + len);
            int lo, hi;
            dayRange(s, i, 0, lo, hi);
            if (rng.nextInt(2)) std::reverse(seg.begin(), seg.end());
            // best position by delta of inserting the segment
            int bp = lo, bd = INT_MAX;
            for (int p = lo; p <= hi; ++p) {
                int x = keyBefore(s, i, p), nx = keyFrom(s, i, p);
                int d = C.L(0, x, seg.front().key).t + (nx >= 0 ? C.L(0, seg.back().key, nx).t - C.L(0, x, nx).t : 0);
                if (p == a) d += 1;  // discourage the identity move
                if (d < bd) { bd = d; bp = p; }
            }
            r.insert(r.begin() + bp, seg.begin(), seg.end());
            return true;
        } else if (mv >= 106) {  // exchange route tails between two patrols (day-0 parts, no meetings)
            int j = rng.nextInt(nP);
            if (j == i) return false;
            auto& r2 = s.pr[j];
            int b1 = breakIdx(s, i), b2 = breakIdx(s, j);
            int c1 = rng.nextInt(b1 + 1), c2 = rng.nextInt(b2 + 1);
            for (int q = c1; q < b1; ++q) if (r[q].ref >= 0) return false;
            for (int q = c2; q < b2; ++q) if (r2[q].ref >= 0) return false;
            vector<WP> t1(r.begin() + c1, r.begin() + b1), t2(r2.begin() + c2, r2.begin() + b2);
            if (t1.empty() && t2.empty()) return false;
            r.erase(r.begin() + c1, r.begin() + b1);
            r.insert(r.begin() + c1, t2.begin(), t2.end());
            r2.erase(r2.begin() + c2, r2.begin() + b2);
            r2.insert(r2.begin() + c2, t1.begin(), t1.end());
            return true;
        }
        if (mv >= 100) return false;
        if (mv < 22) {  // insert a spot
            int sp = rng.nextInt(C.nS);
            int d = pickDay(), lo, hi;
            dayRange(s, i, d, lo, hi);
            for (int q = lo; q < hi; ++q) if (r[q].key == sp) return false;
            int p = (rng.nextInt(4) == 0) ? lo + rng.nextInt(hi - lo + 1) : bestInsPos(s, i, sp, lo, hi);
            r.insert(r.begin() + p, WP{sp, -1, 0});
            return true;
        } else if (mv < 36) {  // remove a waypoint
            int w = randNonBreak(r);
            if (w < 0) return false;
            erasePatrolWP(s, i, w);
            return true;
        } else if (mv < 50) {  // relocate a plain visit
            int w = randNonBreak(r);
            if (w < 0 || r[w].ref >= 0) return false;
            WP x = r[w];
            r.erase(r.begin() + w);
            int j = rng.nextInt(nP);
            int d = pickDay(), lo, hi;
            dayRange(s, j, d, lo, hi);
            for (int q = lo; q < hi; ++q) if (s.pr[j][q].key == x.key) return true;  // pure removal
            int p = bestInsPos(s, j, x.key, lo, hi);
            s.pr[j].insert(s.pr[j].begin() + p, x);
            return true;
        } else if (mv < 58) {  // replace a visit by another spot (often same brand)
            int w = randNonBreak(r);
            if (w < 0 || r[w].ref >= 0 || r[w].key >= C.nS) return false;
            int sp;
            if (rng.nextInt(2)) {
                int br = C.B->spots[r[w].key].brand;
                int cands[64], nc = 0;
                for (int q = 0; q < C.nS && nc < 64; ++q) if (q != r[w].key && C.B->spots[q].brand == br) cands[nc++] = q;
                if (nc == 0) return false;
                sp = cands[rng.nextInt(nc)];
            } else sp = rng.nextInt(C.nS);
            r[w].key = sp;
            return true;
        } else if (mv < 66) {  // swap two plain visits (any patrols)
            int j = rng.nextInt(nP);
            int a = randNonBreak(r), b = randNonBreak(s.pr[j]);
            if (a < 0 || b < 0) return false;
            if (r[a].ref >= 0 || s.pr[j][b].ref >= 0) return false;
            std::swap(r[a].key, s.pr[j][b].key);
            return true;
        } else if (mv < 72) {  // 2-opt within route (no meetings/breaks inside)
            if (r.size() < 3) return false;
            int a = rng.nextInt(r.size()), b = rng.nextInt(r.size());
            if (a > b) std::swap(a, b);
            if (b - a < 1) return false;
            for (int q = a; q <= b; ++q) if (r[q].ref >= 0 || r[q].key < 0) return false;
            std::reverse(r.begin() + a, r.begin() + b + 1);
            return true;
        } else if (mv < 76) {  // change leg variant (patrol or refueler)
            if (nR > 0 && rng.nextInt(4) == 0) {
                auto& rr = s.rr[rng.nextInt(nR)];
                if (rr.empty()) return false;
                int j = rng.nextInt(rr.size());
                if (rr[j].key < 0) return false;
                rr[j].var = rng.nextInt(C.nv);
                return true;
            }
            int w = randNonBreak(r);
            if (w < 0) return false;
            r[w].var = rng.nextInt(C.nv);
            return true;
        } else if (mv < 86) {  // insert meeting
            if (nR == 0) return false;
            int rf = rng.nextInt(nR);
            int p = rng.nextInt(r.size() + 1);
            int mode = rng.nextInt(3);
            if (mode == 0 && p < (int)r.size() && r[p].ref < 0 && r[p].key >= 0)
                return insertMeeting(s, curR, i, p, r[p].key, rf, false);
            int k = (mode == 1) ? keyBefore(s, i, p) : rng.nextInt(C.K);
            return insertMeeting(s, curR, i, p, k, rf, true);
        } else if (mv < 92) {  // remove meeting
            int ms[256], nm = 0;
            for (int w = 0; w < (int)r.size() && nm < 256; ++w) if (r[w].ref >= 0 && r[w].key >= 0) ms[nm++] = w;
            if (nm == 0) return false;
            int w = ms[rng.nextInt(nm)];
            int j = matchedRef(s, i, w);
            if (j >= 0) s.rr[r[w].ref].erase(s.rr[r[w].ref].begin() + j);
            if (rng.nextInt(2) || r[w].key >= C.nS) r.erase(r.begin() + w);
            else r[w].ref = -1;
            return true;
        } else if (mv < 96) {  // refueler free move add/remove
            if (nR == 0) return false;
            int rf = rng.nextInt(nR);
            auto& rr = s.rr[rf];
            if (rng.nextInt(2) && !rr.empty()) {
                int j = rng.nextInt(rr.size());
                if (rr[j].pat >= 0 || rr[j].key < 0) return false;
                rr.erase(rr.begin() + j);
            } else {
                int j = rng.nextInt(rr.size() + 1);
                rr.insert(rr.begin() + j, RW{rng.nextInt(C.K), -1, 0});
            }
            return true;
        } else {  // move meeting location
            int ms[256], nm = 0;
            for (int w = 0; w < (int)r.size() && nm < 256; ++w) if (r[w].ref >= 0 && r[w].key >= 0) ms[nm++] = w;
            if (nm == 0) return false;
            int w = ms[rng.nextInt(nm)];
            int j = matchedRef(s, i, w);
            int k = rng.nextInt(2) ? keyBefore(s, i, w) : rng.nextInt(C.K);
            r[w].key = k;
            if (j >= 0) s.rr[r[w].ref][j].key = k;
            return true;
        }
    }

    double deadline = 1e18;
    double lastRepair = -1e9;      // M1 telemetry / rate limit
    long nRepair = 0, nRepairWin = 0, nPull = 0;
    // publishing improving plans while annealing (day mode streams them to the server): called with the thread's best
    // at most every pubGap seconds, only when it improved since the last call
    std::function<void(const Sol&)> pub;
    double pubGap = 0.5, lastPub = 0;
    bool pubDirty = false;
    // P19 (25/11): with periodic publishing (pubGap > 0), plans at today's upper bound still go out at once (ubFreeze)
    std::function<void(const Sol&)> pubNow;
    bool nowDirty = false;

    // cheap constructive heuristic (no full evaluation): brand coverage first, then fill each patrol by
    // cheapest insertion under the step budget (fastest-path times, ignoring fuel)
    double fgNoise = 0;  // P29 partInit: multiplicative noise on insertion costs (0 = deterministic)
    void fastGreedy(bool force = false) {
        int nP = C.nP, S = C.S;
        vector<vector<int>> rt(nP);
        vector<int> tm(nP, 0);
        auto routeTime = [&](int i) {
            int t = 0, a = C.pStartKey[i];
            for (int k : rt[i]) { t += C.L(0, a, k).t; a = k; }
            return t;
        };
        // start from current day-0 part of cur
        for (int i = 0; i < nP; ++i) {
            for (auto& w : cur.pr[i]) { if (w.key < 0) break; if (w.ref < 0 && w.key < C.nS) rt[i].push_back(w.key); }
            tm[i] = routeTime(i);
        }
        auto bestIns = [&](int i, int k, int& pos) {
            int bd = INT_MAX; pos = 0;
            int a = C.pStartKey[i];
            for (int p = 0; p <= (int)rt[i].size(); ++p) {
                int d = C.L(0, a, k).t + (p < (int)rt[i].size() ? C.L(0, k, rt[i][p]).t - C.L(0, a, rt[i][p]).t : 0);
                if (d < bd) { bd = d; pos = p; }
                if (p < (int)rt[i].size()) a = rt[i][p];
            }
            return bd;
        };
        vector<char> brandCov(std::max(1, C.B->nBrands), 0);
        for (int i = 0; i < nP; ++i) {
            int sp = C.B->spotAt[C.keyCell[C.pStartKey[i]]];
            if (sp >= 0) brandCov[C.B->spots[sp].brand] = 1;
            for (int k : rt[i]) brandCov[C.B->spots[k].brand] = 1;
        }
        // phase A: cover brands (new-to-match brands first)
        for (int pass = 0; pass < 2; ++pass) {
            while (nowSec() < deadline) {
                int bd = INT_MAX, bi = -1, bk = -1, bp = 0;
                for (int k = 0; k < C.nS; ++k) {
                    int br = C.B->spots[k].brand;
                    if (brandCov[br]) continue;
                    if (pass == 0 && C.matchBrands[br]) continue;
                    for (int i = 0; i < nP; ++i) {
                        int p, d = bestIns(i, k, p);
                        if (tm[i] + d > S) continue;
                        int de = fgNoise > 0 ? (int)(d * (1.0 + fgNoise * rng.nextD())) : d;
                        if (de < bd) { bd = de; bi = i; bk = k; bp = p; }
                    }
                }
                if (bi < 0) break;
                rt[bi].insert(rt[bi].begin() + bp, bk);
                tm[bi] = routeTime(bi);
                brandCov[C.B->spots[bk].brand] = 1;
            }
        }
        // phase B: fill
        for (int i = 0; i < nP; ++i) {
            vector<char> in(C.nS, 0);
            for (int k : rt[i]) in[k] = 1;
            while (nowSec() < deadline) {
                int bd = INT_MAX, bk = -1, bp = 0;
                for (int k = 0; k < C.nS; ++k) {
                    if (in[k]) continue;
                    int p, d = bestIns(i, k, p);
                    if (tm[i] + d <= S && d < bd) { bd = d; bk = k; bp = p; }
                }
                if (bk < 0) break;
                rt[i].insert(rt[i].begin() + bp, bk);
                tm[i] += bd; in[bk] = 1;
            }
        }
        Sol s = emptySol();
        for (int i = 0; i < nP; ++i) {
            vector<WP> v;
            for (int k : rt[i]) v.push_back(WP{k, -1, 0});
            s.pr[i].insert(s.pr[i].begin(), v.begin(), v.end());
        }
        // keep the refuelers' and tomorrow parts of cur when they exist
        for (int r = 0; r < C.nR; ++r) {
            vector<RW> keep;
            for (auto& w : cur.rr[r]) if (w.pat < 0 && w.key >= 0) keep.push_back(w);
            s.rr[r].insert(s.rr[r].begin(), keep.begin(), keep.end());
        }
        EvalRes r = E.eval(s);
        if (r.ok && (force || !curR.ok || r.score > curR.score)) { cur = s; curR = r; covDirty = true; }
        if (canBest(r) && (!bestR.ok || r.score > bestR.score)) { best = s; bestR = r; }
    }

    // P29 partInit: forget today's patrol plan (keep tomorrow) and the refuelers' day-0 meetings
    void clearDay0() {
        for (int i = 0; i < C.nP; ++i) { int b = breakIdx(cur, i); cur.pr[i].erase(cur.pr[i].begin(), cur.pr[i].begin() + b); }
        for (int r = 0; r < C.nR; ++r) {
            int rb = 0; while (rb < (int)cur.rr[r].size() && cur.rr[r][rb].key >= 0) ++rb;
            cur.rr[r].erase(cur.rr[r].begin(), cur.rr[r].begin() + rb);
        }
        curR = E.eval(cur);
    }

    void greedyInit() {
        curR = E.eval(cur);
        for (int guard = 0; guard < 400; ++guard) {
            if (nowSec() > deadline) break;
            double bestGain = 0; int bi = -1, bp = -1, bs = -1;
            for (int sp = 0; sp < C.nS; ++sp) {
                if ((sp & 7) == 0 && nowSec() > deadline) break;
                for (int d = 0; d < C.H; ++d) {
                    for (int i = 0; i < C.nP; ++i) {
                        int lo, hi;
                        dayRange(cur, i, d, lo, hi);
                        bool dup = false;
                        for (int q = lo; q < hi; ++q) if (cur.pr[i][q].key == sp) dup = true;
                        if (dup) continue;
                        int p = bestInsPos(cur, i, sp, lo, hi);
                        cur.pr[i].insert(cur.pr[i].begin() + p, WP{sp, -1, 0});
                        EvalRes r = E.eval(cur);
                        cur.pr[i].erase(cur.pr[i].begin() + p);
                        double g = r.score - curR.score;
                        if (g > bestGain) { bestGain = g; bi = i; bp = p; bs = sp; }
                    }
                }
            }
            if (bi < 0) break;
            cur.pr[bi].insert(cur.pr[bi].begin() + bp, WP{bs, -1, 0});
            curR = E.eval(cur);
        }
        if (canBest(curR) && (curR.score > bestR.score || !bestR.ok)) { best = cur; bestR = curR; }
    }

    // P29 (coverRep 4): rebuild refueler r's day-0 meetings from scratch: drop them (patrol meeting-only waypoints are erased,
    // spot visits keep the visit), then greedily insert the meeting (any patrol, any day-0 position, at the waypoint or as a new
    // waypoint at the previous key) that raises the score most, while it does; returns the final evaluation of u
    EvalRes rebuildMeet(Sol& u, int r, double tEnd) {
        int rb = 0;
        while (rb < (int)u.rr[r].size() && u.rr[r][rb].key >= 0) ++rb;
        u.rr[r].erase(u.rr[r].begin(), u.rr[r].begin() + rb);
        for (int i = 0; i < C.nP; ++i) {
            int b = breakIdx(u, i);
            for (int w = b - 1; w >= 0; --w) {
                if (u.pr[i][w].ref != r) continue;
                if (u.pr[i][w].key >= C.nS) u.pr[i].erase(u.pr[i].begin() + w);
                else u.pr[i][w].ref = -1;
            }
        }
        EvalRes R = E.eval(u);
        for (int guard = 0; guard < 12 && R.ok && nowSec() < tEnd; ++guard) {
            double bsc = R.score; Sol bs; bool f = false;
            for (int i = 0; i < C.nP; ++i) {
                int b = breakIdx(u, i);
                for (int q = 0; q <= b; ++q)
                    for (int mode = 0; mode < 2; ++mode) {
                        Sol t = u;
                        bool ok;
                        if (mode == 0) {
                            if (q >= b || t.pr[i][q].ref >= 0) continue;
                            ok = insertMeeting(t, R, i, q, t.pr[i][q].key, r, false);
                        } else ok = insertMeeting(t, R, i, q, keyBefore(t, i, q), r, true);
                        if (!ok) continue;
                        EvalRes r2 = E.eval(t);
                        if (r2.ok && r2.score > bsc + 1e-9) { bsc = r2.score; bs = t; f = true; }
                    }
            }
            if (!f) break;
            u = bs; R = E.eval(u);
        }
        return R;
    }

    // P29: remove plain day-0 visits of spots whose brand is visited at least twice today, best improvement first, while the
    // score improves (turns servings into slack for a newly inserted brand); returns the final evaluation of u
    EvalRes dropDup(Sol& u, double tEnd) {
        EvalRes r = E.eval(u);
        const Board& b = *C.B;
        for (int guard = 0; guard < 12 && r.ok && nowSec() < tEnd; ++guard) {
            vector<int> brCnt(std::max(1, b.nBrands), 0);
            for (int q = 0; q < C.nS; ++q) if (E.cnt[q] > 0) brCnt[b.spots[q].brand] += 1;
            double bsc = r.score; int bi = -1, bw = -1;
            for (int i = 0; i < C.nP; ++i) {
                int lo, hi;
                dayRange(u, i, 0, lo, hi);
                for (int w = lo; w < hi; ++w) {
                    const WP& x = u.pr[i][w];
                    if (x.ref >= 0 || x.key < 0 || x.key >= C.nS || brCnt[b.spots[x.key].brand] < 2) continue;
                    WP keep = x;
                    u.pr[i].erase(u.pr[i].begin() + w);
                    EvalRes r2 = E.eval(u);
                    u.pr[i].insert(u.pr[i].begin() + w, keep);
                    if (r2.ok && r2.score > bsc + 1e-9) { bsc = r2.score; bi = i; bw = w; }
                }
            }
            E.eval(u);  // restore cnt of u for the next round
            if (bi < 0) break;
            u.pr[bi].erase(u.pr[bi].begin() + bw);
            r = E.eval(u);
        }
        return r;
    }

    // P29: TC2-first repair of cur: repeatedly insert the spot of a brand not covered today that gains most, trying the plain
    // cheapest insertion and the same plus a refuel meeting at every earlier waypoint position (each refueler); keeps best
    void coverRepair(double tEnd) {
        curR = E.eval(cur);
        if (!curR.ok) return;
        const Board& b = *C.B;
        for (int guard = 0; guard < 16 && nowSec() < tEnd; ++guard) {
            E.eval(cur);
            vector<char> brCov(std::max(1, b.nBrands), 0);
            for (int q = 0; q < C.nS; ++q) if (E.cnt[q] > 0) brCov[b.spots[q].brand] = 1;
            double bestGain = 1e-9; Sol bestS; bool found = false;
            for (int sp = 0; sp < C.nS && nowSec() < tEnd; ++sp) {
                if (brCov[b.spots[sp].brand]) continue;
                for (int i = 0; i < C.nP; ++i) {
                    int lo, hi;
                    dayRange(cur, i, 0, lo, hi);
                    int p = bestInsPos(cur, i, sp, lo, hi);
                    Sol t = cur;
                    t.pr[i].insert(t.pr[i].begin() + p, WP{sp, -1, 0});
                    auto tryOne = [&](Sol& u) {
                        EvalRes r = E.eval(u);
                        if (!r.ok) return;
                        if (C.P.coverRep >= 4) for (int rf = 0; rf < C.nR; ++rf) r = rebuildMeet(u, rf, tEnd);
                        if (C.P.coverRep >= 3) r = dropDup(u, tEnd);  // free steps: drop visits of brands covered twice
                        if (r.ok && r.score - curR.score > bestGain) { bestGain = r.score - curR.score; bestS = u; found = true; }
                    };
                    { Sol u = t; tryOne(u); }
                    if (C.P.coverRep < 4)
                        for (int rf = 0; rf < C.nR; ++rf)
                            for (int q = lo; q <= p; ++q) {
                                Sol u = t;
                                if (!insertMeeting(u, curR, i, q, keyBefore(u, i, q), rf, true)) continue;
                                tryOne(u);
                            }
                }
            }
            if (!found) break;
            cur = bestS; curR = E.eval(cur); covDirty = true;
            if (!bestR.ok || curR.score > bestR.score) { best = cur; bestR = curR; }
        }
    }

    // ---------- M1 (planner v2, 27/11): soft constraints, feasible-only best, repair ----------
    bool canBest(const EvalRes& r) const { return r.ok && (!C.P.soft || r.feas); }
    static double viol(const EvalRes& r) { return r.fuelDef * 1000.0 + r.stepOver; }  // fuel first, then steps

    // Held-Karp on each run of 3..12 plain visits between refuel meetings of patrol i: order with the fewest fastest-path
    // steps from the key before the run to the meeting after it (open end if none)
    void hkReorder(Sol& u, int i) {
        auto& r = u.pr[i];
        const int b = breakIdx(u, i);
        thread_local vector<int> dp, par;
        int s = 0;
        while (s < b) {
            if (r[s].ref >= 0 || r[s].key < 0) { ++s; continue; }
            int e = s;
            while (e < b && r[e].ref < 0 && r[e].key >= 0) ++e;
            const int n = e - s;
            if (n >= 3 && n <= 12) {
                const int a = keyBefore(u, i, s), z = (e < b) ? r[e].key : -1;
                const int full = 1 << n;
                dp.assign((size_t)full * n, INT_MAX / 2);
                par.assign((size_t)full * n, -1);
                for (int j = 0; j < n; ++j) dp[(size_t)(1 << j) * n + j] = C.L(0, a, r[s + j].key).t;
                for (int m = 1; m < full; ++m)
                    for (int j = 0; j < n; ++j) {
                        int v = dp[(size_t)m * n + j];
                        if (!(m >> j & 1) || v >= INT_MAX / 2) continue;
                        for (int k = 0; k < n; ++k) {
                            if (m >> k & 1) continue;
                            int nm = m | (1 << k), nv = v + C.L(0, r[s + j].key, r[s + k].key).t;
                            if (nv < dp[(size_t)nm * n + k]) { dp[(size_t)nm * n + k] = nv; par[(size_t)nm * n + k] = j; }
                        }
                    }
                int bj = 0, bv = INT_MAX;
                for (int j = 0; j < n; ++j) {
                    int v = dp[(size_t)(full - 1) * n + j] + (z >= 0 ? C.L(0, r[s + j].key, z).t : 0);
                    if (v < bv) { bv = v; bj = j; }
                }
                vector<WP> seg;
                for (int m = full - 1, j = bj; j >= 0;) { seg.push_back(r[s + j]); int pj = par[(size_t)m * n + j]; m ^= 1 << j; j = pj; }
                std::reverse(seg.begin(), seg.end());
                for (int q = 0; q < n; ++q) r[s + q] = seg[q];
            }
            s = e;
        }
    }
    // remove refueler r's waypoint j (a meeting also loses its patrol side: meeting-only waypoints go, visits stay)
    void eraseRefWP(Sol& u, int r, int j) {
        int pat = u.rr[r][j].pat;
        if (pat >= 0)
            for (int w = 0; w < (int)u.pr[pat].size(); ++w)
                if (u.pr[pat][w].ref == r && matchedRef(u, pat, w) == j) {
                    if (u.pr[pat][w].key >= C.nS) u.pr[pat].erase(u.pr[pat].begin() + w); else u.pr[pat][w].ref = -1;
                    break;
                }
        u.rr[r].erase(u.rr[r].begin() + j);
    }
    // make u feasible: Held-Karp on violating patrols, then repeatedly the change that lowers the violation most (a refuel
    // meeting before the first fuel deficit, dropping a visit of the violating patrol, dropping a refueler's last waypoint)
    EvalRes repair(Sol& u, double tEnd) {
        EvalRes r = E.eval(u);
        if (!r.ok || r.feas) return r;
        {
            Sol t = u;
            for (int i = 0; i < C.nP; ++i) if (r.negAt[i] >= 0 || r.overAt[i] >= 0) hkReorder(t, i);
            EvalRes q = E.eval(t);
            if (q.ok && (viol(q) < viol(r) || (viol(q) == viol(r) && q.score > r.score))) { u = t; r = q; }
        }
        for (int guard = 0; guard < 60 && r.ok && !r.feas && nowSec() < tEnd; ++guard) {
            int pi = -1;
            bool fuel = false;
            for (int i = 0; i < C.nP && pi < 0; ++i) if (r.negAt[i] >= 0) { pi = i; fuel = true; }
            for (int i = 0; i < C.nP && pi < 0; ++i) if (r.overAt[i] >= 0) pi = i;
            Sol bs; EvalRes br; bool found = false;
            double bv = viol(r) - 1e-9, bsc = -1e300;
            auto consider = [&](Sol& t) {
                EvalRes q = E.eval(t);
                if (!q.ok) return;
                double v = viol(q);
                if (v < bv - 1e-9 || (std::fabs(v - bv) <= 1e-9 && found && q.score > bsc)) { bv = v; bsc = q.score; bs = t; br = q; found = true; }
            };
            if (pi >= 0 && fuel && C.nR > 0) {
                int w = r.negAt[pi], lo = 0;
                for (int q = w - 1; q >= 0; --q) if (u.pr[pi][q].ref >= 0) { lo = q + 1; break; }
                for (int rf = 0; rf < C.nR; ++rf)
                    for (int q = lo; q <= w && q < (int)u.pr[pi].size(); ++q) {
                        Sol t = u;
                        if (insertMeeting(t, r, pi, q, keyBefore(t, pi, q), rf, true)) consider(t);
                        if (u.pr[pi][q].ref < 0 && u.pr[pi][q].key >= 0) { Sol t2 = u; if (insertMeeting(t2, r, pi, q, t2.pr[pi][q].key, rf, false)) consider(t2); }
                    }
            }
            if (pi >= 0)
                for (int q = 0; q < (int)u.pr[pi].size(); ++q) {
                    if (u.pr[pi][q].key < 0 || u.pr[pi][q].ref >= 0) continue;
                    Sol t = u; erasePatrolWP(t, pi, q); consider(t);
                }
            for (int rf = 0; rf < C.nR; ++rf) {  // refueler overruns (or no patrol choice helped)
                int j = -1;
                for (int q = 0; q < (int)u.rr[rf].size(); ++q) if (u.rr[rf][q].key >= 0) j = q; else break;
                if (j >= 0) { Sol t = u; eraseRefWP(t, rf, j); consider(t); }
            }
            if (!found) break;
            u = bs; r = br;
        }
        return r;
    }
    // soft mode: the thread must hold a feasible best before it publishes anything
    void ensureFeasibleBest(double tEnd) {
        if (!C.P.soft || bestR.ok) return;
        Sol t = cur;
        EvalRes r = repair(t, tEnd);
        if (r.ok && r.feas) { best = t; bestR = r; return; }
        Sol e = emptySol();
        EvalRes re = E.eval(e);
        if (re.ok && re.feas) { best = e; bestR = re; }
    }

    // ---------- M0 (planner v2, 27/11): structurally different start plans ----------
    // one representative spot per brand: the spot nearest (metric v: 0 = fastest steps, 2 = cheapest fuel) to any patrol's dawn
    vector<int> brandReps(int v, double noise) {
        const Board& b = *C.B;
        vector<int> rep(std::max(1, b.nBrands), -1);
        vector<double> rc(std::max(1, b.nBrands), 1e18);
        for (int sp = 0; sp < C.nS; ++sp) {
            int br = b.spots[sp].brand;
            if (b.spots[sp].stock <= 0) continue;
            for (int i = 0; i < C.nP; ++i) {
                const Leg& l = C.L(v, C.pStartKey[i], sp);
                double c = (v == 2 ? l.f : l.t) * (1.0 + noise * rng.nextD());
                if (l.t < (1 << 20) && c < rc[br]) { rc[br] = c; rep[br] = sp; }
            }
        }
        vector<int> out;
        for (int br : b.brandIds) if (rep[br] >= 0) out.push_back(rep[br]);
        return out;
    }
    // fastest-path time of a tour from patrol i's dawn through `set` built by nearest-first cheapest insertion
    int tourTime(int i, const vector<int>& set) const {
        vector<int> o(set);
        std::sort(o.begin(), o.end(), [&](int x, int y) { return C.L(0, C.pStartKey[i], x).t < C.L(0, C.pStartKey[i], y).t; });
        vector<int> rt;
        int t = 0;
        for (int k : o) {
            int bd = INT_MAX, bp = 0, a = C.pStartKey[i];
            for (int p = 0; p <= (int)rt.size(); ++p) {
                int d = C.L(0, a, k).t + (p < (int)rt.size() ? C.L(0, k, rt[p]).t - C.L(0, a, rt[p]).t : 0);
                if (d < bd) { bd = d; bp = p; }
                if (p < (int)rt.size()) a = rt[p];
            }
            rt.insert(rt.begin() + bp, k);
            t += bd;
        }
        return t;
    }
    // day-0 patrol routes: owned spots (nearest first) by cheapest insertion within today's steps, then any spot (fill);
    // refuelers start without meetings
    Sol routesFromOwner(const vector<vector<int>>& own, double noise) {
        const int nP = C.nP, S = C.S;
        vector<vector<int>> rt(nP);
        vector<int> tm(nP, 0);
        auto bestIns = [&](int i, int k, int& pos) {
            int bd = INT_MAX, a = C.pStartKey[i];
            pos = 0;
            for (int p = 0; p <= (int)rt[i].size(); ++p) {
                int d = C.L(0, a, k).t + (p < (int)rt[i].size() ? C.L(0, k, rt[i][p]).t - C.L(0, a, rt[i][p]).t : 0);
                if (d < bd) { bd = d; pos = p; }
                if (p < (int)rt[i].size()) a = rt[i][p];
            }
            return bd;
        };
        for (int i = 0; i < nP; ++i) {
            vector<int> o = own[i];
            std::sort(o.begin(), o.end(), [&](int x, int y) { return C.L(0, C.pStartKey[i], x).t < C.L(0, C.pStartKey[i], y).t; });
            for (int k : o) {
                int p, d = bestIns(i, k, p);
                if (tm[i] + d <= S) { rt[i].insert(rt[i].begin() + p, k); tm[i] += d; }
            }
        }
        for (int i = 0; i < nP; ++i) {  // fill
            vector<char> in(C.nS, 0);
            for (int k : rt[i]) in[k] = 1;
            while (nowSec() < deadline) {
                int bd = INT_MAX, bk = -1, bp = 0;
                for (int k = 0; k < C.nS; ++k) {
                    if (in[k]) continue;
                    int p, d = bestIns(i, k, p);
                    int de = noise > 0 ? (int)(d * (1.0 + noise * rng.nextD())) : d;
                    if (tm[i] + d <= S && de < bd) { bd = de; bk = k; bp = p; }
                }
                if (bk < 0) break;
                int p2, d2 = bestIns(i, bk, p2);
                rt[i].insert(rt[i].begin() + p2, bk);
                tm[i] += d2; in[bk] = 1;
                (void)bp;
            }
        }
        Sol s = emptySol();
        for (int i = 0; i < nP; ++i) {
            vector<WP> v;
            for (int k : rt[i]) v.push_back(WP{k, -1, 0});
            s.pr[i].insert(s.pr[i].begin(), v.begin(), v.end());
        }
        return s;
    }
    // greedy refuel meetings at one fixed key (station): insert WP{hub, r} as a new waypoint at the position that raises the
    // score most, while it does
    EvalRes stationMeet(Sol& u, int r, int hub, double tEnd) {
        EvalRes R = E.eval(u);
        for (int guard = 0; guard < 16 && R.ok && nowSec() < tEnd; ++guard) {
            double bsc = R.score; Sol bs; bool f = false;
            for (int i = 0; i < C.nP; ++i) {
                int b = breakIdx(u, i);
                for (int q = 0; q <= b; ++q) {
                    Sol t = u;
                    if (!insertMeeting(t, R, i, q, hub, r, true)) continue;
                    EvalRes r2 = E.eval(t);
                    if (r2.ok && r2.score > bsc + 1e-9) { bsc = r2.score; bs = t; f = true; }
                }
            }
            if (!f) break;
            u = bs; R = E.eval(u);
        }
        return R;
    }
    // kind 1 cluster, 2 fuel k-median (regret order, step capacity), 3 brand-first greedy + meetings, 4 station
    void initKind(int kind, double noise, double tEnd) {
        const int nP = C.nP;
        Sol s;
        if (kind == 1 || kind == 2) {
            vector<int> reps = brandReps(kind == 1 ? 0 : 2, noise);
            vector<vector<int>> own(nP);
            if (kind == 1) {  // nearest patrol, then min-max balancing of tour times
                for (int k : reps) {
                    int bi = 0; double bc = 1e18;
                    for (int i = 0; i < nP; ++i) {
                        double c = C.L(0, C.pStartKey[i], k).t * (1.0 + noise * rng.nextD());
                        if (c < bc) { bc = c; bi = i; }
                    }
                    own[bi].push_back(k);
                }
                vector<int> len(nP);
                for (int i = 0; i < nP; ++i) len[i] = tourTime(i, own[i]);
                for (int round = 0; round < 60 && nowSec() < tEnd; ++round) {
                    int w = 0;
                    for (int i = 1; i < nP; ++i) if (len[i] > len[w]) w = i;
                    int bestMax = len[w], mq = -1, mto = -1, lf = 0, lt = 0;
                    for (int qi = 0; qi < (int)own[w].size(); ++qi)
                        for (int b = 0; b < nP; ++b) {
                            if (b == w) continue;
                            vector<int> from = own[w], to = own[b];
                            from.erase(from.begin() + qi); to.push_back(own[w][qi]);
                            int a1 = tourTime(w, from), a2 = tourTime(b, to), m = std::max(a1, a2);
                            for (int c = 0; c < nP; ++c) if (c != w && c != b) m = std::max(m, len[c]);
                            if (m < bestMax) { bestMax = m; mq = qi; mto = b; lf = a1; lt = a2; }
                        }
                    if (mq < 0) break;
                    own[mto].push_back(own[w][mq]); own[w].erase(own[w].begin() + mq);
                    len[w] = lf; len[mto] = lt;
                }
            } else {  // regret order on fuel distance, assign to the cheapest patrol whose tour still fits today
                vector<std::pair<double, int>> ord;
                for (int k : reps) {
                    double f1 = 1e18, f2 = 1e18;
                    for (int i = 0; i < nP; ++i) {
                        double f = C.L(C.nv - 1, C.pStartKey[i], k).f;
                        if (f < f1) { f2 = f1; f1 = f; } else if (f < f2) f2 = f;
                    }
                    ord.push_back({-((f2 >= 1e17 ? f1 : f2) - f1) * (1.0 + noise * rng.nextD()), k});
                }
                std::sort(ord.begin(), ord.end());
                for (auto& [rg, k] : ord) {
                    (void)rg;
                    vector<std::pair<double, int>> pc;
                    for (int i = 0; i < nP; ++i) pc.push_back({C.L(C.nv - 1, C.pStartKey[i], k).f * (1.0 + noise * rng.nextD()), i});
                    std::sort(pc.begin(), pc.end());
                    bool put = false;
                    for (auto& [c, i] : pc) {
                        (void)c;
                        vector<int> t = own[i]; t.push_back(k);
                        if (tourTime(i, t) <= C.S) { own[i].push_back(k); put = true; break; }
                    }
                    if (!put) own[pc[0].second].push_back(k);
                }
            }
            s = routesFromOwner(own, noise);
            for (int r = 0; r < C.nR; ++r) rebuildMeet(s, r, tEnd);
        } else if (kind == 3) {
            clearDay0();
            fgNoise = noise; fastGreedy(true); fgNoise = 0;
            s = cur;
            for (int r = 0; r < C.nR; ++r) rebuildMeet(s, r, tEnd);
        } else {  // 4 station
            clearDay0();
            fgNoise = noise; fastGreedy(true); fgNoise = 0;
            s = cur;
            vector<std::pair<double, int>> hk;
            for (int k = 0; k < C.K; ++k) {
                double sum = 0;
                for (int sp = 0; sp < C.nS; ++sp) sum += std::min(C.L(0, k, sp).t, 1 << 16);
                hk.push_back({sum * (1.0 + noise * rng.nextD()), k});
            }
            std::sort(hk.begin(), hk.end());
            for (int r = 0; r < C.nR; ++r) {
                int hub = hk[std::min<int>(r, (int)hk.size() - 1)].second;
                int rb = 0;
                while (rb < (int)s.rr[r].size() && s.rr[r][rb].key >= 0) ++rb;
                s.rr[r].erase(s.rr[r].begin(), s.rr[r].begin() + rb);
                s.rr[r].insert(s.rr[r].begin(), RW{hub, -1, 0});
                stationMeet(s, r, hub, tEnd);
            }
        }
        EvalRes r = E.eval(s);
        if (!r.ok) { fastGreedy(true); return; }
        cur = s; curR = r; covDirty = true;
        if (canBest(r) && (!bestR.ok || r.score > bestR.score)) { best = s; bestR = r; }
    }

    void setStart(const Sol& s) {
        EvalRes r = E.eval(s);
        if (!r.ok) return;
        if (canBest(r) && (!bestR.ok || r.score > bestR.score)) { best = s; bestR = r; }
        if (!curR.ok || r.score > curR.score) { cur = s; curR = r; covDirty = true; }
    }

    // remove waypoints that were never executed (keeps breaks)
    void prune(Sol& s) {
        EvalRes r = E.eval(s);
        if (!r.ok) return;
        for (int i = C.nP - 1; i >= 0; --i)
            for (int w = (int)s.pr[i].size() - 1; w >= 0; --w)
                if (s.pr[i][w].key >= 0 && r.pArr[r.pOff[i] + w] < 0) {
                    Sol t = s;
                    erasePatrolWP(t, i, w);
                    EvalRes r2 = E.eval(t);
                    if (r2.ok && r2.score >= r.score - 1e-9) { s = t; r = r2; }
                }
    }

    // deterministic local search on best: or-opt (segments of 1-3 plain visits to any position of any patrol,
    // both orientations) and 2-opt within a route, first improvement, until no move improves or time is up
    long polishImp = 0;
    void polish(double tEnd) {
        Sol s = best;
        EvalRes r0 = E.eval(s);
        if (!r0.ok) return;
        double sc = r0.score;
        EvalRes r;
        bool improved = true;
        while (improved && nowSec() < tEnd) {
            improved = false;
            for (int i = 0; i < C.nP && !improved; ++i) {
                int bi = breakIdx(s, i);
                for (int len = 1; len <= 3 && !improved; ++len)
                    for (int a = 0; a + len <= bi && !improved; ++a) {
                        bool okSeg = true;
                        for (int q = a; q < a + len; ++q) if (s.pr[i][q].ref >= 0 || s.pr[i][q].key < 0) okSeg = false;
                        if (!okSeg) continue;
                        if ((a & 3) == 0 && nowSec() > tEnd) return;
                        vector<WP> seg(s.pr[i].begin() + a, s.pr[i].begin() + a + len);
                        Sol t = s;
                        t.pr[i].erase(t.pr[i].begin() + a, t.pr[i].begin() + a + len);
                        for (int j = 0; j < C.nP && !improved; ++j) {
                            int bj = breakIdx(t, j);
                            for (int p = 0; p <= bj && !improved; ++p) {
                                if (j == i && p == a) continue;
                                for (int rev = 0; rev < (len > 1 ? 2 : 1) && !improved; ++rev) {
                                    Sol u = t;
                                    if (rev) u.pr[j].insert(u.pr[j].begin() + p, seg.rbegin(), seg.rend());
                                    else u.pr[j].insert(u.pr[j].begin() + p, seg.begin(), seg.end());
                                    E.evalInto(u, r);
                                    if (r.ok && r.score > sc + 1e-9) { s = u; sc = r.score; improved = true; ++polishImp; }
                                }
                            }
                        }
                    }
                // 2-opt
                for (int a = 0; a < bi && !improved; ++a)
                    for (int b2 = a + 1; b2 < bi && !improved; ++b2) {
                        bool okSeg = true;
                        for (int q = a; q <= b2; ++q) if (s.pr[i][q].ref >= 0) okSeg = false;
                        if (!okSeg) break;
                        Sol u = s;
                        std::reverse(u.pr[i].begin() + a, u.pr[i].begin() + b2 + 1);
                        E.evalInto(u, r);
                        if (r.ok && r.score > sc + 1e-9) { s = u; sc = r.score; improved = true; ++polishImp; }
                    }
            }
        }
        EvalRes rb = E.eval(s);
        if (rb.ok && rb.score > bestR.score) { best = s; bestR = rb; }
    }

    void anneal(double tEnd, double T0o = -1) {
        double T0 = T0o > 0 ? T0o : C.P.T0, T1 = C.P.T1;
        double tStart = nowSec();
        double span = std::max(1e-3, tEnd - tStart);
        double T = T0;
        long lastImp = 0;
        double cs = 0, cl = cycFrac > 0 ? cycFrac * span : span;
        const bool soft = C.P.soft && C.H == 1;
        long winAcc = 0, winInf = 0;
        Sol nxt;
        EvalRes r;
        while (true) {
            if ((iters & 63) == 0) {
                double t = nowSec();
                if (t >= tEnd) break;
                if (pub && pubDirty && t - lastPub >= pubGap) { pub(best); lastPub = t; pubDirty = false; }
                if (pubNow && nowDirty) { pubNow(best); nowDirty = false; }
                double fr = (t - tStart) / span;
                if (cycFrac > 0 && cycFrac < 1) {
                    double pos = t - tStart;
                    if (pos - cs >= cl && span - pos > 1e-9) {  // next cycle: from the best, twice as long (the last one takes the rest)
                        cs = pos; cl *= 2;
                        if (span - cs < 2 * cl) cl = span - cs;
                        if (bestR.ok) { cur = best; curR = E.eval(cur); covDirty = true; lastImp = iters; }
                    }
                    fr = std::min(1.0, (pos - cs) / std::max(1e-9, cl));
                }
                T = T0 * std::pow(T1 / T0, fr);
            }
            ++iters;
            nxt = cur;
            bool okm = mutate(nxt);
            ++mvTry[lastMv];
            if (!okm) continue;
            E.evalInto(nxt, r);
            if (!r.ok) continue;
            double d = r.score - curR.score;
            if (d >= 0 || rng.nextD() < std::exp(d / T)) {
                std::swap(cur, nxt); std::swap(curR, r); ++accepted;
                if (rrPend) rrOut = std::max(rrOut, d > 1e-9 ? 2 : 1);
                ++mvAcc[lastMv];
                if (C.P.coverMove > 0) { covCnt.assign(E.cnt.begin(), E.cnt.begin() + C.nS); covDirty = false; }
                if (soft) { ++winAcc; if (!curR.feas) ++winInf; }
                if (curR.score > bestR.score + 1e-9) {
                    if (canBest(curR)) { best = cur; bestR = curR; lastImp = iters; ++mvBest[lastMv]; tBest = nowSec(); curvePoint(false); pubDirty = true; nowDirty = true; if (rrPend) rrOut = 3; }
                    else if (nowSec() - lastRepair >= C.P.softRepairGap) {  // M1: an infeasible state above the best: repair a copy
                        lastRepair = nowSec(); ++nRepair;
                        Sol t = cur;
                        EvalRes tr = repair(t, std::min(tEnd, lastRepair + 0.05));
                        if (tr.ok && tr.feas && tr.score > bestR.score + 1e-9) {
                            best = t; bestR = tr; lastImp = iters; ++mvBest[lastMv]; ++nRepairWin; tBest = nowSec(); curvePoint(false);
                            pubDirty = true; nowDirty = true;
                        }
                    }
                }
            }
            if (soft && (iters & 4095) == 0 && winAcc >= 64) {  // M1: steer the share of infeasible accepted states
                double fr = (double)winInf / winAcc;
                if (fr > 0.9 && !curR.feas) {  // stuck behind the wall from the infeasible side: pull the state back
                    Sol t = cur;
                    EvalRes tr = repair(t, std::min(tEnd, nowSec() + 0.05));
                    if (tr.ok && tr.feas) { cur = t; curR = tr; }
                    else if (bestR.ok) { cur = best; curR = E.eval(cur); }
                    if (curR.ok && curR.feas && curR.score > bestR.score + 1e-9) { best = cur; bestR = curR; pubDirty = nowDirty = true; }
                    winAcc = winInf = 0;
                    ++nPull;
                    // M1b: the wall is too cheap to keep the search on the feasible side; raise the penalties (before M1b
                    // this branch skipped the update, so lambda stayed at lamF0 while a new brand is worth 1e6)
                    E.lamF = std::min(1e8, E.lamF * 1.5);
                    E.lamS = std::min(1e8, E.lamS * 1.5);
                    curR = E.eval(cur);
                    continue;
                }
                double f = fr > C.P.softTarget + 0.05 ? 1.25 : (fr < C.P.softTarget - 0.05 ? 0.8 : 1.0);
                if (f != 1.0) {
                    E.lamF = std::min(1e8, std::max(5.0, E.lamF * f));
                    E.lamS = std::min(1e8, std::max(2.0, E.lamS * f));
                    curR = E.eval(cur);
                }
                winAcc = winInf = 0;
            }
            if (iters - lastImp > 20000 && rng.nextInt(1000) == 0) { cur = best; curR = bestR; lastImp = iters; covDirty = true; }
        }
    }
};

}  // namespace alpha
