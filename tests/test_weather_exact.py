"""Offline tests for weather_exact.py: no network, fake fetch.
Run: python3 -m unittest discover -s tests"""
import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import weather_exact as wx

NOW = 1765690200.0          # 2025-12-14T05:30:00Z, a fixed clock (date only labels the fixture)
HOURS = ['2025-12-14T05:00', '2025-12-14T06:00', '2025-12-14T07:00']


class Finder:
    place = 'Salem, MO'
    def __init__(self, near): self.near = near
    def nearby(self, lat, lon, fetch): return self.near


def om_current(code=3, temp=40.0):
    return {'current': {'time': '2025-12-14T05:30', 'temperature_2m': temp, 'apparent_temperature': temp - 4,
                        'relative_humidity_2m': 95, 'weather_code': code, 'wind_speed_10m': 8, 'precipitation': 0}}


def om_vote(wet_models, codes=None, drop=()):
    h = {'time': HOURS}
    for m in wx.VOTE_MODELS:
        if m in drop:
            continue
        wet = m in wet_models
        h['precipitation_' + m] = [0.0, 0.6 if wet else 0.0, 0.0]
        h['temperature_2m_' + m] = [37.0, 36.0, 35.0]
        h['weather_code_' + m] = [3, (codes or {}).get(m, 61) if wet else 3, 3]
    return {'hourly': h}


def fetcher(current, vote=None, station=None):
    def fetch(url):
        if 'current=' in url: return current
        if 'hourly=' in url:
            if vote is None: raise OSError('down')
            return vote
        if 'observations/latest' in url:
            if station is None: raise OSError('none')
            return {'properties': station}
        raise AssertionError(url)
    return fetch


def station(text, minutes_ago=10, temp_c=2.0):
    import datetime as dt
    t = dt.datetime.fromtimestamp(NOW - minutes_ago * 60, dt.timezone.utc).isoformat()
    return {'timestamp': t, 'temperature': {'value': temp_c}, 'textDescription': text}


M = list(wx.VOTE_MODELS)


class ParseCondition(unittest.TestCase):
    def test_unknown_precipitation_is_precipitation(self):
        self.assertEqual(wx.parse_condition('Unknown Precipitation and Fog/Mist'), 'Precipitation')
        self.assertIn('Precipitation', wx.PRECIP)

    def test_fog_alone_is_fog(self):
        self.assertEqual(wx.parse_condition('Fog/Mist'), 'Fog')


class Vote(unittest.TestCase):
    def test_majority_wet_is_rain(self):
        v = wx.model_vote(37.6, -91.5, fetcher(None, om_vote(M[:6])), NOW)
        self.assertEqual((v['wet'], v['of'], v['raining'], v['kind']), (6, 8, True, 'Rain'))

    def test_half_is_not_a_majority(self):
        self.assertFalse(wx.model_vote(37.6, -91.5, fetcher(None, om_vote(M[:4])), NOW)['raining'])

    def test_uses_the_hour_now_falls_in(self):
        # 05:30 falls in the hour ending 06:00, the only wet slot in the fixture
        self.assertEqual(wx.model_vote(37.6, -91.5, fetcher(None, om_vote(M)), NOW)['wet'], 8)

    def test_kind_is_the_wet_models_majority(self):
        codes = {m: 71 for m in M[:5]}
        self.assertEqual(wx.model_vote(37.6, -91.5, fetcher(None, om_vote(M[:7], codes)), NOW)['kind'], 'Snow')

    def test_too_few_models_means_no_vote(self):
        self.assertIsNone(wx.model_vote(37.6, -91.5, fetcher(None, om_vote(M, drop=M[:4])), NOW))

    def test_unreachable_means_no_vote(self):
        self.assertIsNone(wx.model_vote(37.6, -91.5, fetcher(None, None), NOW))


