"""Weather for the exact spot the truck is in. Free, no API keys, read-only.

Sources, best first:
  1. The truck's own outside temperature (OBD PID 0146), when the truck reports it.
  2. Open-Meteo's default model for the truck's GPS point (temperature, wind, clouds).
     In the US that is NOAA's HRRR/GFS. A month of backtests at five Ozarks airports
     (Nov 13 to Dec 14, 2026) found no blend of models beat it on temperature.
  3. Rain or not: a vote of 8 independent models for the current hour. The same
     backtest found the vote right far more often than any one model
     (rain score 0.72 against 0.57 for the default model).
  4. The nearest official weather station (api.weather.gov), within 40 miles and
     90 minutes, only to say what kind of precipitation it is. Letting a station
     30-40 miles away decide rain or dry made the call worse in the backtest.

Kept free of Flask so it can be tested on its own:
    python3 weather_exact.py 37.6456 -91.5362
"""
import datetime as _dt
import json
import math
import time
import urllib.request

UA = {'User-Agent': 'Archer/1.0 archer@ayden.dev'}
STATION_MAX_AGE_MIN = 90     # older station readings are ignored
STATION_MAX_MI      = 40     # farther stations are ignored
STATION_RECHECK_MI  = 2.0    # look up the nearby stations again after this far
STATION_TRY         = 3      # nearest stations to try before giving up

OM_URL = ('https://api.open-meteo.com/v1/forecast?latitude={lat:.4f}&longitude={lon:.4f}'
          '&current=temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,'
          'wind_speed_10m,precipitation'
          '&temperature_unit=fahrenheit&wind_speed_unit=mph&precipitation_unit=inch&timezone=GMT')
# Rain vote: 8 independent models (GFS seamless is HRRR here, so it is left out).
VOTE_MODELS = ('ncep_hrrr_conus', 'ncep_nbm_conus', 'ecmwf_ifs025', 'icon_seamless',
               'gem_seamless', 'ukmo_seamless', 'meteofrance_seamless', 'jma_seamless')
VOTE_MM = 0.1                # a model "says rain" at 0.1 mm or more in the hour
OM_VOTE_URL = ('https://api.open-meteo.com/v1/forecast?latitude={lat:.4f}&longitude={lon:.4f}'
               '&hourly=temperature_2m,precipitation,weather_code&models=' + ','.join(VOTE_MODELS) +
               '&temperature_unit=fahrenheit&past_hours=1&forecast_hours=3&timezone=GMT')
NWS_POINT = 'https://api.weather.gov/points/{lat:.4f},{lon:.4f}'
NWS_LATEST = 'https://api.weather.gov/stations/{sid}/observations/latest'

PRECIP = {'Rain', 'Rain Showers', 'Scattered Showers', 'Thunderstorm', 'Drizzle',
          'Freezing Rain', 'Snow', 'Snow Showers', 'Precipitation'}
SNOW = {'Snow', 'Snow Showers'}


def http_json(url, timeout=8):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return json.loads(r.read())


def miles(lat1, lon1, lat2, lon2):
    p = math.pi / 180
    a = (math.sin((lat2 - lat1) * p / 2) ** 2
         + math.cos(lat1 * p) * math.cos(lat2 * p) * math.sin((lon2 - lon1) * p / 2) ** 2)
    return 3958.8 * 2 * math.asin(math.sqrt(a))


def _epoch(iso):
    if not iso:
        return None
    if iso.endswith('Z'):
        iso = iso[:-1] + '+00:00'
    t = _dt.datetime.fromisoformat(iso)
    if t.tzinfo is None:
        t = t.replace(tzinfo=_dt.timezone.utc)
    return t.timestamp()


def wmo_condition(code):
    code = int(code or 0)
    if code == 0:                  return 'Clear'
    if code in (1, 2):             return 'Partly Cloudy'
    if code == 3:                  return 'Cloudy'
    if code in (45, 48):           return 'Fog'
    if code in (51, 53, 55):       return 'Drizzle'
    if code in (56, 57, 66, 67):   return 'Freezing Rain'
    if code in (61, 63, 65):       return 'Rain'
    if code in (71, 73, 75, 77):   return 'Snow'
    if code in (80, 81, 82):       return 'Rain Showers'
    if code in (85, 86):           return 'Snow Showers'
    if code in (95, 96, 99):       return 'Thunderstorm'
    return 'Cloudy'


