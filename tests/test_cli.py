import json

import pytest
from click.testing import CliRunner

from jarvis.cli import cli


@pytest.fixture
def runner():
    return CliRunner()


@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_DB_PATH", str(tmp_path / "jarvis-test.db"))
    yield


class TestRouteCommand:
    def test_route_dry_run_json_defaults_to_friday_with_no_keyword_hits(self, runner, monkeypatch):
        # Forces the v1 keyword-only path regardless of whether this machine
        # happens to have a real Ollama server running with a pulled model
        # (Phase 5) -- this test is specifically about the keyword
        # classifier's own default-agent fallback, not about whichever
        # classifier is actually active in the environment the tests run in.
        monkeypatch.setenv("JARVIS_DISABLE_LOCAL_CLASSIFIER", "1")
        result = runner.invoke(cli, ["route", "explain hash maps to me", "--json"])
        assert result.exit_code == 0, result.output
        payload = json.loads(result.output)
        assert payload["agent"] == "friday"  # no keyword hits -> classifier default

    def test_route_alfred_keyword_dry_run(self, runner):
        result = runner.invoke(cli, ["route", "give me a hint for this leetcode problem", "--json"])
        assert result.exit_code == 0, result.output
        payload = json.loads(result.output)
        assert payload["agent"] == "alfred"
        assert payload["tier"] == "personal-token"
        assert payload["allowed"] is True

    def test_route_agent_override(self, runner):
        result = runner.invoke(cli, ["route", "anything", "--agent", "ultron", "--json"])
        payload = json.loads(result.output)
        assert payload["agent"] == "ultron"
        assert payload["tier"] == "private"

    def test_route_unknown_agent_errors(self, runner):
        result = runner.invoke(cli, ["route", "anything", "--agent", "nonexistent"])
        assert result.exit_code == 2

    def test_route_private_override_to_friday_refused(self, runner):
        result = runner.invoke(
            cli, ["route", "anything", "--agent", "friday", "--tier", "private", "--json"]
        )
        payload = json.loads(result.output)
        assert payload["allowed"] is False
        assert result.exit_code == 3

    def test_route_plain_text_output(self, runner):
        result = runner.invoke(cli, ["route", "capture this note"])
        assert result.exit_code == 0, result.output
        assert "agent:" in result.output
        assert "tier:" in result.output


class TestHealthFlag:
    def test_jarvis_health_flag_prints_json(self, runner):
        result = runner.invoke(cli, ["--health"])
        payload = json.loads(result.output)
        assert "context_store" in payload
        assert "agent_registry" in payload
        assert result.exit_code in (0, 1)


class TestHealthCommand:
    def test_health_command_runs_and_prints_json(self, runner):
        # This calls out to real subprocess health checks for each sibling
        # agent, which may or may not be installed on the test machine —
        # we only assert the shape and that it doesn't crash.
        result = runner.invoke(cli, ["health"])
        payload = json.loads(result.output)
        assert "jarvis" in payload
        assert "agents" in payload
        assert set(payload["agents"]) == {"friday", "ultron", "alfred", "tars", "vision"}


class TestAskCommand:
    def test_ask_unknown_agent_override_errors(self, runner):
        result = runner.invoke(cli, ["ask", "hello", "--agent", "nonexistent"])
        assert result.exit_code == 2

    def test_ask_ultron_without_project_path_fails_clearly(self, runner):
        result = runner.invoke(cli, ["ask", "hello", "--agent", "ultron"])
        assert result.exit_code == 2
        assert "ultron-project" in result.output or "project path" in result.output

    def test_ask_private_override_to_friday_refused_before_dispatch(self, runner):
        result = runner.invoke(
            cli, ["ask", "hello", "--agent", "friday", "--tier", "private"]
        )
        assert result.exit_code == 3
        assert "refused" in result.output

    def test_ask_agent_without_default_tool_and_no_explicit_tool_errors(self, runner):
        # tars has no default_tool; without --tool this must fail cleanly,
        # not crash trying to guess an argument.
        result = runner.invoke(cli, ["ask", "hello", "--agent", "tars"])
        assert result.exit_code == 2
        assert "default_tool" in result.output or "--tool" in result.output


class TestAskToolArgs:
    """Issue #1 (reported by @mattabate): --tool-arg must add to the request
    text, not replace it."""

    @pytest.fixture
    def sent(self, monkeypatch):
        from types import SimpleNamespace
        from jarvis import cli as cli_mod

        calls = []

        async def fake_call_tool(agent, tool, arguments, project_path=None):
            calls.append((tool, arguments))
            return SimpleNamespace(text="ok", is_error=False)

        monkeypatch.setenv("JARVIS_DISABLE_LOCAL_CLASSIFIER", "1")
        monkeypatch.setattr(cli_mod, "call_tool", fake_call_tool)
        return calls

    def test_tool_arg_augments_the_request_text(self, runner, sent):
        result = runner.invoke(cli, ["ask", "find foo", "--agent", "friday", "--tool-arg", "limit=5"])
        assert result.exit_code == 0, result.output
        assert sent == [("ask_knowledge_base", {"question": "find foo", "limit": "5"})]

    def test_no_tool_arg_still_sends_the_text(self, runner, sent):
        runner.invoke(cli, ["ask", "find foo", "--agent", "friday"])
        assert sent == [("ask_knowledge_base", {"question": "find foo"})]

    def test_explicit_tool_arg_wins_on_the_same_key(self, runner, sent):
        runner.invoke(cli, ["ask", "find foo", "--agent", "friday", "--tool-arg", "question=override"])
        assert sent == [("ask_knowledge_base", {"question": "override"})]

    def test_text_not_injected_into_a_non_default_tool(self, runner, sent):
        runner.invoke(cli, ["ask", "find foo", "--agent", "friday", "--tool", "search_notes", "--tool-arg", "query=redis"])
        assert sent == [("search_notes", {"query": "redis"})]

    def test_malformed_tool_arg_still_rejected(self, runner, sent):
        result = runner.invoke(cli, ["ask", "find foo", "--agent", "friday", "--tool-arg", "limit"])
        assert result.exit_code == 2 and sent == []


class TestDailyCommand:
    def test_daily_runs_and_prints_json(self, runner):
        result = runner.invoke(cli, ["daily"])
        payload = json.loads(result.output)
        assert "jarvis" in payload
        assert "health" in payload
        assert "friday_daily_briefing" in payload