class ExactWeather(unittest.TestCase):
    def run_it(self, code=3, wet=(), stn=None, near=((33.0, 'KTBN', 'Rolla'),), truck=None, vote=True):
        f = fetcher(om_current(code), om_vote(list(wet)) if vote else None, stn)
        return wx.get_exact_weather(37.6456, -91.5362, f, truck, NOW, Finder(list(near)))

    def test_tonight_vote_says_rain_although_default_model_is_dry(self):
        # Dec 13 at 11 PM: default model cloudy, 7 of 9 models wet, KTBN 33 mi away clear
        w = self.run_it(code=3, wet=M[2:], stn=station('Clear'))
        self.assertTrue(w['raining']); self.assertEqual(w['condition'], 'Rain')

    def test_vote_dry_overrides_model_rain_and_far_station(self):
        w = self.run_it(code=61, wet=M[:2], stn=station('Light Rain'))
        self.assertFalse(w['raining']); self.assertEqual(w['condition'], 'Cloudy')

    def test_station_gives_the_kind_when_both_see_it(self):
        w = self.run_it(code=61, wet=M, stn=station('Light Snow'))
        self.assertEqual(w['condition'], 'Snow'); self.assertTrue(w['snowing'])

    def test_unknown_precip_station_keeps_the_models_kind(self):
        w = self.run_it(code=3, wet=M, stn=station('Unknown Precipitation and Fog/Mist'))
        self.assertEqual(w['condition'], 'Rain')

    def test_station_over_40_miles_is_ignored(self):
        w = self.run_it(code=3, vote=False, stn=station('Light Rain'), near=((57.0, 'KUNO', 'Poplar Bluff'),))
        self.assertIsNone(w['station']); self.assertEqual(w['condition'], 'Cloudy')

    def test_station_up_to_90_minutes_old_counts(self):
        self.assertIsNotNone(self.run_it(stn=station('Clear', minutes_ago=80))['station'])
        self.assertIsNone(self.run_it(stn=station('Clear', minutes_ago=100))['station'])

    def test_no_vote_falls_back_to_near_station(self):
        w = self.run_it(code=3, vote=False, stn=station('Unknown Precipitation and Fog/Mist'))
        self.assertTrue(w['raining']); self.assertIsNone(w['vote'])

    def test_temperature_stays_on_default_model_and_truck_wins(self):
        self.assertEqual(self.run_it(wet=M)['temp'], 40)
        w = self.run_it(wet=M, truck=35.6)
        self.assertEqual((w['temp'], w['source'], w['feels_like']), (36, 'truck', 32))


if __name__ == '__main__':
    unittest.main()


class TemperatureLog(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, 'weather_log.csv')
        f = fetcher(om_current(), om_vote(M), station('Light Rain'))
        self.w = wx.get_exact_weather(37.6456, -91.5362, f, None, NOW, Finder([(10.0, 'KXXX', 'Near')]))

    def rows(self):
        import csv
        with open(self.path, newline='') as f:
            return list(csv.DictReader(f))

    def test_writes_every_model_next_to_the_truck(self):
        log = wx.TempLog(self.path)
        self.assertTrue(log.add(self.w, 37.6456, -91.5362, truck_f=35.6, speed_mph=55, now=NOW))
        r = self.rows()[0]
        self.assertEqual((r['truck_f'], r['default_f'], r['speed_mph'], r['lat']), ('35.6', '40', '55', '37.65'))
        self.assertEqual(r['ncep_nbm_conus'], '36.0'); self.assertEqual(r['station'], 'KXXX')

    def test_once_per_ten_minutes(self):
        log = wx.TempLog(self.path)
        self.assertTrue(log.add(self.w, 37.6, -91.5, 35, 50, NOW))
        self.assertFalse(log.add(self.w, 37.6, -91.5, 35, 50, NOW + 300))
        self.assertTrue(log.add(self.w, 37.6, -91.5, 35, 50, NOW + 600))
        self.assertEqual(len(self.rows()), 2)

    def test_no_truck_reading_leaves_it_blank(self):
        wx.TempLog(self.path).add(self.w, 37.6, -91.5, None, None, NOW)
        self.assertEqual(self.rows()[0]['truck_f'], '')

    def test_no_vote_writes_nothing(self):
        w = dict(self.w, vote=None)
        self.assertFalse(wx.TempLog(self.path).add(w, 37.6, -91.5, 35, 50, NOW))
        self.assertFalse(os.path.exists(self.path))

    def test_starts_a_new_file_when_full(self):
        log = wx.TempLog(self.path, max_bytes=100)
        log.add(self.w, 37.6, -91.5, 35, 50, NOW); log.add(self.w, 37.6, -91.5, 35, 50, NOW + 600)
        self.assertTrue(os.path.exists(self.path + '.old')); self.assertEqual(len(self.rows()), 1)


class LogReport(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'tools'))
        import weather_log_report
        self.rep = weather_log_report

    def row(self, truck, speed, default, models):
        r = {'utc': '2026-12-15T14:00', 'truck_f': truck, 'speed_mph': speed, 'default_f': default}
        r.update({m: models for m in M})
        return r

    def test_no_truck_sensor_says_so(self):
        out = self.rep.report([self.row('', '', 40, 36)])
        self.assertIn('never sent an outside temperature', out[-1])

    def test_slow_rows_do_not_count_and_best_source_wins(self):
        rows = [self.row(36, 50, 40, 36.2) for _ in range(40)] + [self.row(50, 5, 40, 36) for _ in range(40)]
        out = '\n'.join(self.rep.report(rows))
        self.assertIn('40 of them at 25 mph', out)
        self.assertIn('beats Archer now by 3.8', out)

    def test_close_call_keeps_archer(self):
        out = self.rep.report([self.row(36, 50, 36.1, 36.2) for _ in range(40)])
        self.assertIn('keep Archer as it is', out[-1])
