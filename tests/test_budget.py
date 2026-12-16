"""The per-session ceiling: what it counts, when it refuses and what it says.

``provider.budget_tokens_per_session`` and ``provider.budget_requests_per_session`` are
a hard stop only if a spent cap really refuses the next ask, in the middle of a tool
loop as well, with the numbers in the sentence. These tests drive the real pipeline with
a scripted provider, so the counter is the one the window and the CLI use.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from coachhud import doctor
from coachhud.capture import FakeGrabber
from coachhud.config import Config
from coachhud.delivery import DeliveryRouter
from coachhud.pipeline import Pipeline, PipelineBudgetSpent
from coachhud.providers import Completion, ToolCall, Usage
from coachhud.providers.budget import SessionBudget, Spend


class ScriptedProvider:
    """Answers with a fixed usage, and asks for a search while the script says so."""

    id = "scripted"
    model = "scripted-1"
    text_only = False

    def __init__(self, usage: Usage | None = None, queries: tuple[str, ...] = ()) -> None:
        self.usage = usage if usage is not None else Usage(10, 5)
        self.queries = list(queries)
        self.calls = 0

    def describe(self) -> dict:
        return {"id": self.id, "model": self.model}

    def complete(self, messages, images=None, tools=None, params=None) -> Completion:
        self.calls += 1
        if tools and self.queries:
            query = self.queries.pop(0)
            return Completion(
                text="",
                tool_calls=(
                    ToolCall(
                        id=f"call-{self.calls}", name="web_search", arguments={"query": query}
                    ),
                ),
                usage=self.usage,
                model=self.model,
            )
        return Completion(text=f"Answer {self.calls}.", usage=self.usage, model=self.model)


class FakeSearch:
    """A search service that always finds one hit."""

    def __init__(self) -> None:
        from coachhud.search.chain import ProviderSlot

        self.slots = [ProviderSlot("fake", object(), "")]

    def search(self, query, **_kwargs):
        from coachhud.search import Hit, SearchBundle

        return SearchBundle(
            query=query, hits=(Hit("A", "https://example.com/a", "alpha"),), provider="fake"
        )


def make_config(tmp_path: Path) -> Config:
    config = Config.defaults()
    config.set("capture.backend", "fake")
    config.set("pipeline.history_turns", 0)
    config.set("pipeline.log_requests", False)
    config.require_valid()
    return config


def make_pipeline(tmp_path: Path, config: Config, provider: ScriptedProvider, **kwargs) -> Pipeline:
    router = DeliveryRouter(config, channels={}, attached=lambda: True)
    return Pipeline(
        config,
        provider=provider,
        grabber=FakeGrabber(320, 180),
        router=router,
        **kwargs,
    )


# -- the counters -------------------------------------------------------------


def test_a_completed_request_adds_its_usage_to_the_session() -> None:
    budget = SessionBudget(tokens_cap=0)
    budget.record("openai", Usage(120, 30))
    budget.record("openai", Usage(10, 5))

    spent = budget.for_provider("openai")

    assert (spent.tokens, spent.requests) == (165, 2)


def test_the_counters_are_kept_per_provider() -> None:
    budget = SessionBudget(tokens_cap=500)
    budget.record("openai", Usage(900, 0))

    assert budget.for_provider("anthropic") == Spend()
    budget.check("anthropic")
    with pytest.raises(Exception, match="openai"):
        budget.check("openai")


def test_a_new_cap_applies_without_losing_what_the_session_spent() -> None:
    budget = SessionBudget.from_config(Config.defaults())
    budget.record("echo", Usage(5000, 0))

    raised = Config.defaults()
    raised.set("provider.budget_tokens_per_session", 50_000)
    budget.apply(raised)

    assert budget.tokens_cap == 50_000
    assert budget.for_provider("echo").tokens == 5000


# -- the pipeline -------------------------------------------------------------


def test_the_status_line_reports_the_spend_against_the_cap(tmp_path) -> None:
    config = make_config(tmp_path)
    config.set("provider.budget_tokens_per_session", 2000)
    provider = ScriptedProvider(Usage(40, 10))

    outcome = make_pipeline(tmp_path, config, provider).ask("what now", include_frame=False)

    assert "session: 50/2,000 tokens" in outcome.describe()
    assert "1/unlimited requests" in outcome.describe()


def test_a_spent_token_cap_refuses_the_next_ask_and_names_the_numbers(tmp_path) -> None:
    config = make_config(tmp_path)
    config.set("provider.budget_tokens_per_session", 20)
    provider = ScriptedProvider(Usage(10, 5))
    pipeline = make_pipeline(tmp_path, config, provider)

    pipeline.ask("first", include_frame=False)  # 15 tokens: under the cap
    pipeline.ask("second", include_frame=False)  # 30 tokens: the cap is passed
    with pytest.raises(PipelineBudgetSpent) as raised:
        pipeline.ask("third", include_frame=False)

    message = str(raised.value)
    assert "30/20 tokens" in message  # spent against the cap, the numbers the user needs
    assert "provider.budget_tokens_per_session" in message
    assert "restart the app" in message
    assert provider.calls == 2  # never a third request, never a silent overrun


def test_zero_is_unlimited_for_both_caps(tmp_path) -> None:
    config = make_config(tmp_path)
    config.set("provider.budget_tokens_per_session", 0)
    config.set("provider.budget_requests_per_session", 0)
    pipeline = make_pipeline(tmp_path, config, ScriptedProvider(Usage(9000, 1000)))

    for _ in range(3):
        pipeline.ask("again", include_frame=False)

    assert pipeline.budget.for_provider("echo").requests == 3


def test_the_request_cap_stops_a_tool_loop_instead_of_overrunning(tmp_path) -> None:
    config = make_config(tmp_path)
    config.set("provider.budget_requests_per_session", 1)
    provider = ScriptedProvider(Usage(10, 5), queries=("first",))
    pipeline = make_pipeline(tmp_path, config, provider, search_service=FakeSearch())

    with pytest.raises(PipelineBudgetSpent, match="1/1 requests"):
        pipeline.ask("search something", include_frame=False)

    # One request left the machine: the round the model asked for was never sent.
    assert provider.calls == 1


def test_raising_the_cap_in_the_saved_configuration_lets_the_session_continue(tmp_path) -> None:
    config = make_config(tmp_path)
    config.set("provider.budget_requests_per_session", 1)
    provider = ScriptedProvider()
    pipeline = make_pipeline(tmp_path, config, provider)
    pipeline.ask("first", include_frame=False)

    config.set("provider.budget_requests_per_session", 5)
    pipeline.ask("second", include_frame=False)

    assert provider.calls == 2


# -- the doctor ---------------------------------------------------------------


def test_the_doctor_reports_the_ceiling(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(doctor, "config_dir", lambda: tmp_path / "cfg")
    monkeypatch.setattr(doctor, "data_dir", lambda: tmp_path / "data")
    config = Config.defaults()
    config.set("provider.budget_requests_per_session", 50)
    output: list[str] = []

    doctor.run(config, stream=output.append)

    line = next(item for item in output if " budget:" in item)
    assert line.startswith("PASS")
    assert "200,000 tokens" in line
    assert "50 requests" in line
    assert "reset when the app starts" in line
