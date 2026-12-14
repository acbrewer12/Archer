# Weather backtest (Dec 14, 2026)

Checks Archer's weather choices against a month of real airport readings
(TBN, UNO, JEF, VIH, FAM; Nov 13 to Dec 14, 2026). Scoring starts Nov 20; the first
week only trains the error weights.

Data, saved in `data/` (not committed):
- `asos.csv`: hourly METARs from the Iowa Environmental Mesonet ASOS download
  (`mesonet.agron.iastate.edu/cgi-bin/request/asos.py`, fields tmpf, p01i, wxcodes).
- `hf.json`: Open-Meteo historical forecast API, hourly temperature_2m and precipitation
  for best_match and the 8 models in `weather_exact.VOTE_MODELS` plus gfs_seamless,
  one location per station in the order above.

Run: `python3 backtest.py data` and `python3 station_test.py data`.

Results (temperature mean error, rain score = hits / (hits + false + missed)):

| Recipe | Temp error | Rain score |
|---|---|---|
| Open-Meteo default (HRRR, Archer today) | 1.27°F | 0.57 |
| Average of 8 models | 1.67°F | 0.72 |
| Median of 8 | 1.63°F | 0.72 |
| Weighted by past-week error (1/err^4) | 1.38°F | 0.72 |
| Weighted (1/err^8) | 1.26°F | 0.72 |

- Temperature: no blend beat the default model. Note HRRR takes in these same airports'
  readings, so it is at its best right at them; a spot between airports (Salem) may differ.
- Rain: the 8-model vote beat the default clearly (90% range of the gain +0.09 to +0.21
  when days are resampled). More models helped: 2 models 0.54, 3 models 0.71, 8 models 0.72.
- A station 30-40 miles away deciding rain or dry: 0.67, worse than the vote's 0.78 on
  the same hours. So stations only name the kind of precipitation now.
