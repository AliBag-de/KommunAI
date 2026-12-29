import json
import sys
import threading
import time
import unittest
from unittest.mock import patch

from kommunai import providers
from kommunai.providers import Providers, limits_for


def names(info):
    return [item["name"] for item in info["models"]]


class Parse(unittest.TestCase):
    def test_claude(self):
        start = {"response": {"models": [
            {"value": "default", "resolvedModel": "claude-a", "displayName": "Default"},
            {"value": "opus", "resolvedModel": "claude-a", "displayName": "A 1"},
            {"value": "claude-b", "displayName": "B"},
        ]}}
        usage = {"response": {"rate_limits": {
            "five_hour": {"utilization": 11.6, "resets_at": "2026-12-29T13:20:00+02:00"},
            "seven_day": {"utilization": 0, "resets_at": None}, "seven_day_opus": {"utilization": 40, "resets_at": None},
            "seven_day_sonnet": None}}}
        info = providers.parse_claude(start, usage)
        self.assertEqual([(item["name"], item["label"]) for item in info["models"]], [("claude-a", "A 1"), ("claude-b", "B")])
        self.assertEqual(info["usage"][0], {
            "window_minutes": 300, "used_percent": 12, "resets_at": "2026-12-29T11:20:00Z", "covers": None})
        self.assertEqual([item["used_percent"] for item in limits_for("claude-opus-5-6", info["usage"])], [12, 0, 40])
        self.assertEqual([item["used_percent"] for item in limits_for("claude-haiku", info["usage"])], [12, 0])
        self.assertIsNone(providers.parse_claude(start, {"response": {"rate_limits": None}})["usage"])

    def test_codex(self):
        models = {"result": {"data": [{"id": "g-1", "displayName": "G"}, {"id": "secret", "hidden": True}]}}
        rates = {"result": {"rateLimits": {
            "primary": {"usedPercent": 19, "windowDurationMins": 300, "resetsAt": 1798543847}, "secondary": None}}}
        info = providers.parse_codex(models, rates)
        self.assertEqual(names(info), ["g-1"])
        self.assertEqual(info["usage"], [
            {"window_minutes": 300, "used_percent": 19, "resets_at": "2026-12-29T11:30:47Z", "covers": None}])

    def test_agy(self):
        usage = {"command": {"data": {"groups": [
            {"name": "Gemini Models", "description": "Models within this group: Gemini Neon, Gemini Carbon", "buckets": [
                {"window": "weekly", "remaining_fraction": 0.9, "reset_time": "2027-01-03T11:47:14Z"},
                {"window": "5h", "remaining_fraction": 0.25}, {"window": "new", "remaining_fraction": 1}]},
            {"name": "Claude and GPT models", "description": "Models within this group: Claude Opus 5.5", "buckets": [
                {"window": "5h", "remaining_fraction": 1}]}]}}}
        info = providers.parse_agy("Fetching...\nid-1\tGemini Neon (High)\nid-2\tClaude Opus 5.5 (Low)\n", json.dumps(usage))
        self.assertEqual(names(info), ["Gemini Neon (High)", "Claude Opus 5.5 (Low)"])
        self.assertEqual([(item["window_minutes"], item["used_percent"]) for item in limits_for("Gemini Neon (High)", info["usage"])],
                         [(300, 75), (10080, 10)])
        self.assertEqual([item["used_percent"] for item in limits_for("Claude Opus 5.5 (Low)", info["usage"])], [0])
        self.assertEqual(limits_for("unknown", info["usage"]), [])
        self.assertEqual(limits_for("my own", info["usage"]), [])

    def test_dsh(self):
        info = providers.parse_dsh(
            [{"name": "own:7b"}, {"name": "far:cloud", "remote_host": "x"}], [{"name": "far"}, {"name": "big:120b"}, {"name": "bad\nname"}])
        self.assertEqual([(item["name"], item["locality"]) for item in info["models"]],
                         [("own:7b", "local"), ("far:cloud", "cloud"), ("big:120b-cloud", "cloud")])
        self.assertIsNone(info["usage"])


class Converse(unittest.TestCase):
    def ask(self, code, wanted=(1, 2)):
        return providers._converse([sys.executable, "-c", code], [{"id": 1}, {"id": 2}], lambda message: message.get("id"), set(wanted))

    def test_answers_in_any_order(self):
        code = "import sys\nfor _ in range(2): sys.stdin.readline()\nprint('note\\n[]\\n{\"id\":2,\"a\":1}\\n{\"id\":1}', flush=True)\nsys.stdin.read()"
        self.assertEqual(self.ask(code), {1: {"id": 1}, 2: {"id": 2, "a": 1}})

    def test_silent_program_is_stopped(self):
        started = time.monotonic()
        with patch.object(providers, "_TIMEOUT_SEC", 1.0), self.assertRaises(TimeoutError):
            self.ask("import time; time.sleep(60)")
        with patch.object(providers, "_TIMEOUT_SEC", 1.0), self.assertRaises(TimeoutError):
            self.ask("while True: print('{}', flush=True)")
        self.assertLess(time.monotonic() - started, 20)
        with self.assertRaises((ValueError, OSError)):
            self.ask("pass")

    def test_child_that_keeps_the_output_open(self):
        code = "import subprocess, sys; subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])"
        started = time.monotonic()
        with patch.object(providers, "_TIMEOUT_SEC", 2.0), self.assertRaises((TimeoutError, OSError)):
            self.ask(code)
        providers._run([sys.executable, "-c", code])
        self.assertLess(time.monotonic() - started, 20)


def _limit_at(seconds):
    return providers._limit(300, 5, providers._utc(time.time() + seconds))


