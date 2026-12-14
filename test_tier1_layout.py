"""Nothing on the v2 dashboard (archer_tier1.html) may be wider than the screen.

Two layers:

1. TestNoSidewaysScrollRules: static checks on the page's CSS that always run.
   They catch the causes behind the phone bug of Dec 13 (bare `1fr` grid
   tracks that grow to fit their content, `width: max-content` without a
   cap, a wide table with no phone layout, fixed widths wider than a phone).
   They read the CSS; they do not lay the page out, so they can miss a cause
   that is not on this list.

2. TestNoSidewaysScrollInBrowser: loads /tier1 in headless Chromium at
   360x740 (phone) and 1024x600 (head unit), opens every tab and Truck
   sub-screen, and fails if the page or any visible element runs past the
   right or left edge. This is the real measurement. It needs the Python
   `playwright` package and an installed Chromium, and is skipped without them.
"""
import re
import threading

import pytest

from test_archer import archer, _make_cookie  # sets up the environment archer needs

PAGE = 'archer_tier1.html'
PHONE_W = 360
HEAD_W = 1024
PHONE_PAD = 16          # --pad inside the phone media query
HEAD_RAIL = 132         # --rail
HEAD_PAD = 22           # --pad


def _css():
    html = open(PAGE, encoding='utf-8').read()
    css = '\n'.join(re.findall(r'<style[^>]*>(.*?)</style>', html, re.S))
    return html, re.sub(r'/\*.*?\*/', '', css, flags=re.S)


def _blocks(css):
    """Yield (media, selector, body) for every rule, one level of @media deep."""
    i, n = 0, len(css)
    def rules(text, media):
        for m in re.finditer(r'([^{}]+)\{([^{}]*)\}', text):
            yield media, m.group(1).strip(), m.group(2)
    while i < n:
        at = css.find('@media', i)
        if at < 0:
            yield from rules(css[i:], None)
            break
        yield from rules(css[i:at], None)
        open_ = css.index('{', at)
        depth, j = 1, open_ + 1
        while depth:
            depth += {'{': 1, '}': -1}.get(css[j], 0)
            j += 1
        yield from rules(css[open_ + 1:j - 1], css[at + 6:open_].strip())
        i = j


def _is_phone(media):
    return media is not None and 'max-width: 899px' in media


def _decls(body):
    out = {}
    for part in body.split(';'):
        if ':' in part:
            k, v = part.split(':', 1)
            out[k.strip()] = v.strip()
    return out


def _fixed_track_px(value):
    """Least width a grid-template-columns value can take: fixed px tracks and minmax() minimums."""
    total = 0
    for m in re.finditer(r'minmax\(\s*(\d+)px', value):
        total += int(m.group(1))
    rest = re.sub(r'minmax\([^()]*\)', '', value)
    rest = re.sub(r'var\(--rail\)', f'{HEAD_RAIL}px', rest)
    for m in re.finditer(r'(\d+)px', rest):
        total += int(m.group(1))
    return total


