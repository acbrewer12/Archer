"""Weather for the exact spot the truck is in. Free, no API keys, read-only.

Three sources, best first:
  1. The truck's own outside temperature (OBD PID 0146), when the truck reports it.
  2. Open-Meteo's 3 km model for the truck's GPS point (temperature, wind, clouds).
  3. The nearest official weather station (api.weather.gov) for rain and snow,
     used only when its reading is under an hour old.

Kept free of Flask so it can be tested on its own:
    python3 weather_exact.py 37.6456 -91.5362
"""
import datetime as _dt
import json
import math
import time
import urllib.request

UA = {'User-Agent': 'Archer/1.0 archer@ayden.dev'}
STATION_MAX_AGE_MIN = 60     # older station readings are ignored
STATION_RECHECK_MI  = 2.0    # look up the nearby stations again after this far
STATION_TRY         = 3      # nearest stations to try before giving up

OM_URL = ('https://api.open-meteo.com/v1/forecast?latitude={lat:.4f}&longitude={lon:.4f}'
          '&current=temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,'
          'wind_speed_10m,precipitation'
          '&temperature_unit=fahrenheit&wind_speed_unit=mph&precipitation_unit=inch&timezone=GMT')
NWS_POINT = 'https://api.weather.gov/points/{lat:.4f},{lon:.4f}'
NWS_LATEST = 'https://api.weather.gov/stations/{sid}/observations/latest'

PRECIP = {'Rain', 'Rain Showers', 'Scattered Showers', 'Thunderstorm', 'Drizzle',
          'Freezing Rain', 'Snow', 'Snow Showers'}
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

    # Rain and snow: a fresh station reading wins over the model, either way.
    condition = model_cond
    if stn and stn['condition']:
        if stn['condition'] in PRECIP:
            condition = stn['condition']
        elif model_cond in PRECIP:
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
        'place': (finder or _finder).place,
    }


if __name__ == '__main__':
    import sys
    lat, lon = float(sys.argv[1]), float(sys.argv[2])
    print(json.dumps(get_exact_weather(lat, lon), indent=2, default=str))