class Refresh(unittest.TestCase):
    def state(self, local=False):
        return {"project": {"require_local": local}, "agents": [
            {"agent_id": agent, "configured_model": "m"} for agent in ("claude", "codex", "dsh", "gemini")]}

    def settled(self, shown, local=False):
        deadline = time.monotonic() + 10
        while True:
            state = self.state(local)
            shown.add_to(state)
            if not shown._running or time.monotonic() > deadline:
                state = self.state(local)
                shown.add_to(state)
                return {agent["agent_id"]: agent for agent in state["agents"]}
            time.sleep(0.02)

    def test_background_refresh(self):
        release, calls = threading.Event(), []
        good = providers._info(
            [providers._model("m"), providers._model("own", locality="local")], [providers._limit(300, 5, None)])

        def slow(local_only):
            calls.append(local_only())
            release.wait(10)
            return good

        def broken(_):
            raise KeyError("changed")

        shown = Providers({"claude": slow, "codex": broken, "dsh": lambda _: providers._info([], None)})
        first = self.state()
        shown.add_to(first)
        shown.add_to(self.state())
        self.assertEqual([agent["usage_state"] for agent in first["agents"]][0::3], ["loading", "not_offered"])
        release.set()
        agents = self.settled(shown)
        self.assertEqual(calls, [False])
        self.assertEqual({name: agent["usage_state"] for name, agent in agents.items()},
                         {"claude": "ok", "codex": "failed", "dsh": "not_offered", "gemini": "not_offered"})
        self.assertEqual(agents["claude"]["usage"], [{"window_minutes": 300, "used_percent": 5, "resets_at": None}])
        self.assertEqual(len(agents["claude"]["models"]), 2)
        local = self.settled(shown, True)
        self.assertEqual(calls, [False])
        self.assertEqual([item["name"] for item in local["claude"]["models"]], ["own"])
        self.assertEqual((local["claude"]["usage"], local["claude"]["usage_state"]), (None, "local_only"))

    def test_local_only_reaches_a_running_round(self):
        started, release, calls = threading.Event(), threading.Event(), []

        def slow(_):
            started.set()
            release.wait(10)
            return providers._info([], None)

        def note(name):
            return lambda local_only: calls.append((name, local_only())) or providers._info([], None)

        shown = Providers({"claude": slow, "codex": slow, "agy": note("agy"), "dsh": note("dsh")})
        shown.add_to(self.state())
        started.wait(10)
        shown.add_to(self.state(True))
        release.set()
        self.settled(shown, True)
        self.assertEqual(calls, [("dsh", True)])
        self.settled(shown)
        self.assertEqual(calls[1:], [("agy", False), ("dsh", False)])

    def test_rule_during_the_last_query_leads_to_a_new_round(self):
        started, release, calls = threading.Event(), threading.Event(), []

        def last(local_only):
            started.set()
            release.wait(10)
            calls.append(local_only())
            return providers._info([], None)

        shown = Providers({"dsh": last})
        shown.add_to(self.state())
        started.wait(10)
        shown.add_to(self.state(True))
        release.set()
        self.settled(shown, True)
        self.settled(shown)
        self.settled(shown)
        self.assertEqual(calls, [True, False])

    def test_rule_on_and_off_during_one_round(self):
        started, release, calls = threading.Event(), threading.Event(), []

        def slow(_):
            started.set()
            release.wait(10)
            calls.append(1)
            return providers._info([], None)

        shown = Providers({"claude": slow})
        shown.add_to(self.state())
        started.wait(10)
        shown.add_to(self.state(True))
        shown.add_to(self.state())
        release.set()
        self.settled(shown)
        self.settled(shown)
        self.settled(shown)
        self.assertEqual(len(calls), 2)

    def test_figures_that_are_over_are_hidden(self):
        now = [_limit_at(-60), _limit_at(600)]
        shown = Providers({"claude": lambda _: providers._info([], now)})
        agent = self.settled(shown)["claude"]
        self.assertEqual([item["resets_at"] for item in agent["usage"]], [now[1]["resets_at"]])
        shown._known["claude"]["at"] -= 700
        state = self.state()
        shown.add_to(state)
        self.assertEqual((state["agents"][0]["usage"], state["agents"][0]["usage_state"]), (None, "loading"))

    def test_old_usage_is_not_shown_after_a_failure(self):
        answers = iter([providers._info([providers._model("m")], [providers._limit(300, 5, None)])])
        shown = Providers({"claude": lambda _: next(answers)}, max_age_sec=0.0)
        shown._refresh(False)
        while shown._running:
            time.sleep(0.01)
        shown._refresh(False)
        while shown._running:
            time.sleep(0.01)
        shown._max_age = 60.0
        state = self.state()
        shown.add_to(state)
        self.assertEqual((state["agents"][0]["usage"], state["agents"][0]["usage_state"]), (None, "failed"))
        self.assertEqual(len(state["agents"][0]["models"]), 1)

    def test_local_project_does_not_ask_the_internet(self):
        with patch.object(providers.urllib.request, "urlopen") as urlopen:
            urlopen.return_value.__enter__.return_value.read.return_value = b'{"models": [{"name": "own"}]}'
            # The rule is switched on while the local list is being read.
            self.assertEqual(names(providers.ask_dsh(lambda: urlopen.called)), ["own"])
            self.assertEqual([call.args[0].full_url for call in urlopen.call_args_list], [providers._OLLAMA_LOCAL])
            providers.ask_dsh()
        self.assertEqual(urlopen.call_args.args[0].full_url, providers._OLLAMA_CLOUD)


if __name__ == "__main__":
    unittest.main()