class TestNoSidewaysScrollRules:
    def setup_method(self):
        self.html, self.css = _css()
        self.rules = list(_blocks(self.css))
        self.phone = {}
        for media, sel, body in self.rules:
            if _is_phone(media):
                for s in sel.split(','):
                    self.phone.setdefault(s.strip(), {}).update(_decls(body))

    def _phone_overrides(self, selector, prop):
        return all(prop in self.phone.get(s.strip(), {}) for s in selector.split(','))

    def test_grid_tracks_can_shrink(self):
        # A bare `1fr` track is minmax(auto, 1fr): it grows to its widest content
        # and pushes the page sideways. Every fr track must be minmax(0, ...).
        bad = []
        for media, sel, body in self.rules:
            v = _decls(body).get('grid-template-columns')
            if v and re.search(r'\d*\.?\d+fr', re.sub(r'minmax\([^()]*\)', '', v)):
                bad.append(f'{sel} {{ grid-template-columns: {v} }}')
        assert not bad, 'fr tracks without minmax(0, ...):\n' + '\n'.join(bad)

    def test_grids_fit_a_phone(self):
        room = PHONE_W - 2 * PHONE_PAD
        bad = []
        for media, sel, body in self.rules:
            v = _decls(body).get('grid-template-columns')
            if not v or media and not _is_phone(media):
                continue
            least = _fixed_track_px(v)
            if least > room and not (media is None and self._phone_overrides(sel, 'grid-template-columns')):
                bad.append(f'{sel}: at least {least}px, a phone has {room}px')
        assert not bad, '\n'.join(bad)

    def test_grids_fit_the_head_unit(self):
        room = HEAD_W - HEAD_RAIL - 2 * HEAD_PAD
        bad = []
        for media, sel, body in self.rules:
            v = _decls(body).get('grid-template-columns')
            if v and media is None and sel != '.shell' and _fixed_track_px(v) > room:
                bad.append(f'{sel}: at least {_fixed_track_px(v)}px, the head unit has {room}px')
        assert not bad, '\n'.join(bad)

    def test_fixed_widths_fit_a_phone(self):
        room = PHONE_W - 2 * PHONE_PAD
        bad = []
        for media, sel, body in self.rules:
            if media and not _is_phone(media):
                continue
            for prop in ('width', 'min-width'):
                v = _decls(body).get(prop, '')
                m = re.fullmatch(r'(\d+)px', v)
                if m and int(m.group(1)) > room and not (media is None and self._phone_overrides(sel, prop)):
                    bad.append(f'{sel} {{ {prop}: {v} }}')
        assert not bad, 'wider than a phone:\n' + '\n'.join(bad)

    def test_max_content_is_capped(self):
        bad = []
        for media, sel, body in self.rules:
            d = _decls(body)
            if d.get('width') == 'max-content' and d.get('max-width') != '100%' \
                    and not (media is None and self._phone_overrides(sel, 'width')):
                bad.append(sel)
        assert not bad, 'width: max-content with no max-width: 100%:\n' + '\n'.join(bad)

    def test_wide_tables_have_a_phone_layout(self):
        # A table of four or more columns does not fit 328px of text; it needs
        # its own phone rules (the readings table stacks its last two columns).
        bad = []
        for m in re.finditer(r'<table([^>]*)>(.*?)</table>', self.html, re.S):
            cols = len(re.findall(r'<th\b', m.group(2)))
            if cols >= 4:
                cls = re.search(r'class="([^"]+)"', m.group(1))
                if not cls or not any(k.startswith('.' + cls.group(1).split()[0]) for k in self.phone):
                    bad.append(m.group(0)[:80])
        assert not bad, 'wide tables with no phone rules:\n' + '\n'.join(bad)


# ── The real measurement, in a browser ─────────────────────────────────────
SCREENS = [('drive', None), ('map', None), ('music', None), ('truck', 'truck'),
           ('truck', 'trip'), ('truck', 'build'), ('truck', 'cams'),
           ('truck', 'launch'), ('truck', 'show'), ('truck', 'system')]

MEASURE = """() => {
  const vw = document.documentElement.clientWidth, bad = [];
  const page = document.documentElement.scrollWidth;
  if (page > vw + 1) bad.push(`page is ${page}px wide`);
  for (const s of document.querySelectorAll('.screen:not([hidden])'))
    if (s.scrollWidth > s.clientWidth + 1) bad.push(`#${s.id} content is ${s.scrollWidth}px in ${s.clientWidth}px`);
  for (const el of document.querySelectorAll('body *')) {
    if (el.closest('[hidden]')) continue;
    const r = el.getBoundingClientRect();
    if (!r.width || !r.height) continue;
    if (r.right > vw + 1 || r.left < -1) {
      const name = el.id ? '#' + el.id : el.tagName.toLowerCase() + (el.className ? '.' + String(el.className).split(' ')[0] : '');
      bad.push(`${name} spans ${Math.round(r.left)} to ${Math.round(r.right)}`);
    }
  }
  return bad.slice(0, 12);
}"""


