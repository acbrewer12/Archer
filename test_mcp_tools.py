"""MCP tools for the owner. The server is a real MCP server in memory; only the AI model is faked."""
import json
from unittest.mock import patch

import pytest

pytest.importorskip('mcp')
from mcp import Client
from mcp.server import MCPServer
from mcp.types import ToolAnnotations

from test_archer import _authed_client  # first: it sets the test environment archer needs
import archer
import mcp_tools

deleted = []
server = MCPServer('school')


@server.tool()
def list_assignments() -> str:
    """Assignments."""
    return json.dumps({'assignments': [{'id': 'a1', 'title': 'Essay', 'due': '2026-10-15'}]})


@server.tool(annotations=ToolAnnotations(destructive_hint=True))
def delete_assignment(id: str) -> str:
    """Deletes one."""
    deleted.append(id)
    return 'ok'


def calls(name, args):
    return {'content': None, 'tool_calls': [{'id': 'c1', 'type': 'function', 'function': {'name': name, 'arguments': json.dumps(args)}}]}


@pytest.fixture(autouse=True)
def setup(tmp_path, monkeypatch):
    config = tmp_path / 'mcp.json'
    config.write_text(json.dumps({'mcpServers': {'school': {'command': 'x', 'keywords': ['due', 'delete']}}}))
    monkeypatch.setenv('ARCHER_MCP_CONFIG', str(config))
    monkeypatch.setattr(mcp_tools, '_client', lambda _s: Client(server))
    monkeypatch.setattr(mcp_tools, '_pending', None)
    deleted.clear()
    archer.display_app.testing = True


def model(*replies):
    return patch.object(mcp_tools, '_chat', side_effect=list(replies))


def say(command, tier=1):
    with patch('archer._check_driving_rate', return_value=True), patch('archer.speak') as speak, \
         patch('archer.ask_archer', return_value='truck answer') as ask:
        body = _authed_client(tier).post('/voice_command', json={'command': command}).get_json()
    return body['response'], speak, ask


def test_answers_the_owner_from_a_tool():
    with model(calls('list_assignments', {}), {'content': 'Your essay.'}) as chat:
        assert say("what's due tomorrow")[0] == 'Your essay.'
    assert 'Essay' in chat.call_args_list[1].args[0][-1]['content']


def test_answers_stay_out_of_everything_other_tiers_can_read():
    before = archer.last_archer_msg['text']
    with model({'content': 'private school answer'}):
        _, speak, _ = say("what's due tomorrow")
    speak.assert_not_called()
    assert archer.last_archer_msg['text'] == before
    assert 'private school answer' not in json.dumps(archer.get_display_data(), default=str)


@pytest.mark.parametrize('tier', [2, 3, 4])
def test_nobody_else_reaches_the_tools(tier):
    with patch.object(mcp_tools, 'ask') as ask, patch.object(mcp_tools, 'confirm') as confirm:
        say("what's due tomorrow", tier)
    ask.assert_not_called()
    confirm.assert_not_called()


def test_the_fan_page_never_reaches_the_tools():
    with patch.object(mcp_tools, 'ask') as ask, patch('urllib.request.urlopen', side_effect=OSError('offline')):
        r = _authed_client(4).post('/fans/ask', json={'question': "what's due tomorrow"})
    assert r.get_json()['response']
    ask.assert_not_called()


def test_other_questions_skip_the_tools():
    with model() as chat:
        assert say('tell me a story about engines')[0] == 'truck answer'
    chat.assert_not_called()


def test_deleting_waits_for_a_yes():
    with model(calls('list_assignments', {}), calls('delete_assignment', {'id': 'a1'})):
        assert say('delete my essay')[0] == 'This will delete assignment: Essay, 2026-10-15. Say yes to confirm.'
    assert deleted == []
    assert say('Yes.')[0] == 'Done.'
    assert deleted == ['a1']
    say('yes')
    assert deleted == ['a1']


def test_anything_but_yes_cancels():
    with model(calls('delete_assignment', {'id': 'a1'})):
        say('delete my essay')
    say('no')
    say('yes')
    assert deleted == []


def test_no_config_changes_nothing(monkeypatch):
    monkeypatch.setenv('ARCHER_MCP_CONFIG', '/nonexistent')
    assert say("what's due tomorrow")[0] == 'truck answer'


def test_a_broken_server_gives_a_plain_answer(monkeypatch):
    monkeypatch.setattr(mcp_tools, '_client', lambda _s: 1 / 0)
    assert "couldn't reach" in say("what's due tomorrow")[0]
