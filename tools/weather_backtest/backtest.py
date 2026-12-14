"""Faster second pass: 8 distinct models (HRRR = GFS seamless = Open-Meteo default here),
more recipes, and the hours that matter (wet, near freezing)."""
import csv, json, statistics as st, sys, datetime as dt
from collections import defaultdict, deque
D = sys.argv[1] if len(sys.argv) > 1 else 'data'
ST = ['TBN', 'UNO', 'JEF', 'VIH', 'FAM']
M8 = ['ncep_hrrr_conus', 'ncep_nbm_conus', 'ecmwf_ifs025', 'icon_seamless', 'gem_seamless',
      'ukmo_seamless', 'meteofrance_seamless', 'jma_seamless']
hf = json.load(open(f'{D}/hf.json'))
obs = {}
for r in csv.DictReader(open(f'{D}/asos.csv')):
    if r['tmpf'] in ('M', ''): continue
    t = dt.datetime.fromisoformat(r['valid']); t = (t + dt.timedelta(minutes=30)).replace(minute=0)
    wx = r['wxcodes'] or ''
    wet = (r['p01i'] not in ('M', '', '0.00')) or any(c in wx for c in ('RA', 'SN', 'DZ', 'UP', 'PL', 'GS'))
    obs[(r['station'], t)] = (float(r['tmpf']), wet)
rows = []
for s, loc in zip(ST, hf):
    h = loc['hourly']
    for i, ts in enumerate(h['time']):
        t = dt.datetime.fromisoformat(ts)
        if (s, t) not in obs: continue
        o, wet = obs[(s, t)]
        rows.append((t, s, o, wet, {m: h['temperature_2m_' + m][i] for m in M8}, {m: h['precipitation_' + m][i] for m in M8}))
rows.sort(key=lambda r: r[0])
START = dt.datetime(2026, 11, 20)
def run(fn, models=M8, power=2, scope='all'):
    hist = defaultdict(deque); sums = defaultdict(lambda: [0.0, 0.0, 0])
    res = []
    for t, s, o, wet, T, P in rows:
        key = s if scope == 'station' else 'all'
        q = hist[key]
        while q and q[0][0] < t - dt.timedelta(days=7):
            _, m, e = q.popleft(); a = sums[(key, m)]; a[0] -= e; a[1] -= abs(e); a[2] -= 1
        stats = {m: ((sums[(key, m)][0] / sums[(key, m)][2], sums[(key, m)][1] / sums[(key, m)][2]) if sums[(key, m)][2] else (0.0, 1.0)) for m in models}
        est, rain = fn(T, P, models, stats, power)
        if t >= START: res.append((est - o, rain, wet, o))
        for m in models:
            e = T[m] - o; q.append((t, m, e)); a = sums[(key, m)]; a[0] += e; a[1] += abs(e); a[2] += 1
    return res
def show(name, res):
    def mae(rs): return st.mean(abs(r[0]) for r in rs) if rs else float('nan')
    wet = [r for r in res if r[2]]; cold = [r for r in res if 28 <= r[3] <= 40]
    tp = sum(r[1] and r[2] for r in res); fp = sum(r[1] and not r[2] for r in res); fn = sum((not r[1]) and r[2] for r in res)
    print(f'{name:40s} all {mae(res):4.2f}  wet hrs {mae(wet):4.2f}  28-40F {mae(cold):4.2f}  within2F {100*sum(abs(r[0])<=2 for r in res)/len(res):4.1f}%  rainCSI {tp/(tp+fp+fn):.2f}')
def vote(P, ms, w, thr=0.1): return sum(w[m] for m in ms if P[m] >= thr) > 0.5 * sum(w[m] for m in ms)
def W(ms, s, p): return {m: 1 / (s[m][1] + 0.5) ** p for m in ms}
single = lambda m: (lambda T, P, ms, s, p: (T[m], P[m] >= 0.1))
def mean(T, P, ms, s, p): return st.mean(T[m] for m in ms), vote(P, ms, {m: 1 for m in ms})
def median(T, P, ms, s, p): return st.median(T[m] for m in ms), vote(P, ms, {m: 1 for m in ms})
def weighted(T, P, ms, s, p):
    w = W(ms, s, p); return sum(w[m] * T[m] for m in ms) / sum(w.values()), vote(P, ms, {m: 1 for m in ms})
def bestrecent(T, P, ms, s, p):
    m = min(ms, key=lambda m: s[m][1]); return T[m], vote(P, ms, {m: 1 for m in ms})
def hrrr_temp_vote_rain(T, P, ms, s, p): return T['ncep_hrrr_conus'], vote(P, ms, {m: 1 for m in ms})
def hrrr_bc(T, P, ms, s, p): return T['ncep_hrrr_conus'] - s['ncep_hrrr_conus'][0], vote(P, ms, {m: 1 for m in ms})
print(f'{len(rows)} station-hours; scored {sum(r[0]>=START for r in rows)}, wet {sum(r[0]>=START and r[3] for r in rows)}\n')
show('HRRR = GFS = Open-Meteo default', run(single('ncep_hrrr_conus')))
show('equal average of 8 distinct', run(mean)); show('median of 8', run(median))
for p in (2, 4, 8): show(f'weighted 1/err^{p} (regional)', run(weighted, power=p))
show('weighted 1/err^4 (per station)', run(weighted, power=4, scope='station'))
show('best model of past week', run(bestrecent))
show('HRRR temp, bias-corrected', run(hrrr_bc))
show('HRRR temp + 8-model rain vote', run(hrrr_temp_vote_rain))
for k in (2, 3, 4, 5):
    show(f'weighted^4, top {k}: {"+".join(m.split("_")[0] for m in M8[:k])}', run(weighted, M8[:k], 4))
print('\nper station, HRRR vs weighted 1/err^8:')
a = run(single('ncep_hrrr_conus')); b = run(weighted, power=4)
import random
c = run(weighted, power=8)
srows = [r for r in rows if r[0] >= START]
for s in ST:
    idx = [i for i, r in enumerate(srows) if r[1] == s]
    print(s, f'HRRR {st.mean(abs(a[i][0]) for i in idx):.2f}  w^8 {st.mean(abs(c[i][0]) for i in idx):.2f}')
# bootstrap by day: wet-hour MAE difference and rain CSI difference
days = defaultdict(list)
for i, r in enumerate(srows): days[r[0].date()].append(i)
dk = list(days); random.seed(1); dw = []; dc = []
def csi(res, ids):
    tp = sum(res[i][1] and res[i][2] for i in ids); fp = sum(res[i][1] and not res[i][2] for i in ids); fn = sum((not res[i][1]) and res[i][2] for i in ids)
    return tp / (tp + fp + fn) if tp + fp + fn else 0
for _ in range(1000):
    ids = [i for d in random.choices(dk, k=len(dk)) for i in days[d]]
    w = [i for i in ids if srows[i][3]]
    if w: dw.append(st.mean(abs(a[i][0]) for i in w) - st.mean(abs(c[i][0]) for i in w))
    dc.append(csi(c, ids) - csi(a, ids))
dw.sort(); dc.sort()
print(f'wet-hour temp gain (HRRR minus blend), 90% range {dw[50]:+.2f} to {dw[949]:+.2f}F')
print(f'rain CSI gain (vote minus HRRR), 90% range {dc[50]:+.2f} to {dc[949]:+.2f}')
print('wet days in month:', sum(any(srows[i][3] for i in days[d]) for d in dk), 'of', len(dk))