@pytest.fixture(scope='module')
def served():
    pw = pytest.importorskip('playwright.sync_api')
    from werkzeug.serving import make_server
    srv = make_server('127.0.0.1', 0, archer.display_app, threaded=True)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        with pw.sync_playwright() as p:
            try:
                browser = p.chromium.launch()
            except Exception as e:  # no browser installed here
                pytest.skip(f'no Chromium for playwright: {e}')
            yield browser, f'http://127.0.0.1:{srv.server_port}'
            browser.close()
    finally:
        srv.shutdown()


@pytest.mark.parametrize('w,h', [(PHONE_W, 740), (HEAD_W, 600)])
class TestNoSidewaysScrollInBrowser:
    def test_every_screen_fits(self, served, w, h):
        browser, base = served
        archer.truck_state['speed'] = 0   # parked, so Map and Truck are open
        ctx = browser.new_context(viewport={'width': w, 'height': h})
        ctx.add_cookies([{'name': 'archer_auth', 'value': _make_cookie(1), 'url': base}])
        page = ctx.new_page()
        page.goto(base + '/tier1')
        page.wait_for_timeout(2500)       # first /display_data polls
        problems = []
        for screen, sub in SCREENS:
            page.click(f'.nav button[data-screen="{screen}"]')
            if sub:
                page.click(f'#subnav button[data-sub="{sub}"]')
            page.wait_for_timeout(300)
            for p in page.evaluate(MEASURE):
                problems.append(f'{w}x{h} {sub or screen}: {p}')
        ctx.close()
        assert not problems, '\n'.join(problems)


def test_truck_pills_fit_two_rows_on_a_phone():
    """Lays out the phone's Truck pills by measuring each label in the page's own Inter font.

    Needs fontTools and brotli to read the woff2 file; skipped without them.
    """
    pytest.importorskip('brotli')
    tt = pytest.importorskip('fontTools.ttLib')
    from fontTools.varLib import instancer
    html, css = _css()
    labels = re.findall(r'<button type="button" data-sub="\w+">([^<]+)</button>', html)
    assert len(labels) == 7
    phone_btn = phone_nav = None
    for media, sel, body in _blocks(css):
        if _is_phone(media) and sel == '.subnav button':
            phone_btn = _decls(body)
        if _is_phone(media) and sel == '.subnav':
            phone_nav = _decls(body)
    side = int(re.search(r'0 (\d+)px', phone_btn['padding']).group(1))
    gap = int(phone_nav['gap'].rstrip('px'))
    font = instancer.instantiateVariableFont(tt.TTFont('static/fonts/inter-latin-var.woff2'), {'wght': 600})
    cmap, hmtx, upm = font.getBestCmap(), font['hmtx'], font['head'].unitsPerEm
    width = lambda t: sum(hmtx[cmap[ord(c)]][0] for c in t) * 16 / upm + 2 * side
    room = PHONE_W - 2 * PHONE_PAD - 2 * 4      # main padding, then the pill bar's own 4px
    rows, used = 1, None
    for label in labels:                        # every label measured at the pressed weight, the widest
        w = width(label)
        if used is None:
            used = w
        elif used + gap + w <= room:
            used += gap + w
        else:
            rows, used = rows + 1, w
    assert rows <= 2, f'{rows} rows of Truck pills at {PHONE_W}px'


def test_warm_up_label_has_no_target_temperature():
    """The truck reports only the current temperature, so the page never claims a warm-up target."""
    html = open(PAGE, encoding='utf-8').read()
    assert not re.search(r'Warming up to', html)
    assert html.count("word: 'Warming up'") == 3      # coolant, trans temp, oil temp
