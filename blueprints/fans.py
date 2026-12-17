"""
blueprints/fans.py — Fan page, public register, and fans/ask routes.
All routes here are public (no tier auth required).
"""
import os
import json
import threading as _threading

from flask import Blueprint, jsonify, Response, request

from archer_state import _limiter, decode_auth_jwt

bp = Blueprint('fans', __name__)

_fan_reactions = 0
_fan_reactions_lock = _threading.Lock()
_fan_questions_total = 0
_fan_questions_lock = _threading.Lock()


@bp.route('/fans')
@bp.route('/fan')
def fan_page():
    """Public fan page — injects auth context so JS knows if user is signed in."""
    user_info = None
    cookie_val = request.cookies.get('archer_auth', '')
    if cookie_val:
        try:
            payload = decode_auth_jwt(cookie_val)
            user_info = {'tier': int(payload['tier']), 'name': payload.get('name', '')}
        except ValueError:
            pass
    user_json = json.dumps(user_info) if user_info else 'null'
    if os.path.exists('archer_fan.html'):
        with open('archer_fan.html', 'r', encoding='utf-8') as f:
            html = f.read()
        html = html.replace('</head>', f'<script>window.ARCHER_USER={user_json};</script></head>', 1)
        return Response(html, mimetype='text/html')
    return Response(
        '<html><body style="background:#000;color:#cc0000;font-family:monospace;text-align:center;padding:40px">ARCHER FAN PAGE</body></html>',
        mimetype='text/html',
    )


@bp.route('/register')
def register_page():
    """Registration / sign-in page — linked from fan page."""
    from archer import get_client_mac, registration_page as _reg_page
    mac = get_client_mac(request)
    return _reg_page(mac)


@bp.route('/fans/ask', methods=['POST'])
@_limiter.limit('10 per minute; 60 per hour')
def fans_ask():
    """Public read-only fan Q&A — no commands executed, no TTS, no auth required."""
    global _fan_questions_total
    try:
        data = request.get_json() or {}
        question = (data.get('question') or data.get('command') or '').strip()
        if not question:
            return jsonify({'response': 'Ask me something about Archer!'})
        # Public page: answer from the build sheet only, never the live
        # truck context (location, road, speed, driver) that ask_archer uses.
        from archer import ask_archer_public
        with _fan_questions_lock:
            _fan_questions_total += 1
        response = ask_archer_public(question[:300])
        return jsonify({'response': response or "I'm not sure about that one."})
    except Exception:
        return jsonify({'response': 'Give me a second.'})


@bp.route('/fans/data')
@_limiter.limit('30 per minute')
def fans_data():
    """Public build progress and recent drag runs for the fan page.
    Part names and status only, and each run's time, speed and date: no costs,
    notes, location or live readings. /display_data needs sign-in, so fans
    who aren't signed in never saw the build before this."""
    from archer import fan_build_sheet
    sheet = fan_build_sheet()
    return jsonify({
        'build_parts': sheet['parts'], 'drag_recent_runs': sheet['recent_runs'],
        'sheet': {k: sheet[k] for k in ('vehicle', 'phase', 'engine', 'fuel', 'hp_estimate')},
    })


@bp.route('/fans/react', methods=['POST'])
@_limiter.limit('20 per minute')
def fans_react():
    """Increment the global fan reaction counter. Returns updated total."""
    global _fan_reactions
    with _fan_reactions_lock:
        _fan_reactions += 1
        total = _fan_reactions
    return jsonify({'reactions': total})


@bp.route('/fans/stats')
@_limiter.limit('60 per minute')
def fans_stats():
    """Public endpoint returning fan engagement totals for Tier 1 FAN HEAT display."""
    return jsonify({'reactions': _fan_reactions, 'questions_total': _fan_questions_total})
