/* Archer shared live data (Dec 2026).
   The audience pages (Passenger, Family, Valet) use this so they judge the
   truck exactly like the Owner page: same normal ranges, same warning words,
   same "is the engine really running" check, same offline rule.
   If you change a threshold here, change it in archer_tier1.html too. */
(function () {
  const num = v => { const n = typeof v === 'string' ? parseFloat(v) : v; return Number.isFinite(n) ? n : null; };
  const $ = id => document.getElementById(id);

  // Normal ranges, the same as the Owner page.
  const READINGS = {
    coolant:   {name: 'Coolant', unit: '°F', min: 100, max: 260, step: 20, normal: [160, 210], dp: 0},
    oilPsi:    {name: 'Oil pressure', unit: 'psi', min: 0, max: 80, step: 10, normal: [20, 65], dp: 0},
    transTemp: {name: 'Trans temp', unit: '°F', min: 80, max: 260, step: 20, normal: [150, 220], dp: 0},
    battery:   {name: 'Battery', unit: 'V', min: 10, max: 16, step: 1, normal: [13, 14.8], dp: 1},
    oilTemp:   {name: 'Oil temp', unit: '°F', min: 100, max: 280, step: 20, normal: [180, 230], dp: 0},
  };
  // A reading outside [low, high], or a jump bigger than the third number in
  // one poll, waits until the next poll agrees. Stops one bad sensor read
  // from showing a scary number.
  const SENSOR_SANE = {coolant: [-40, 300, 40], oilTemp: [-40, 320, 40], transTemp: [-40, 320, 40], oilPsi: [0, 120, 60], battery: [0, 20, 4]};
  const value = {}, doubt = {}, pending = {};
  function takeReading(key, raw) {
    const v = num(raw), r = SENSOR_SANE[key];
    if (v == null || v < r[0] || v > r[1]) { doubt[key] = true; return; }
    const last = value[key];
    const jump = last != null && Math.abs(v - last) > r[2];
    const agrees = pending[key] != null && Math.abs(v - pending[key]) <= r[2];
    if (jump && !agrees) { pending[key] = v; doubt[key] = true; return; }
    pending[key] = null; doubt[key] = false; value[key] = v;
  }
  // 0 psi oil and 12.5 V are normal with the engine off, so those two are
  // only judged after the engine has run over 400 rpm for 3 seconds.
  let engOnSince = 0;
  function engineSettled(rpm, mph) {
    if (!(rpm > 400)) { engOnSince = 0; return false; }
    if (!engOnSince) engOnSince = Date.now();
    // Rolling down the road, the engine has been running a while, even if
    // this page only just opened.
    if (mph > 5) return true;
    return Date.now() - engOnSince > 3000;
  }
  // Returns {state, word, alert}. state: good | cold | caution | alarm | off.
  function judge(key, settled) {
    const v = value[key];
    if (v == null) return {state: 'off', word: doubt[key] ? 'Checking sensor' : 'No reading'};
    const f = n => n.toFixed(READINGS[key].dp);
    switch (key) {
      case 'coolant':
        if (v > 220) return {state: 'alarm', word: 'Overheating', alert: `Coolant is ${f(v)}°F. Pull over when it's safe.`};
        if (v > 210) return {state: 'caution', word: 'Running hot', alert: `Coolant is ${f(v)}°F, above its normal 160 to 210°F.`};
        if (v < 160) return {state: 'cold', word: engOnSince ? 'Warming up' : 'Cold'};
        return {state: 'good', word: 'Normal'};
      case 'oilPsi':
        if (!settled) return {state: 'off', word: engOnSince ? 'Starting up' : 'Engine off'};
        if (v < 20) return {state: 'alarm', word: 'Low', alert: `Oil pressure is ${f(v)} psi. Pull over when it's safe.`};
        return {state: 'good', word: 'Normal'};
      case 'transTemp':
        if (v > 220) return {state: 'caution', word: 'Running hot', alert: `Trans temp is ${f(v)}°F, above its normal 150 to 220°F.`};
        if (v < 150) return {state: 'cold', word: engOnSince ? 'Warming up' : 'Cold'};
        return {state: 'good', word: 'Normal'};
      case 'battery':
        if (v < 11.5) return {state: 'alarm', word: 'Very low', alert: `Battery is ${f(v)} V. The truck may not restart.`};
        if (!settled) return {state: 'off', word: engOnSince ? 'Starting up' : 'Engine off'};
        if (v < 13) return {state: 'caution', word: 'Charging low', alert: `Battery is ${f(v)} V with the engine running.`};
        return {state: 'good', word: 'Normal'};
      case 'oilTemp':
        if (v > 230) return {state: 'alarm', word: 'High', alert: `Oil temperature is ${f(v)}°F, above 230°F.`};
        if (v < 180) return {state: 'cold', word: engOnSince ? 'Warming up' : 'Cold'};
        return {state: 'good', word: 'Normal'};
    }
  }
  const RANK = {alarm: 3, caution: 2};
  // The most serious reading right now, or null when all is well.
  function worst(settled) {
    let top = null;
    for (const k of Object.keys(READINGS)) {
      const j = judge(k, settled);
      if (RANK[j.state] && (!top || RANK[j.state] > RANK[top.state])) top = {key: k, ...j};
    }
    return top;
  }

  // Moving: over 10 mph, back to parked under 7, so it doesn't flicker at 9.
  let moving = false;
  function updateMoving(mph) {
    const next = moving ? mph >= 7 : mph > 10;
    if (next !== moving) { moving = next; document.body.classList.toggle('moving', moving); }
    return moving;
  }

  // Offline: after 4 missed polls (about 4 seconds) the page says so and
  // keeps the last values, greyed. It clears on the next good answer.
  let fails = 0, offline = false, lastLiveAt = null;
  function setOffline(on) {
    offline = on; document.body.classList.toggle('offline', on);
    // The sentence at the top was true when the truck last answered, not now.
    document.querySelectorAll('.status .line, [data-last-known]').forEach(el => {
      if (on && !el.dataset.live) { el.dataset.live = el.textContent; el.textContent = 'Last known: ' + el.textContent; }
      else if (!on && el.dataset.live) { if (el.textContent === 'Last known: ' + el.dataset.live) el.textContent = el.dataset.live; delete el.dataset.live; }
    });
    document.querySelectorAll('.offline-strip').forEach(el => {
      el.textContent = on ? `Archer offline. Showing the last values${lastLiveAt ? ' from ' + lastLiveAt.toLocaleTimeString([], {hour: 'numeric', minute: '2-digit'}) : ''}.` : '';
    });
  }
  function start(onData, ms) {
    async function tick() {
      try {
        const r = await fetch('/display_data', {cache: 'no-store'});
        if (!r.ok) throw new Error('HTTP ' + r.status);
        const d = await r.json();
        fails = 0; lastLiveAt = new Date();
        if (offline) setOffline(false);
        const sd = d.sensor_data || {};
        takeReading('coolant', d.coolant); takeReading('oilTemp', d.oil_temp); takeReading('battery', d.battery);
        takeReading('oilPsi', sd.oil_pressure); takeReading('transTemp', sd.trans_temp);
        updateMoving(num(d.speed) || 0);
        onData(d, engineSettled(num(d.rpm), num(d.speed) || 0));
      } catch (e) {
        fails++;
        if (fails >= 4 && !offline) setOffline(true);
      }
    }
    tick(); return setInterval(tick, ms || 1000);
  }

  // Every POST needs the server's CSRF token, or it is refused.
  let token = null;
  async function post(url, body) {
    if (!token) { try { const j = await (await fetch('/csrf_token')).json(); token = j.token || j.csrf_token; } catch (e) {} }
    const r = await fetch(url, {method: 'POST', headers: {'Content-Type': 'application/json', 'X-CSRF-Token': token || ''}, body: JSON.stringify(body || {})});
    if (r.status === 403) token = null;
    return r;
  }

  function clock(id) {
    const el = $(id); if (!el) return;
    const t = () => { el.textContent = new Date().toLocaleTimeString([], {hour: 'numeric', minute: '2-digit'}); };
    t(); setInterval(t, 10000);
  }
  function setTheme(name, key) {
    document.documentElement.dataset.theme = name;
    try { localStorage.setItem(key || 'archer_theme', name); } catch (e) {}
    document.querySelectorAll('[data-theme-btn]').forEach(b => b.setAttribute('aria-pressed', b.dataset.themeBtn === name ? 'true' : 'false'));
  }
  function loadTheme(key) { let t = 'dark'; try { t = localStorage.getItem(key || 'archer_theme') || 'dark'; } catch (e) {} setTheme(t, key); }
  let toastTimer;
  function toast(text) {
    let el = $('toast');
    if (!el) { el = document.createElement('div'); el.id = 'toast'; el.className = 'toast'; el.setAttribute('role', 'status'); document.body.appendChild(el); }
    el.textContent = text; el.hidden = false;
    clearTimeout(toastTimer); toastTimer = setTimeout(() => { el.hidden = true; }, 3500);
  }
  // Puts a reading's value, words and colour into the page.
  function showVital(key, settled, ids) {
    const j = judge(key, settled), v = value[key], R = READINGS[key];
    if (ids.value) $(ids.value).textContent = v == null ? '-' : v.toFixed(R.dp);
    if (ids.word) { const w = $(ids.word); w.textContent = j.word; w.className = 'st-' + j.state; }
    if (ids.mark && v != null) {
      const p = Math.max(0, Math.min(100, (v - R.min) / (R.max - R.min) * 100));
      const m = $(ids.mark); m.style.left = p + '%'; m.style.background = j.state === 'good' ? 'var(--text)' : `var(--${j.state === 'off' ? 'faint' : j.state})`;
    }
    return j;
  }
  function bandNormal(key, el) {
    const R = READINGS[key];
    el.style.left = (R.normal[0] - R.min) / (R.max - R.min) * 100 + '%';
    el.style.width = (R.normal[1] - R.normal[0]) / (R.max - R.min) * 100 + '%';
  }

  // Cluster-style scale under a range bar: a tick at each step, taller at the
  // ends, the end numbers (or E and F) under it, like the Owner page.
  function ticks(box, min, max, step, ends, middle) {
    if (!box || box.dataset.done) return; box.dataset.done = '1';
    const t = document.createElement('div'); t.className = 'ticks'; t.setAttribute('aria-hidden', 'true');
    for (let v = min; v <= max + 1e-9; v += step) {
      const s = document.createElement('span');
      if (Math.abs(v - min) < 1e-9 || Math.abs(v - max) < 1e-9) s.className = 'end';
      s.style.left = ((v - min) / (max - min) * 100) + '%'; t.appendChild(s);
    }
    const w = document.createElement('div'); w.className = 'scale-words';
    const a = document.createElement('span'), m = document.createElement('span'), b = document.createElement('span');
    a.className = b.className = 'end'; m.className = 'band-words';
    a.textContent = ends[0]; b.textContent = ends[1]; m.textContent = middle || '';
    w.append(a, m, b); box.after(t); t.after(w);
  }
  function scaleFor(key, band) {
    const R = READINGS[key];
    ticks(band, R.min, R.max, R.step, [String(R.min), String(R.max)], `Normal ${R.normal[0]} to ${R.normal[1]} ${R.unit}`);
  }

  // Fuel gauge: moves the mark to the tank level, amber when the truck says low.
  function fuelMark(mark, pct, low) {
    if (!mark) return;
    if (pct == null) { mark.hidden = true; return; }
    mark.hidden = false; mark.style.left = Math.max(0, Math.min(100, pct)) + '%';
    mark.classList.toggle('low', !!low);
  }
  // 4L80E gear: the gear number while rolling, the selector letter when stopped.
  function gearOf(d) {
    const g = num((d.sensor_data || {}).gear_pos), rolling = (num(d.speed) || 0) >= 1;
    const p = typeof d.prndl === 'string' && d.prndl ? d.prndl : (typeof d.gear === 'string' ? d.gear : null);
    return {rolling, n: g >= 1 && g <= 4 ? g : null, letter: rolling ? (g >= 1 && g <= 4 ? String(g) : 'D') : (p || '-')};
  }
  function gearStrip(el, d) {
    if (!el) return;
    const g = gearOf(d);
    el.querySelectorAll('span').forEach((s, i) => s.classList.toggle('on', g.rolling && g.n === i + 1));
    return g;
  }

  window.Archer = {ticks, scaleFor, fuelMark, gearOf, gearStrip, num, READINGS, value, takeReading, engineSettled, judge, worst, updateMoving,
    start, post, clock, setTheme, loadTheme, toast, showVital, bandNormal,
    get moving() { return moving; }, get offline() { return offline; }};
})();
