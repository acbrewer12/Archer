"""Which temperature source is right where the truck drives?

Reads Archer's weather_log.csv (and weather_log.csv.old if it is there) and compares
each source with the truck's own outside temperature sensor.

    python3 tools/weather_log_report.py /opt/archer/weather_log.csv

Only rows taken at 25 mph or faster count: a stopped or slow truck heats its own
outside sensor, so those readings run warm.
"""
import csv, os, statistics as st, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from weather_exact import VOTE_MODELS

MIN_MPH = 25
NAMES = {'default_f': 'Archer now (Open-Meteo default)', 'avg8': 'Average of 8 models',
         'ncep_hrrr_conus': 'HRRR', 'ncep_nbm_conus': 'NBM', 'ecmwf_ifs025': 'ECMWF',
         'icon_seamless': 'ICON', 'gem_seamless': 'GEM', 'ukmo_seamless': 'UK Met Office',
         'meteofrance_seamless': 'Meteo-France', 'jma_seamless': 'JMA'}


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def load(path):
    rows = []
    for p in (path + '.old', path):
        if os.path.exists(p):
            with open(p, newline='') as f:
                rows += list(csv.DictReader(f))
    return rows


def report(rows, min_mph=MIN_MPH):
    """Returns the lines of the report."""
    out = [f'{len(rows)} rows logged']
    with_truck = [r for r in rows if num(r.get('truck_f')) is not None]
    if not with_truck:
        out.append('The truck never sent an outside temperature (OBD PID 0146). '
                   'Your truck may not report it on the OBD port, so this log cannot judge the sources.')
        return out
    moving = [r for r in with_truck if (num(r.get('speed_mph')) or 0) >= min_mph]
    days = len({r['utc'][:10] for r in moving})
    out.append(f'{len(with_truck)} with the truck sensor, {len(moving)} of them at {min_mph} mph or faster, over {days} days')
    if len(moving) < 30:
        out.append('Not enough driving yet: about 30 rows (5 hours at speed) is the least worth reading.')
        if not moving:
            return out
    errs = {}
    for r in moving:
        truth = num(r['truck_f'])
        vals = {k: num(r.get(k)) for k in ['default_f', *VOTE_MODELS]}
        models = [vals[m] for m in VOTE_MODELS if vals[m] is not None]
        if len(models) >= 5:
            vals['avg8'] = sum(models) / len(models)
        for k, v in vals.items():
            if v is not None:
                errs.setdefault(k, []).append(v - truth)
    ranked = sorted(errs, key=lambda k: st.mean(abs(e) for e in errs[k]))
    out.append('Average miss against the truck (lower is better), and which way it leans:')
    for k in ranked:
        e = errs[k]
        out.append(f'  {NAMES.get(k, k):32s} {st.mean(abs(x) for x in e):4.1f}°F   {st.mean(e):+4.1f}°F   ({len(e)} rows)')
    best, now = ranked[0], st.mean(abs(x) for x in errs['default_f'])
    gain = now - st.mean(abs(x) for x in errs[best])
    if best == 'default_f' or gain < 0.3:
        out.append('Verdict: keep Archer as it is. Nothing beats it by 0.3°F or more.')
    else:
        out.append(f'Verdict: {NAMES.get(best, best)} beats Archer now by {gain:.1f}°F on average.')
    return out


if __name__ == '__main__':
    print('\n'.join(report(load(sys.argv[1] if len(sys.argv) > 1 else 'weather_log.csv'))))
