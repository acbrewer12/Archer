"""Lets the owner's questions use MCP servers (Model Context Protocol), such as School Tracker's.

Servers are listed in /etc/archer/mcp.json (or ARCHER_MCP_CONFIG), in the format other AI apps
use, plus "keywords": a question goes to a server only if it has one of them, so truck questions
stay fast and don't use up the AI providers' free limits. No file means this does nothing.

Answers can be private, so only voice_command_endpoint() calls this, for Tier 1, and it keeps
them out of display_data and the audio stream, which other tiers and the fan page can read.
ask_archer() must never call it: the fan page uses ask_archer().
"""
import asyncio
import contextlib
import json
import os
import re
import threading
import time
import urllib.request
from datetime import datetime

CONFIG_PATH = '/etc/archer/mcp.json'
MAX_ROUNDS = 5
CONFIRM_SECONDS = 60
_YES = {'yes', 'yeah', 'yep', 'confirm', 'do it', 'yes do it', 'go ahead'}
_USER_AGENT = 'Archer/1.0'  # Groq's Cloudflare blocks Python-urllib's default

# Providers that take OpenAI-style tools: (env var, URL, model, extra fields).
_PROVIDERS = (
    ('GROQ_API_KEY', 'https://api.groq.com/openai/v1/chat/completions', 'openai/gpt-oss-120b', {'reasoning_effort': 'low'}),
    ('GEMINI_API_KEY', 'https://generativelanguage.googleapis.com/v1beta/openai/chat/completions', 'gemini-2.5-flash-lite', {}),
)

_lock = threading.Lock()
_pending = None  # a deletion waiting for the owner's yes: (server name, tool, arguments, time)


def _servers():
    path = os.environ.get('ARCHER_MCP_CONFIG', CONFIG_PATH)
    try:
        with open(path) as f:
            return json.load(f).get('mcpServers', {})
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        print(f'[MCP] Could not read {path}: {e}')
        return {}


def _matching(question):
    words = f" {re.sub(r'[^a-z0-9]+', ' ', question.lower())} "
    return {name: s for name, s in _servers().items()
            if not s.get('keywords') or any(f' {k.lower()} ' in words for k in s['keywords'])}


def _client(server):
    from mcp import Client, StdioServerParameters
    return Client(StdioServerParameters(command=server['command'], args=server.get('args', []), env=server.get('env')),
                  read_timeout_seconds=20)


def _chat(messages, tools):
    """One model turn, from the first provider that answers."""
    for env, url, model, extra in _PROVIDERS:
        key = os.environ.get(env, '')
        if not key:
            continue
        try:
            body = {'model': model, 'messages': messages, 'tools': tools, 'max_tokens': 1000, 'temperature': 0.2, **extra}
            req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={
                'Authorization': f'Bearer {key}', 'Content-Type': 'application/json', 'User-Agent': _USER_AGENT})
            with urllib.request.urlopen(req, timeout=20) as resp:
                return json.loads(resp.read())['choices'][0]['message']
        except Exception as e:
            print(f'[MCP] {model} failed: {e}')
    raise RuntimeError('no AI provider answered')


def _text(result):
    return '\n'.join(c.text for c in result.content if c.type == 'text')


async def _ask(question, servers):
    global _pending
    async with contextlib.AsyncExitStack() as stack:
        tools, owners = [], {}
        for name, server in servers.items():
            client = await stack.enter_async_context(_client(server))
            for tool in (await client.list_tools()).tools:
                destructive = bool(tool.annotations and tool.annotations.destructive_hint)
                owners[tool.name] = (name, client, destructive)
                tools.append({'type': 'function', 'function': {
                    'name': tool.name, 'description': tool.description or '', 'parameters': tool.input_schema}})
        messages = [
            {'role': 'system', 'content':
                "You are Archer, Ayden's assistant. Answer from the tools, never from guesses. Look things up before "
                'you change them. Your reply is read aloud: plain words, no markdown or ids, at most 4 short sentences. '
                f"It is {datetime.now().strftime('%A, %Y-%m-%d %H:%M')}."},
            {'role': 'user', 'content': question},
        ]
        for _ in range(MAX_ROUNDS):
            reply = await asyncio.to_thread(_chat, messages, tools)
            calls = reply.get('tool_calls')
            if not calls:
                return (reply.get('content') or '').strip()
            messages.append({'role': 'assistant', 'content': reply.get('content') or '', 'tool_calls': calls})
            for call in calls:
                tool = call['function']['name']
                try:
                    args = json.loads(call['function']['arguments'] or '{}')
                    name, client, destructive = owners[tool]
                except (ValueError, KeyError):
                    text = 'No such tool, or the arguments were not valid JSON.'
                else:
                    if destructive:
                        with _lock:
                            _pending = (name, tool, args, time.monotonic())
                        what = await asyncio.to_thread(_describe, messages, tool, args)
                        return f'{what} Say yes to confirm.'
                    text = _text(await client.call_tool(tool, args))
                messages.append({'role': 'tool', 'tool_call_id': call['id'], 'name': tool, 'content': text})
        return "That took too many steps. Try asking for one thing at a time."


def _describe(messages, tool, args):
    """What a deletion would remove, from what the model already looked up, not from its own words."""
    wanted = {str(v) for v in args.values()}
    for m in reversed(messages):
        if m['role'] != 'tool':
            continue
        try:
            found = _find(json.loads(m['content']), wanted)
        except ValueError:
            continue
        if found:
            label = found.get('title') or found.get('name') or found.get('class')
            when = found.get('due') or found.get('date')
            return f"This will {tool.replace('_', ' ')}: {label}{f', {when}' if when else ''}."
    return f"This will {tool.replace('_', ' ')}: {', '.join(sorted(wanted))}."


def _find(data, ids):
    if isinstance(data, dict):
        if data.get('id') in ids:
            return data
        data = list(data.values())
    if isinstance(data, list):
        for item in data:
            if found := _find(item, ids):
                return found
    return None


async def _call(server, tool, args):
    async with _client(server) as client:
        result = await client.call_tool(tool, args)
        return _text(result) if result.is_error else 'Done.'


def confirm(command):
    """Runs the waiting deletion if this is a yes. Anything else cancels it. None = not for us."""
    global _pending
    with _lock:
        waiting, _pending = _pending, None
    if not waiting or time.monotonic() - waiting[3] > CONFIRM_SECONDS:
        return None
    if re.sub(r'[^a-z ]', '', command.lower()).strip() not in _YES:
        return None
    name, tool, args, _ = waiting
    server = _servers().get(name)
    return _run(_call(server, tool, args)) if server else None


def ask(question):
    """Answers from the matching MCP servers, or None when no server is for this question."""
    servers = _matching(question)
    return _run(_ask(question, servers)) if servers else None


def _run(work):
    try:
        return asyncio.run(work)
    except Exception as e:
        print(f'[MCP] {type(e).__name__}: {e}')
        return "I couldn't reach that right now. Try again in a minute."