def parse_condition(desc):
    d = (desc or '').lower()
    if 'thunder' in d:                                              return 'Thunderstorm'
    if 'snow' in d or 'blizzard' in d:                              return 'Snow'
    if 'freezing' in d or 'sleet' in d or 'ice' in d:               return 'Freezing Rain'
    if 'vicinity' in d and ('shower' in d or 'rain' in d):          return 'Scattered Showers'
    if 'shower' in d:                                               return 'Rain Showers'
    if 'rain' in d or 'drizzle' in d:                               return 'Rain'
    if 'precipitation' in d:                                        return 'Precipitation'
    if 'overcast' in d:                                             return 'Overcast'
    if 'mostly cloudy' in d:                                        return 'Mostly Cloudy'
    if 'partly' in d:                                               return 'Partly Cloudy'
    if 'cloudy' in d:                                               return 'Cloudy'
    if any(w in d for w in ('clear', 'sunny', 'fair', 'few clouds')): return 'Clear'
    if 'fog' in d or 'mist' in d:                                   return 'Fog'
    return (d[:20] or 'Cloudy').title()


class StationFinder:
    """Nearby official stations for a point, looked up again after a 2-mile move."""

    def __init__(self):
        self.lat = self.lon = None
        self.stations = []      # [(miles, id, name, lat, lon)]
        self.place = ''         # nearest town from the NWS lookup, e.g. "Salem, MO"

    def nearby(self, lat, lon, fetch):
        if self.lat is None or miles(lat, lon, self.lat, self.lon) > STATION_RECHECK_MI or not self.stations:
            pts = fetch(NWS_POINT.format(lat=lat, lon=lon))
            props = pts.get('properties', {})
            rel = props.get('relativeLocation', {}).get('properties', {})
            self.place = f"{rel.get('city', '')}, {rel.get('state', '')}".strip(', ')
            feats = fetch(props['observationStations']).get('features', [])
            out = []
            for f in feats[:12]:
                p = f.get('properties', {})
                c = (f.get('geometry') or {}).get('coordinates') or [None, None]
                if c[0] is None:
                    continue
                out.append((miles(lat, lon, c[1], c[0]), p.get('stationIdentifier'), p.get('name', ''), c[1], c[0]))
            self.stations = sorted(out)
            self.lat, self.lon = lat, lon
        # distances from where the truck is now, not from the last lookup
        return sorted((miles(lat, lon, s[3], s[4]),) + s[1:] for s in self.stations)


_finder = StationFinder()


def station_reading(lat, lon, fetch=http_json, now=None, finder=None):
    """Freshest nearby official reading, or None. Never raises."""
    now = now or time.time()
    finder = finder or _finder
    try:
        near = finder.nearby(lat, lon, fetch)
    except Exception:
        return None
    for dist, sid, name, *_ in near[:STATION_TRY]:
        if dist > STATION_MAX_MI:
            break
        try:
            p = fetch(NWS_LATEST.format(sid=sid)).get('properties', {})
        except Exception:
            continue
        t = _epoch(p.get('timestamp'))
        if t is None:
            continue
        age_min = (now - t) / 60
        c = (p.get('temperature') or {}).get('value')
        text = (p.get('textDescription') or '').strip()
        if age_min > STATION_MAX_AGE_MIN or (c is None and not text):
            continue
        return {
            'id': sid, 'name': name, 'miles': round(dist, 1), 'age_min': round(age_min),
            'observed_at': t,
            'temp': round(c * 9 / 5 + 32) if c is not None else None,
            'text': text, 'condition': parse_condition(text) if text else None,
        }
    return None


def model_vote(lat, lon, fetch=http_json, now=None):
    """Rain vote of VOTE_MODELS for the hour now falls in, or None. Never raises.
    Open-Meteo's hourly precipitation at time T is the total for the hour ending at T."""
    now = now or time.time()
    try:
        h = fetch(OM_VOTE_URL.format(lat=lat, lon=lon))['hourly']
        times = [_epoch(t if t.endswith('Z') else t + 'Z') for t in h['time']]
        i = next(i for i, t in enumerate(times) if t >= now)
    except Exception:
        return None
    wet, conds, temps = 0, {}, {}
    for m in VOTE_MODELS:
        mm = (h.get('precipitation_' + m) or [None] * len(times))[i]
        if mm is None:
            continue
        t = (h.get('temperature_2m_' + m) or [None] * len(times))[i]
        if t is not None:
            temps[m] = round(float(t), 1)
        if mm >= VOTE_MM:
            wet += 1
            c = wmo_condition((h.get('weather_code_' + m) or [None] * len(times))[i])
            if c in PRECIP:
                conds[c] = conds.get(c, 0) + 1
    voted = sum(1 for m in VOTE_MODELS if (h.get('precipitation_' + m) or [None] * len(times))[i] is not None)
    if voted < 5:              # too few models answered to trust a vote
        return None
    kind = max(sorted(conds), key=conds.get) if conds else 'Precipitation'
    return {'wet': wet, 'of': voted, 'raining': wet * 2 > voted, 'kind': kind, 'temps': temps}


