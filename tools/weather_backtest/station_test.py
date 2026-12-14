"""Does a station 30-40 miles away improve the rain call for a spot without one?"""
import csv, json, math, datetime as dt
import sys
D = sys.argv[1] if len(sys.argv) > 1 else 'data'
ST = ['TBN', 'UNO', 'JEF', 'VIH', 'FAM']
LL = {'TBN': (37.7445, -92.1447), 'UNO': (36.8791, -91.9052), 'JEF': (38.5945, -92.1567), 'VIH': (38.1319, -91.7653), 'FAM': (37.7611, -90.4286)}
M8 = ['ncep_hrrr_conus', 'ncep_nbm_conus', 'ecmwf_ifs025', 'icon_seamless', 'gem_seamless', 'ukmo_seamless', 'meteofrance_seamless', 'jma_seamless']
def miles(a, b):
    p = math.pi / 180; (la1, lo1), (la2, lo2) = a, b
    x = math.sin((la2 - la1) * p / 2) ** 2 + math.cos(la1 * p) * math.cos(la2 * p) * math.sin((lo2 - lo1) * p / 2) ** 2
    return 3958.8 * 2 * math.asin(math.sqrt(x))
obs = {}
for r in csv.DictReader(open(f'{D}/asos.csv')):
    t = dt.datetime.fromisoformat(r['valid']); t = (t + dt.timedelta(minutes=30)).replace(minute=0)
    wx = r['wxcodes'] or ''
    if r['p01i'] == 'M' and not wx and r['tmpf'] == 'M': continue
    obs[(r['station'], t)] = (r['p01i'] not in ('M', '', '0.00')) or any(c in wx for c in ('RA', 'SN', 'DZ', 'UP', 'PL', 'GS'))
hf = json.load(open(f'{D}/hf.json'))
res = {k: [0, 0, 0] for k in ('vote only', 'station wins either way (today)', 'station only adds rain', 'station only removes rain')}
n = 0
for s, loc in zip(ST, hf):
    nb = [(miles(LL[s], LL[o]), o) for o in ST if o != s]
    nb = sorted(x for x in nb if x[0] <= 40)
    if not nb: continue
    h = loc['hourly']
    for i, ts in enumerate(h['time']):
        t = dt.datetime.fromisoformat(ts)
        if t < dt.datetime(2026, 11, 20) or (s, t) not in obs: continue
        near = next((obs[(o, t)] for _, o in nb if (o, t) in obs), None)
        if near is None: continue
        truth = obs[(s, t)]; n += 1
        vote = sum(h['precipitation_' + m][i] >= 0.1 for m in M8) > 4
        calls = {'vote only': vote, 'station wins either way (today)': near,
                 'station only adds rain': vote or near, 'station only removes rain': vote and near}
        for k, c in calls.items():
            a = res[k]; a[0] += c and truth; a[1] += c and not truth; a[2] += (not c) and truth
print(n, 'hours with a neighbour station within 40 mi')
for k, (tp, fp, fn) in res.items(): print(f'{k:34s} CSI {tp/(tp+fp+fn):.2f}  hits {tp} false {fp} missed {fn}')
