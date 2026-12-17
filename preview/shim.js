// Preview only: answers the page's server calls with sample truck data, so
// the screens can be looked at on any web host. Pick a scene with #parked,
// #driving, #hot, #offline (and #trip on the Owner page).
(function () {
  const h = location.hash.slice(1).split(',');
  const scene = h.find(x => ['parked', 'driving', 'hot', 'offline', 'over'].includes(x)) || 'driving';
  const screen = h.find(x => ['drive', 'trip', 'truck', 'music'].includes(x));
  try { if (screen) sessionStorage.setItem('archer_v2_screen', screen); localStorage.setItem('archer_onboarded', '1'); } catch (e) {}
  const base = {
    vehicle_name: 'Sierra 2500HD', speed: 42, rpm: 1850, coolant: 196, oil_temp: 205, battery: 14.1,
    sensor_data: {oil_pressure: 42, trans_temp: 178, gear_pos: 3}, gear: 'D', prndl: 'D', current_gear: 3, boost: 0, obd_mode: 'REAL_OBD', build_power: {crank_hp: 333, crank_tq: 379, wheel_hp: 280, wheel_tq: 318}, build_phase: 1,
    weather: '41F clear', fuel_range: 212, fuel_gal: 18.4, fuel_pct: 54, drive_score: 92, drive_grade: 'A',
    road: 'MO-19', fault_count: 0, drive_mode: 'comfort', archer_msg: 'All systems normal.', tc_on: true,
    trip_distance: 23.4, trip_mpg: 13.2, trip_mpg_inst: 14.8, trip_fuel_used: 1.77, odometer: 214380,
    best_060: 8.9, obd_connected: true, link_ok: true,
    build_parts: [{id: 'p1', name: 'Cold air intake', part_number: 'K&N 63-3082', status: 'installed_engine', hp_gain: 8, tq_gain: 6}, {id: 'p2', name: 'Cat-back exhaust', status: 'installed_truck', hp_gain: 10, tq_gain: 8}, {id: 'p3', name: 'Tuner', status: 'on_hand'}, {id: 'p4', name: 'Leveling kit', status: 'pending'}],
    drag_recent_runs: [{et: 15.82, mph: 86, date: 'Nov 30'}, {et: 15.61, mph: 87, date: 'Dec 7'}],
  };
  if (scene === 'parked') Object.assign(base, {speed: 0, rpm: 0, coolant: 92, oil_temp: 88, battery: 12.6, sensor_data: {oil_pressure: 0, trans_temp: 80, gear_pos: 1}, gear: 'P', prndl: 'P'});
  if (scene === 'hot') Object.assign(base, {speed: 31, rpm: 1600, coolant: 224, sensor_data: {oil_pressure: 38, trans_temp: 226, gear_pos: 3}});
  if (scene === 'over') Object.assign(base, {speed: 41, rpm: 2300, sensor_data: {oil_pressure: 44, trans_temp: 176, gear_pos: 4}});
  const pad = n => String(n).padStart(2, '0');
  function history(sensor) {
    const now = Date.now(), out = [];
    for (let i = 1800; i >= 0; i--) {
      const t = new Date(now - i * 1000), k = (1800 - i) / 1800;
      let v;
      if (sensor === 'speed') v = Math.max(0, k < 0.08 ? k * 500 : 38 + 18 * Math.sin(k * 9) + 6 * Math.sin(k * 41) - (k > 0.92 ? (k - 0.92) * 300 : 0));
      else if (sensor === 'coolant_temp') v = Math.min(198, 90 + k * 900) + 3 * Math.sin(k * 30);
      else if (sensor === 'trans_temp') v = Math.min(181, 80 + k * 500) + 2 * Math.sin(k * 25);
      else if (sensor === 'rpm') v = 700 + 1300 * Math.abs(Math.sin(k * 9)) + 200 * Math.sin(k * 60);
      else if (sensor === 'battery_v') v = 14.1 + 0.1 * Math.sin(k * 50);
      else v = 0;
      out.push({timestamp: `${pad(t.getHours())}:${pad(t.getMinutes())}:${pad(t.getSeconds())}`, value: +v.toFixed(1)});
    }
    return {data: out};
  }
  let calls = 0;
  const json = o => Promise.resolve(new Response(JSON.stringify(o), {status: 200, headers: {'Content-Type': 'application/json'}}));
  window.fetch = function (url) {
    url = String(url); const path = url.replace(location.origin, '').split('?')[0];
    if (path.endsWith('/display_data')) { calls++; if (scene === 'offline' && calls > 1) return Promise.reject(new Error('offline')); return json(base); }
    if (path.endsWith('/sensor_history')) return json(history(new URL(url, location.href).searchParams.get('sensor')));
    if (path.endsWith('/trip_stats')) return json({trip_time_minutes: 34, avg_speed_mph: 41, max_speed_mph: 63, hard_braking_events: 1});
    if (path.endsWith('/csrf_token')) return json({token: 'preview'});
    const long = h.includes('long'), nospot = h.includes('nospot');
    if (path.endsWith('/spotify/status')) return json(nospot ? {connected: false} : {connected: true, track: long ? 'A Really Long Song Title That Keeps Going (Live From The Back Forty)' : 'Long Way Home', artist: long ? 'The Sample Artist Band featuring Somebody Else' : 'Sample Artist', playing: true, progress: 74000, duration: 212000, volume: 60});
    if (path.endsWith('/spotify/queue')) return json({queue: long ? Array.from({length: 8}, (_, i) => ({name: 'Queued song ' + (i + 1), artist: 'Sample Band', duration: 180000 + i * 7000})) : [{name: 'Back Roads', artist: 'Sample Band', duration: 198000}, {name: 'Night Drive', artist: 'Another Artist', duration: 241000}]});
    if (path.endsWith('/spotify/playlists')) return json({playlists: long ? Array.from({length: 12}, (_, i) => ({id: String(i), name: 'Playlist ' + (i + 1), tracks: 20 + i * 9})) : [{id: '1', name: 'Truck songs', tracks: 48}, {id: '2', name: 'Road trip', tracks: 112}]});
    if (path.endsWith('/fans/data')) return h.includes('nobuild') ? Promise.reject(new Error('down')) : json({build_parts: base.build_parts || [], drag_recent_runs: base.drag_recent_runs || [], sheet: {vehicle: '2006 GMC Sierra 2500HD', phase: 1, engine: '6.0L LQ4 V8, stock and naturally aspirated', fuel: 'pump gas', hp_estimate: 300}});
    if (path.endsWith('/fans/ask')) return json({response: "I keep where the truck is private. Right now I'm a stock 6.0 with the LSA swap planned."});
    if (path.endsWith('/fans/stats')) return json({reactions: 37, questions_total: 210});
    if (path.endsWith('/notify_tier1')) return json({ok: true, id: 'n1'});
    if (path.endsWith('/tier_response_status')) return json({status: 'pending'});
    return json({});
  };
})();