def get_exact_weather(lat, lon, fetch=http_json, truck_outside_f=None, now=None, finder=None):
    """Weather at the truck's spot, in the same shape archer.py's `weather` dict uses,
    plus source, observed_at (epoch of the temperature) and station. Raises only if the
    model itself can't be reached; archer.py then falls back to its older sources."""
    now = now or time.time()
    om = fetch(OM_URL.format(lat=lat, lon=lon))
    cur = om['current']
    model_temp = round(float(cur['temperature_2m']))
    model_cond = wmo_condition(cur.get('weather_code'))
    wind = round(float(cur.get('wind_speed_10m') or 0))
    feels = round(float(cur.get('apparent_temperature', cur['temperature_2m'])))
    humid = round(float(cur.get('relative_humidity_2m') or 50))
    precip = float(cur.get('precipitation') or 0)
    model_at = _epoch(cur.get('time')) or now

    stn = station_reading(lat, lon, fetch, now, finder)
    vote = model_vote(lat, lon, fetch, now)
    stn_wet = bool(stn and stn['condition'] in PRECIP)

    condition = model_cond
    if vote:
        # Rain or dry: the vote decides. What kind: a nearby station that also sees
        # it, then the models' own majority.
        if vote['raining']:
            if model_cond not in PRECIP:
                condition = vote['kind']
            if stn_wet and stn['condition'] != 'Precipitation':
                condition = stn['condition']
        elif model_cond in PRECIP:
            condition = 'Cloudy'
    elif stn and stn['condition']:
        # No vote (models unreachable): a fresh, near station wins, either way.
        if stn_wet or model_cond in PRECIP:
            condition = stn['condition']

    if truck_outside_f is not None:
        temp, source, observed_at = round(truck_outside_f), 'truck', now
        feels = temp + (feels - model_temp)   # keep the model's wind and humidity effect
    else:
        temp, source, observed_at = model_temp, 'model', model_at

    return {
        'temp': temp, 'condition': condition, 'desc': condition,
        'wind': wind, 'precip': precip, 'feels_like': feels, 'humidity': humid,
        'raining': condition in PRECIP, 'freezing': temp < 32, 'snowing': condition in SNOW,
        'source': source, 'observed_at': observed_at,
        'model_temp': model_temp,
        'station': stn,
        'vote': vote,
        'place': (finder or _finder).place,
    }



# ── Temperature log ─────────────────────────────────────────────
# One row every 10 minutes while Archer runs: each model's temperature next to the
# truck's own outside reading, so a week of drives shows which source is right in
# Salem. Read it with: python3 tools/weather_log_report.py weather_log.csv
LOG_FIELDS = (['utc', 'lat', 'lon', 'speed_mph', 'truck_f', 'default_f']
              + list(VOTE_MODELS) + ['vote_wet', 'vote_of', 'station', 'station_f', 'station_mi'])
LOG_EVERY_S = 600            # one row per 10 minutes, about 150 bytes each
LOG_MAX_BYTES = 1_000_000    # about 6 weeks of rows; then it becomes .old and starts again


class TempLog:
    def __init__(self, path='weather_log.csv', every=LOG_EVERY_S, max_bytes=LOG_MAX_BYTES):
        self.path, self.every, self.max_bytes, self.last = path, every, max_bytes, 0.0

    def add(self, w, lat, lon, truck_f=None, speed_mph=None, now=None):
        """Append one row from a get_exact_weather() result. Returns True if written.
        Rows are written even when the truck reports no outside temperature (truck_f
        blank), so the report can say whether the truck ever sends it."""
        import csv, os
        now = now or time.time()
        vote = (w or {}).get('vote')
        if not vote or now - self.last < self.every:
            return False
        if os.path.exists(self.path) and os.path.getsize(self.path) > self.max_bytes:
            os.replace(self.path, self.path + '.old')
        new = not os.path.exists(self.path)
        stn = w.get('station') or {}
        row = {'utc': _dt.datetime.fromtimestamp(now, _dt.timezone.utc).strftime('%Y-%m-%dT%H:%M'),
               'lat': f'{lat:.2f}', 'lon': f'{lon:.2f}',
               'speed_mph': '' if speed_mph is None else round(speed_mph),
               'truck_f': '' if truck_f is None else round(float(truck_f), 1),
               'default_f': w.get('model_temp', ''),
               'vote_wet': vote['wet'], 'vote_of': vote['of'],
               'station': stn.get('id', ''), 'station_f': stn.get('temp', ''), 'station_mi': stn.get('miles', '')}
        for m in VOTE_MODELS:
            row[m] = vote['temps'].get(m, '')
        with open(self.path, 'a', newline='') as f:
            out = csv.DictWriter(f, fieldnames=LOG_FIELDS)
            if new:
                out.writeheader()
            out.writerow(row)
        self.last = now
        return True

if __name__ == '__main__':
    import sys
    lat, lon = float(sys.argv[1]), float(sys.argv[2])
    print(json.dumps(get_exact_weather(lat, lon), indent=2, default=str))
