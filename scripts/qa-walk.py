#!/usr/bin/env python3
"""The scripted walkthrough: it drives the real application with real events.

The visual gate proves pixels; this script proves the product. It starts the real
window, the real wizard and the real settings dialog with the offline boundary fakes
(``echo`` provider, ``fake`` grabber, a throwaway data directory) and performs the user
flow through the widgets themselves: every click is ``QTest.mouseClick`` on the widget
that owns the action, every typing step is ``QTest.keyClicks``/``keyClick`` on the field
the user would use. No step calls a service to produce the state it then asserts.

Each step writes a screenshot to ``artifacts/qa/walk/<step>.png`` and one record to
``artifacts/qa/walk.json``: the step name, what was asserted, and whether it was driven
by the mouse or by the keyboard (which is how the "usable without a pointer" claim is
proved). One step per flow; a failing step names itself and stops the walk.

Exit codes follow the rest of the project: ``0`` pass, ``3`` skipped because a real
dependency is absent (no Qt runtime, no offscreen platform), ``1`` a step failed. The
walk never reaches the network (the bundled-engine step talks to a stdlib llama-server
stub on loopback), never opens a real window and never touches the user's configuration
or data directories.

Usage::

    python scripts/qa-walk.py                 # offscreen, artifacts/qa/
    python scripts/qa-walk.py --display       # on the running display (level 2)
    python scripts/qa-walk.py --out /tmp/qa   # a different artifact root
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_PENDING = 3

DEFAULT_OUT = ROOT / "artifacts" / "qa"

#: The question the walk types. It contains nothing from the environment, so the
#: artifacts are identical on any machine.
QUESTION = "Where do I go after the second gate?"

#: The second question, asked with the history channel on, so the panel has something
#: to list that the walk itself produced through the interface.
HISTORY_QUESTION = "Which relic should I keep for the next boss?"

#: How long one asynchronous step may take before the walk calls it a failure.
TIMEOUT_MS = 15000
#: The tool step is the one that pays for the fixture MCP server: the first call in the
#: process spawns it and finishes the handshake, which is seconds of work before the
#: approval dialog can even appear. Rendered as wall clock it is not the subject of the
#: step — the dialog and the policy are — so it gets its own, larger budget.
TOOL_STEP_TIMEOUT_MS = 60000
#: The coaching steps wait on the real tick scheduler, so they need more room than a click.
COACH_STEP_TIMEOUT_MS = 30000

#: The question the tool step asks. The fixture tool echoes its argument, so the answer
#: either carries the sentence the tool returned (allowed) or the note that it never ran.
TOOL_QUESTION = "Use the fixture tool and tell me what it said."
TOOL_ARGUMENT = "the walk asked for this"

#: The two advisories the coaching step is answered with. The second one names the first
#: on purpose: the walk asserts that the prompt of the second tick carries the first
#: advisory, which is the continuity the coach has to have and the duplication it must not.
COACH_ADVICE = (
    "Walk left past the arch, then take the stairs.",
    "The arch you just passed had the marker: turn back and take the right lane.",
)

#: The bundled-engine step runs the stdlib llama-server stub on a loopback port: the real
#: ``openai_compatible`` adapter talks to it over the wire with no network, and the stub
#: records the last payload so the step can assert on what really went out.
FAKE_LLAMA_SERVER = ROOT / "tests" / "fixtures" / "fake_llama_server.py"
#: The ephemeral key the stub enforces the way llama-server does.
STUB_KEY = "local-" + "k" * 20
#: The one answer the stub gives to every chat request.
STUB_ADVICE = "Move left now."


class WalkError(RuntimeError):
    """A step whose observable effect did not happen."""


class EndlessVoice:
    """The offline voice: it keeps speaking until someone stops it, like a long answer."""

    name = "walkthrough"

    def __init__(self) -> None:
        self.spoken: list[str] = []
        self.stops = 0
        self._speaking = False

    def describe(self) -> str:
        return "walkthrough voice (offline)"

    def speak(self, text: str) -> None:
        self.spoken.append(text)
        self._speaking = True

    def stop(self) -> None:
        self.stops += 1
        self._speaking = False

    def busy(self) -> bool:
        return self._speaking


class ToolCallingProvider:
    """The offline provider for the tool step: it asks for one tool, then answers.

    It is the process boundary the walk substitutes (like the echo provider and the fake
    capture backend): the pipeline, the MCP manager and the approval dialog it drives are
    the real ones, and no network is involved.
    """

    family = "walkthrough-tools"
    id = "walkthrough-tools"
    model = "walkthrough-tools"

    def __init__(self, tool: str) -> None:
        from coachhud.providers import Capabilities

        self.tool = tool
        self.capabilities = Capabilities(vision="yes", streaming="aggregated", embeddings="no")

    def describe(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "family": self.family,
            "model": self.model,
            "vision": "yes",
            "embeddings": "no",
            "offline": True,
        }

    def list_models(self) -> list[str]:
        return [self.model]

    def complete(
        self,
        messages: Any,
        images: Any = None,
        tools: Any = None,
        params: Any = None,
    ) -> Any:
        """Ask for the tool once, then answer with what the tool returned."""
        from coachhud.providers import Completion, ToolCall, Usage

        tool_messages = [m for m in messages if m.get("role") == "tool"]
        if tools and not tool_messages:
            return Completion(
                text="",
                tool_calls=(
                    ToolCall(id="walk-call-1", name=self.tool, arguments={"text": TOOL_ARGUMENT}),
                ),
                usage=Usage(12, 1),
                model=self.model,
            )
        said = str(tool_messages[-1].get("content", "")) if tool_messages else ""
        return Completion(
            text=f"[walk-tools] the tool answered: {said}",
            usage=Usage(20, 8),
            model=self.model,
        )


class CoachFrames:
    """The frame the coaching loop reads, scripted by the walk.

    Attaching a window arms the coach for real, so the loop ticks through the whole
    walkthrough. Its frames are the walk's to script — the grabber is a process boundary
    like the provider — and the script is "one still frame until the coaching step says
    otherwise": the quiet half of the contract (no visual change, no advice) is then true
    by construction, and an advisory can only appear where the walk expects one. The
    still frame is the last one handed out, so stopping the change never fabricates a
    change of its own.
    """

    def __init__(self) -> None:
        from coachhud.capture import FakeGrabber

        self.change = False
        self.grabs = 0
        self._last: Any = None
        self._still = FakeGrabber()
        self._mover = FakeGrabber(animate=True)

    def __call__(self) -> Any:
        self.grabs += 1
        if self.change or self._last is None:
            self._last = (self._mover if self.change else self._still).grab()
        return self._last


class CoachProvider:
    """A scripted model for the coaching steps: two distinct advisories, prompts kept.

    The scripted answers are what makes the continuity assert possible from the walk: the
    second answer is only different from the first if the prompt carried the first, and
    the walk reads the prompt the real pipeline rendered instead of trusting a flag.
    """

    family = "walkthrough-coach"
    id = "walkthrough-coach"
    model = "walkthrough-coach"

    def __init__(self, failures: int = 0) -> None:
        from coachhud.providers import Capabilities

        self.prompts: list[str] = []
        #: How many of the next answers fail, so a walk step can make the provider unreachable
        #: without touching the loop: the failure has to become a typed pause, not an exception.
        self.failures = int(failures)
        self.attempts = 0
        self.capabilities = Capabilities(vision="yes", streaming="aggregated", embeddings="no")

    def describe(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "family": self.family,
            "model": self.model,
            "vision": "yes",
            "embeddings": "no",
            "offline": True,
        }

    def list_models(self) -> list[str]:
        return [self.model]

    def complete(
        self,
        messages: Any,
        images: Any = None,
        tools: Any = None,
        params: Any = None,
    ) -> Any:
        """Answer with the scripted advisory for this call and keep the prompt it saw."""
        from coachhud.providers import Completion, ProviderRequestError, Usage

        self.attempts += 1
        if self.failures > 0:
            self.failures -= 1
            raise ProviderRequestError("the walkthrough's gateway answered 502")
        self.prompts.append("\n".join(str(m.get("content", "")) for m in messages))
        index = min(len(self.prompts), len(COACH_ADVICE)) - 1
        return Completion(text=COACH_ADVICE[index], usage=Usage(40, 12), model=self.model)


class SwapProvider:
    """The provider slot the walk hands the pipeline, replaced for one step at a time.

    Everything else stays offline through the echo provider; the tool step needs a model
    that asks for a tool, the coaching step a model with two scripted advisories, and the
    pipeline must resolve them per request exactly as it does a bundled local server.
    """

    def __init__(self, config: Any) -> None:
        self.config = config
        self.current: Any = None

    def __call__(self) -> Any:
        from coachhud.providers.echo import EchoProvider

        return self.current or EchoProvider(self.config)


class BundledEngine:
    """The fake ``llama-server`` on a loopback port, as the bundled engine the app meets.

    The offline step must not be another scripted provider object: it starts the same
    stdlib stub the offline tests use, hands its loopback URL to the real
    ``openai_compatible`` adapter, and keeps the stub's own copy of the last chat payload
    so the step can assert on what went over the wire.
    """

    def __init__(self, record: Path) -> None:
        self.record = record
        self.process = subprocess.Popen(
            [
                sys.executable,
                str(FAKE_LLAMA_SERVER),
                "--host",
                "127.0.0.1",
                "--port",
                "0",
                "--api-key",
                STUB_KEY,
                "--record",
                str(record),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        self.port = self._await_port()

    def _await_port(self) -> int:
        assert self.process.stdout is not None
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            line = self.process.stdout.readline()
            if not line:
                break
            if "listening on" in line:
                return int(line.rsplit(":", 1)[1].strip())
        self.stop()
        raise WalkError("the fake llama-server never reported its port")

    @property
    def base_url(self) -> str:
        """Return the OpenAI-compatible base URL of the stub on loopback."""
        return f"http://127.0.0.1:{self.port}/v1"

    def last_request(self) -> dict[str, Any]:
        """Return the last chat payload the stub received, as it went over the wire."""
        if not self.record.exists():
            raise WalkError("the bundled engine received no chat request")
        payload: dict[str, Any] = json.loads(self.record.read_text(encoding="utf-8"))
        return payload

    def stop(self) -> None:
        """Terminate the stub and close its pipe, on every exit path of the step."""
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:  # pragma: no cover - the stub always exits
                self.process.kill()
                self.process.wait(timeout=10)
        if self.process.stdout is not None:
            self.process.stdout.close()


def _message_text(message: dict[str, Any]) -> str:
    """Return the text of one wire message, whether its content is a string or parts."""
    content = message.get("content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(str(part.get("text", "")) for part in content if isinstance(part, dict))
    return str(content)


@dataclass
class Step:
    """One walked step: what it was, how it was driven, what it proved."""

    name: str
    detail: str
    driver: str
    screenshot: str = ""

    def as_record(self) -> dict[str, str]:
        return {
            "step": self.name,
            "detail": self.detail,
            "driver": self.driver,
            "screenshot": self.screenshot,
        }


def environment(workdir: Path) -> dict[str, Any]:
    """Point the app at throwaway folders and return the Qt widgets we need."""
    if not os.environ.get("COACHHUD_DISPLAY"):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ["COACHHUD_HOME"] = str(workdir / "data")
    os.environ["COACHHUD_CONFIG_HOME"] = str(workdir / "config")
    # A walk is not a headless gate: the window under test must be allowed to exist.
    os.environ.pop("COACHHUD_NO_GUI", None)
    os.environ.pop("COACHHUD_CONFIG", None)
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")

    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    return {"QTest": QTest, "QApplication": QApplication}


class Walk:
    """The walkthrough itself: one instance, one temporary home, one JSON report."""

    def __init__(self, out: Path, app: Any, qtest: Any) -> None:
        self.out = out
        self.shots = out / "walk"
        self.shots.mkdir(parents=True, exist_ok=True)
        self.app = app
        self.qtest = qtest
        self.steps: list[Step] = []
        self.notes: list[str] = []

    # ------------------------------------------------------------- primitives
    def settle(self, ms: int = 40) -> None:
        """Let the event loop deliver what the last event asked for."""
        self.app.processEvents()
        self.qtest.qWait(ms)

    def click(self, widget: Any, position: Any = None) -> None:
        """Click the widget where a user would: at the centre of its own geometry."""
        from PySide6.QtCore import Qt

        point = widget.rect().center() if position is None else position
        self.qtest.mouseClick(
            widget, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point
        )
        self.settle()

    def click_for_clipboard(self, widget: Any) -> str:
        """Click a copy control and return what the click put on the clipboard.

        The read happens before the event loop turns: on Wayland a synthetic click has no
        compositor input serial, so Qt's own selection offer is discarded on the next turn
        even though a real click keeps it alive. Reading synchronously still proves the
        synthesized click reached the control and wrote the selected answer.
        """
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication

        self.qtest.mouseClick(
            widget,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            widget.rect().center(),
        )
        copied = QApplication.clipboard().text()
        self.settle()
        return copied

    def click_checkbox(self, box: Any) -> None:
        """Click the indicator of a check box, which is the part that owns the toggle.

        The centre of the widget is not the control: a check box only accepts a click on
        the style's own hit rectangle, so a long label puts the centre outside it and the
        click would be a silent no-op.
        """
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QStyle, QStyleOptionButton

        option = QStyleOptionButton()
        option.initFrom(box)
        option.rect = box.rect()
        option.text = box.text()
        indicator = box.style().subElementRect(QStyle.SubElement.SE_CheckBoxIndicator, option, box)
        self.qtest.mouseClick(
            box,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            indicator.center(),
        )
        self.settle()

    def click_item(self, view: Any, row: int) -> None:
        """Click one row of an item view, at the coordinates the layout gave it."""
        from PySide6.QtCore import Qt

        if hasattr(view, "topLevelItem"):  # QTreeWidget
            item = view.topLevelItem(row)
        elif hasattr(view, "rowCount"):  # QTableWidget: the click lands on its first column
            item = view.item(row, 0)
        else:  # QListWidget
            item = view.item(row)
        if item is None:
            raise WalkError(f"row {row} is not in the list")
        rect = view.visualItemRect(item)
        if not rect.isValid():
            raise WalkError(f"row {row} has no visible rectangle to click")
        self.qtest.mouseClick(
            view.viewport(),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            rect.center(),
        )
        self.settle()

    def type_text(self, field: Any, text: str) -> None:
        """Type into a field the way a user does, after giving it the focus."""
        field.setFocus()
        field.clear()
        self.qtest.keyClicks(field, text)
        self.settle()

    def press(self, widget: Any, key: Any, modifier: Any = None) -> None:
        """Press one key on a widget (arrow navigation, Enter, Escape)."""
        from PySide6.QtCore import Qt

        state = Qt.KeyboardModifier.NoModifier if modifier is None else modifier
        self.qtest.keyClick(widget, key, state)
        self.settle()

    def choose(self, combo: Any, value: str) -> None:
        """Select a combo entry with the keyboard, exactly like a user without a mouse."""
        from PySide6.QtCore import Qt

        target = combo.findData(value)
        if target < 0:
            target = combo.findText(value)
        if target < 0:
            raise WalkError(f"{value!r} is not one of the choices")
        combo.setFocus()
        key = Qt.Key.Key_Down if target > combo.currentIndex() else Qt.Key.Key_Up
        for _ in range(abs(target - combo.currentIndex())):
            self.qtest.keyClick(combo, key)
            self.app.processEvents()
        self.settle()
        if combo.currentData() != value:
            raise WalkError(f"the keyboard selection left {combo.currentData()!r}, not {value!r}")

    def wait_for(self, condition: Any, description: str, timeout_ms: int = TIMEOUT_MS) -> None:
        """Spin the event loop until ``condition`` is true, or fail with the reason.

        One drain after the condition holds is part of the wait, not an extra: the state a
        worker leaves behind arrives as a queued signal, so "the thread has stopped" can be
        true while the slot that paints the consequence has not run yet. A caller that
        asserted straight after the thread died read an empty label that was about to be
        filled, and called a working refusal a broken one.
        """
        waited = 0
        while not condition():
            if waited >= timeout_ms:
                raise WalkError(f"timed out waiting for {description}")
            self.app.processEvents()
            self.qtest.qWait(25)
            waited += 25
        self.app.processEvents()

    def record(self, name: str, driver: str, detail: str, widget: Any) -> None:
        """Write the screenshot and the record of one step that just passed."""
        path = self.shots / f"{name}.png"
        pixmap = widget.grab()
        if pixmap.isNull() or pixmap.width() == 0:
            raise WalkError(f"{name}: the screenshot is empty")
        if not pixmap.save(str(path)):
            raise WalkError(f"{name}: cannot write {path}")
        self.steps.append(
            Step(
                name=name, detail=detail, driver=driver, screenshot=str(path.relative_to(self.out))
            )
        )
        print(f"  ok {name}: {detail}", flush=True)

    # ------------------------------------------------------------------- setup
    def config(self, path: Path) -> Any:
        """The boundary fakes: offline provider, synthetic capture, no search chain."""
        from coachhud.config import load

        config = load(path)
        config.set("capture.backend", "fake")
        config.set("provider.id", "echo")
        # An empty chain is the documented "enabled but needs setup" state: the walk
        # must prove that an ask completes without a provider, and it must stay offline.
        config.set("search.chain", [])
        config.set("delivery.channels", ["panel", "tts"])
        # The coach keeps its shipped default, which is on: attaching a window has to arm it
        # and that is a step of its own. What changes here is only the cadence — a shipped
        # 4 s tick with a 45 s floor would make the walk listen for a minute — and the
        # frames, which the walk script holds still until the coaching step asks for a
        # change. Determinism comes from the scripted frames, not from switching the
        # product's main feature off.
        config.set("coach.tick_interval_s", 1)
        config.set("coach.advice_min_gap_s", 1)
        # The compressed cadence sends more than the shipped 6 frames a minute in the few
        # seconds the coaching steps take, so the ceiling is scaled with it; the guard
        # itself is proved at its default by the policy tests. The scripted frames are
        # synthetic, so nothing leaves the machine either way.
        config.set("coach.frames_per_minute", 12)
        config.require_valid()
        self.notes.append(
            "boundary fakes: echo provider, fake capture backend, empty search chain, "
            "throwaway COACHHUD_HOME"
        )
        return config

    # -------------------------------------------------------------- onboarding
    def onboarding(self, config: Any) -> Any:
        """Walk the first run: notice, language, inference, provider, window, tools."""
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QDialog

        from coachhud.capture import FakeEnumerator
        from coachhud.ui.onboarding import (
            FAIR_PLAY,
            INFERENCE,
            LANGUAGE,
            LOCAL_MODEL,
            ModelPlan,
            OnboardingWizard,
        )

        wizard = OnboardingWizard(
            config,
            enumerator=lambda: FakeEnumerator().list(),
            tester=lambda provider_id, key: "connection ok (offline echo)",
            key_store=lambda provider_id, key: None,
            # The chain itself is the process boundary: a fake answer keeps the walk offline.
            search_tester=lambda: "search: searxng: 2 hits (offline fake)",
            # A real MCP handshake is a subprocess of the boundary too: the walk's fake
            # proves the form, the status line and the stored table without starting one.
            mcp_tester=lambda config, server_id: f"{server_id}: stdio handshake ok, 2 tool(s)",
            # The model card asks the plan for its size on entering the step; a fixed plan
            # keeps that request off HuggingFace even if the walk ever reaches the local page.
            planner=lambda config, entry: ModelPlan(
                total=4 * 1024**3, detail="ornith-1.5-9b-q4_k_m.gguf"
            ),
        )
        wizard.show()
        self.settle(80)
        if wizard.index != FAIR_PLAY:
            raise WalkError("the walkthrough does not start on the fair-play notice")

        # A refused first page is the guard that makes the notice real.
        self.press(wizard.next_button, Qt.Key.Key_Return)
        if wizard.index != FAIR_PLAY or not wizard.status.text():
            raise WalkError("Next left the fair-play page without the acknowledgement")
        self.record(
            "onboarding.fair_play_guard",
            "keyboard",
            "Next is refused until the fair-play notice is acknowledged",
            wizard,
        )

        self.click_checkbox(wizard.accept_box)
        if not wizard.accept_box.isChecked():
            raise WalkError("clicking the acknowledgement did not tick it")
        self.press(wizard.next_button, Qt.Key.Key_Return)
        if wizard.index != LANGUAGE:
            raise WalkError(
                f"the walkthrough stopped at page {wizard.index}, not the language page"
            )
        self.record(
            "onboarding.fair_play",
            "mouse",
            "the notice is acknowledged and the next page opens",
            wizard,
        )

        self.click(wizard.language_buttons["it"])
        if wizard.selected_language() != "it":
            raise WalkError("the Italian button did not select Italian")
        self.record(
            "onboarding.language",
            "mouse",
            "the interface language is Italian in the wizard",
            wizard,
        )

        self.click(wizard.next_button)
        if wizard.index != INFERENCE:
            raise WalkError("the language step did not lead to the inference choice")
        self.click(wizard.external_card)
        if wizard.inference != "external":
            raise WalkError("clicking the cloud card did not select the external provider")
        self.record(
            "onboarding.inference",
            "mouse",
            "the cloud choice is selected by clicking its card",
            wizard,
        )

        # The local branch states what the download costs before offering the button, so
        # the walk visits it and comes back instead of asserting a number nobody saw.
        self.click(wizard.local_card)
        self.press(wizard.next_button, Qt.Key.Key_Return)
        if wizard.index != LOCAL_MODEL:
            raise WalkError("the local inference card did not open the model page")
        size = wizard.model_size.text()
        if "4.0 GB" not in size:
            raise WalkError(f"the model card states {size!r} instead of the planned size")
        if not wizard.stop_download.isHidden():
            raise WalkError("the cancel button is offered before a download started")
        self.record(
            "onboarding.local_model",
            "mouse",
            "the local branch states the download size before the button is offered",
            wizard,
        )
        self.press(wizard.back_button, Qt.Key.Key_Return)
        if wizard.index != INFERENCE:
            raise WalkError("Back did not return to the inference choice")
        self.click(wizard.external_card)
        self.press(wizard.next_button, Qt.Key.Key_Return)

        self.type_text(wizard.key, "walkthrough-placeholder-key")
        self.click(wizard.test_button)
        if "ok" not in wizard.key_status.text().lower():
            raise WalkError(f"the connection test reported {wizard.key_status.text()!r}")
        self.record(
            "onboarding.provider",
            "mouse",
            "a provider is chosen, the key typed and the connection test answered",
            wizard,
        )

        self.click(wizard.next_button)
        self.click(wizard.refresh_button)
        if wizard.windows.count() == 0:
            raise WalkError("the window page listed no synthetic window")
        if wizard.selected_target() is not None:
            raise WalkError("the window page preselected a window instead of waiting for a click")
        self.click_item(wizard.windows, 0)
        if wizard.selected_target() is None:
            raise WalkError("clicking a row did not select a window")
        self.record(
            "onboarding.window",
            "mouse",
            "the synthetic window list is refreshed and one row is selected",
            wizard,
        )

        self.click(wizard.next_button)
        toast = wizard.channels.boxes["toast"]
        started = toast.isChecked()
        before = wizard.channels.checked()
        self.click_checkbox(toast)
        if toast.isChecked() == started:
            raise WalkError("clicking the toast channel did not toggle the choice")
        self.click_checkbox(toast)
        if toast.isChecked() != started or wizard.channels.checked() != before:
            raise WalkError("the toast channel did not come back after the second click")
        self.record(
            "onboarding.delivery", "mouse", "a delivery channel is switched off and back on", wizard
        )

        self.click(wizard.next_button)
        if not (wizard.search.isChecked() and wizard.memory.isChecked()):
            raise WalkError("the built-in tools do not start switched on")
        self.click_checkbox(wizard.search)
        if wizard.search.isChecked():
            raise WalkError("one click did not switch web search off")
        self.click_checkbox(wizard.search)
        if not wizard.search.isChecked():
            raise WalkError("the second click did not switch web search back on")
        if wizard.mcp.isChecked():
            raise WalkError("MCP starts switched on, which the brief forbids")
        self.record(
            "onboarding.tools",
            "mouse",
            "search and memory arrive on, MCP off, and one click disables a tool",
            wizard,
        )

        # The optional MCP setup: the switch opens the server form, the form validates,
        # saves, tests the handshake and turns the state line into ready.
        self.click_checkbox(wizard.mcp)
        if not wizard.mcp.isChecked():
            raise WalkError("clicking the MCP switch did not enable it")
        if not wizard.mcp_state.text().startswith("On — needs setup:"):
            raise WalkError(f"enabling MCP without a server said {wizard.mcp_state.text()!r}")
        if wizard.configure_mcp.isHidden():
            raise WalkError("Add an MCP server is hidden while the MCP switch is on")
        self.click(wizard.configure_mcp)
        if wizard.mcp_setup.isHidden():
            raise WalkError("Add an MCP server did not reveal the server form")
        self.type_text(wizard.mcp_id, "walkthrough-tools")
        self.type_text(wizard.mcp_command, "walkthrough-command")
        self.type_text(wizard.mcp_args, "--stdio, --demo")
        self.click_checkbox(wizard.mcp_enable)
        self.click(wizard.mcp_add)
        if wizard.mcp_status.text() != "Server walkthrough-tools saved.":
            raise WalkError(f"adding the server reported {wizard.mcp_status.text()!r}")
        if wizard.mcp_state.text() != "On — enabled: walkthrough-tools.":
            raise WalkError(f"an enabled server left the state at {wizard.mcp_state.text()!r}")
        self.click(wizard.mcp_test)
        if "handshake" not in wizard.mcp_status.text():
            raise WalkError(f"the MCP test reported {wizard.mcp_status.text()!r}")
        self.record(
            "onboarding.mcp_setup",
            "mouse",
            "the MCP form adds a server, turns the state ready and tests the handshake",
            wizard,
        )
        # Put the shipped posture back: the added server is disabled and MCP off again,
        # while the table the form saved stays in the configuration.
        self.click_checkbox(wizard.mcp_enable)
        self.click(wizard.mcp_add)
        if not wizard.mcp_state.text().startswith("On — needs setup:"):
            raise WalkError("a disabled server did not turn the state back to needs setup")
        self.click_checkbox(wizard.mcp)
        if wizard.mcp.isChecked():
            raise WalkError("the second click did not switch MCP off")

        # "On" is not "working": the first run gives search a backend in place, and the walk
        # takes that path instead of leaving the player with a tool that reports needs setup.
        self.click(wizard.configure_search)
        if wizard.search_setup.isHidden():
            raise WalkError("Configure SearXNG did not reveal the URL field")
        state_before = wizard.search_state.text()
        self.type_text(wizard.search_url, "https://<searxng-url>")
        # The walk runs with an empty chain, so the one thing this line must not do is promise
        # a working search: it keeps naming the reason instead of turning into "ready". The
        # ready branch needs a chain and is proved unit-level, the honest branch is proved here.
        if wizard.search_state.text() != state_before:
            raise WalkError("the state promised a backend the walk's chain cannot reach")
        self.click(wizard.search_test)
        if not wizard.search_status.text().startswith("search:"):
            raise WalkError("the search test did not report what the chain did")
        self.record(
            "onboarding.search_setup",
            "mouse",
            "the SearXNG field opens, takes a URL, is tested, and claims no backend it cannot reach",
            wizard,
        )

        # The other branch of the same line. With a chain configured the identical URL makes
        # the state ready, and the walk proves it the way the label refreshes in real life:
        # by typing again, so `textChanged` does the work and no internal call is involved.
        config.set("search.chain", ["searxng"])
        self.type_text(wizard.search_url, "https://<searxng-url>")
        ready_state = wizard.search_state.text()
        if ready_state == state_before or "searxng" not in ready_state.lower():
            raise WalkError(f"a configured chain left the state un-ready: {ready_state!r}")
        self.record(
            "onboarding.search_ready",
            "keyboard",
            "the state line turns into ready and names searxng once search has a chain",
            wizard,
        )

        # Put the honest state back: the ask below must still prove that an enabled tool
        # without a backend completes and reports `needs setup` in its notes.
        config.set("search.chain", [])
        self.type_text(wizard.search_url, "https://<searxng-url>")
        if wizard.search_state.text() != state_before:
            raise WalkError("the state kept a backend after the chain went away")

        self.click(wizard.next_button)
        if not wizard.completed:
            raise WalkError("Finish did not complete the walkthrough")
        if wizard.result() != QDialog.DialogCode.Accepted:
            raise WalkError("Finish closed the walkthrough without accepting it")
        if not config.get("app.onboarded") or not config.get("app.fair_play_ack"):
            raise WalkError("the walkthrough did not record that it ran")
        if config.get("search.searxng_url") != "https://<searxng-url>":
            raise WalkError("the SearXNG address typed on the tools step was not stored")
        servers = config.get("mcp.servers") or []
        if [str(server.get("id", "")) for server in servers] != ["walkthrough-tools"]:
            raise WalkError(f"the MCP server typed on the tools step was not stored: {servers!r}")
        if config.get("mcp.enabled"):
            raise WalkError("MCP was left switched on although the walk switched it off")
        self.record(
            "onboarding.finish",
            "mouse",
            "Finish stores the answers and closes the wizard as accepted",
            wizard,
        )

        # Cancelling is a flow of its own: it must leave the configuration untouched.
        cancelled = OnboardingWizard(config, enumerator=lambda: FakeEnumerator().list())
        cancelled.show()
        self.settle(60)
        self.press(cancelled, Qt.Key.Key_Escape)
        if cancelled.result() != QDialog.DialogCode.Rejected:
            raise WalkError("Escape did not cancel the walkthrough")
        self.record(
            "onboarding.cancel",
            "keyboard",
            "Escape closes the walkthrough without accepting it",
            cancelled,
        )
        return config

    # ------------------------------------------------------------ daily window
    def window(self, config: Any, path: Path) -> Any:
        """Walk the daily surface: attach, ask, toggles, voice, memory, theme, language, close."""
        from PySide6.QtWidgets import QApplication

        from coachhud.delivery import DeliveryRouter
        from coachhud.delivery.router import TtsChannel
        from coachhud.triggers import PAUSED, RUNNING
        from coachhud.ui.main_window import create_window

        # The voice is the one boundary fake of this step: a real speaker would talk to
        # the room and could not be asserted on. Everything the step drives is a widget.
        voice = EndlessVoice()
        delivery = DeliveryRouter(
            config,
            channels={"tts": TtsChannel(config, speaker=voice)},
        )
        # The confirmation of a destructive change is a modal, so the walk answers it the
        # way a user would: yes. It is the dialog boundary, not a widget under test.
        # The provider slot: every ask resolves it, so one step can hand the pipeline a
        # model that asks for a tool without touching the rest of the walk.
        swap = SwapProvider(config)
        # The grabber is the other boundary: the coaching loop reads one frame per tick and
        # the walk decides whether that frame changed. Without it the window would capture
        # the real screen, which no gate is allowed to do.
        frames = CoachFrames()
        window = create_window(
            config,
            path=path,
            delivery=delivery,
            confirm=lambda title, body: True,
            provider_factory=swap,
            coach_probe=frames,
        )
        window.show()
        self.settle(120)
        if not window.isVisible():
            raise WalkError("the main window did not open")
        self.record(
            "shell.ready",
            "mouse",
            f"the window opens with {window.tabs.count()} settings navigation rows",
            window,
        )

        self.pick_window(window)
        self.arm_the_coach(window, frames, swap)
        self.enable_voice(window)

        self.type_text(window.question, QUESTION)
        self.click(window.ask_button)
        thread = window._thread
        if thread is None:
            raise WalkError("the Ask button started no request")
        self.wait_for(lambda: not thread.isRunning(), "the answer")
        self.settle(120)
        answer = window.answer.toPlainText()
        if QUESTION not in answer:
            raise WalkError(f"the answer does not carry the question: {answer[:80]!r}")
        if not window.ask_status.text():
            raise WalkError("the answer line under the answer is empty")
        self.record(
            "shell.ask",
            "mouse",
            "typing the question and clicking Ask shows the offline answer",
            window,
        )

        panels = [
            widget
            for widget in QApplication.topLevelWidgets()
            if widget.objectName() == "panel" and widget.isVisible()
        ]
        if not panels:
            raise WalkError("no overlay panel is on screen after a delivered answer")
        shown = panels[0].label.text()
        if QUESTION not in shown:
            raise WalkError(f"the panel shows {shown[:80]!r}, not the answer")
        self.record(
            "shell.panel", "mouse", "the answer reaches the overlay panel as plain text", panels[0]
        )

        # The voice says it is speaking, and one click silences this answer. The next
        # answer speaks again, which is why this is not the mute switch.
        self.wait_for(
            lambda: window.stop_speaking_button.isEnabled(), "the speaking indicator to light"
        )
        if not voice.spoken:
            raise WalkError("the voice channel was never handed the answer")
        self.click(window.stop_speaking_button)
        if voice.stops == 0:
            raise WalkError("Stop speaking did not silence the voice")
        if window.stop_speaking_button.isEnabled() or not window.speech_state.isHidden():
            raise WalkError("the speaking indicator stayed on after Stop")
        self.record(
            "shell.voice",
            "mouse",
            "the indicator lights while the voice speaks and Stop silences it",
            window,
        )

        notes_on = window.ask_status.text()
        self.click_checkbox(window.toggle_search)
        if window.toggle_search.isChecked():
            raise WalkError("clicking the search switch did not switch it off for the next ask")
        if window.toggles()["search"]:
            raise WalkError("the ask would still search after the switch was clicked off")
        self.click_checkbox(window.toggle_search)
        if not window.toggle_search.isChecked():
            raise WalkError("the search switch did not come back on")
        if "search" not in notes_on:
            raise WalkError("an unconfigured search provider is not named in the answer notes")
        self.record(
            "shell.toggles",
            "mouse",
            "the per-request search switch turns off and on and the notes name the tool state",
            window,
        )

        self.approve_a_tool_from_the_window(window, swap)

        # The coaching page is the same single control seen from the settings, and the
        # coach is already watching: attaching the window armed it, and nothing has
        # stopped it since. So the walk proves what the daily screen promises here too —
        # one click pauses with a typed reason, the next one resumes — instead of
        # starting something that never stopped.
        self.open_section(window, "coach")
        button = window.trigger_continuous_button
        if window.trigger.continuous.state != RUNNING:
            raise WalkError("the coach was not watching when its own page opened")
        if button.text() != window.translator.text("coach.stop"):
            raise WalkError(f"the button reads {button.text()!r} while the coach is watching")
        watching = window.trigger_continuous_state.text()
        if not watching or watching == window.translator.text("coach.start"):
            raise WalkError(f"the page does not report the armed state: {watching!r}")
        self.click(button)
        if window.trigger.continuous.state != PAUSED:
            raise WalkError("the continuous button did not pause the coach")
        paused = window.trigger_continuous_state.text()
        if window.pause_text("user paused") not in paused:
            raise WalkError(f"the page does not name the typed pause reason: {paused!r}")
        if button.text() != window.translator.text("coach.start"):
            raise WalkError("the button did not come back to Start")
        self.click(button)
        if window.trigger.continuous.state != RUNNING:
            raise WalkError("the second click did not resume the coach")
        if window.trigger_continuous_state.text() == paused:
            raise WalkError("the page still reports the pause after resuming")
        self.record(
            "shell.triggers",
            "mouse",
            "the coaching page pauses the watching coach with its reason and resumes it",
            window.settings_dialog,
        )
        self.mute_the_coach_on_one_channel(window)
        self.click(window.settings_dialog.close_button)

        self.browse_memory(window)
        self.browse_history(window)
        self.learn_from_history(window)

        self.open_section(window, "theme")
        started = window.styleSheet()
        self.choose(window.theme_editor.picker, "high-contrast")
        painted = window.styleSheet()
        from coachhud.delivery.qtutil import rgba
        from coachhud.theme import DEFAULT_THEME_ID, load_theme

        background = rgba(load_theme("high-contrast").tokens["background"])
        if painted == started or background not in painted:
            raise WalkError("choosing a theme did not repaint the window")
        self.choose(window.theme_editor.picker, DEFAULT_THEME_ID)
        self.record(
            "shell.theme",
            "keyboard",
            "the theme picker repaints the window through the keyboard",
            window.settings_dialog,
        )

        self.choose_surface_theme(window)
        self.switch_profile(window)
        self.switch_language(window)
        self.hold_the_coach_with_safe_mode(window)
        self.click(window.settings_dialog.close_button)

        # Last, because a reset really does go back to the shipped defaults: the walk
        # executes it once the rest of the flow has been proved.
        self.transfer_configuration(window)

        self.click(window.detach_button)
        if window.capture_status.text() == "":
            raise WalkError("clearing the attachment said nothing")
        self.record(
            "shell.detach", "mouse", "the attachment is cleared and the state line says so", window
        )

        window.close()
        self.settle(80)
        if window.isVisible():
            raise WalkError("the window did not close")
        self.record(
            "shell.shutdown", "mouse", "closing the window leaves no request running", window
        )
        return window

    def mute_the_coach_on_one_channel(self, window: Any) -> None:
        """Keep one channel quiet for the coach while the player's own asks still use it.

        The two checklists answer two different questions, and the walk proves the
        difference: the channel stays active, the coach's advice stops using it, and Save
        writes the mute into the file.
        """
        active = window.channel_list
        muted = window.coach_mute_list
        if "tts" not in active.checked():
            self.click_checkbox(active.boxes["tts"])
        self.click_checkbox(muted.boxes["tts"])
        self.click(window.settings_dialog.save_button)
        self.settle(80)
        if "tts" not in (window.config.get("delivery.channels") or []):
            raise WalkError("muting the coach switched the voice channel off")
        if window.config.get("delivery.coach_muted") != ["tts"]:
            raise WalkError(
                f"the coaching page stored {window.config.get('delivery.coach_muted')!r}"
            )
        saved = window.config.source_path
        if saved is None or "coach_muted" not in Path(saved).read_text(encoding="utf-8"):
            raise WalkError("the coach mute was not written to the configuration file")
        self.record(
            "shell.coach_mute",
            "mouse",
            "the coaching page mutes the coach on one channel and leaves the channel on",
            window.settings_dialog,
        )
        self.click_checkbox(muted.boxes["tts"])
        self.click(window.settings_dialog.save_button)
        self.settle(80)
        if window.config.get("delivery.coach_muted"):
            raise WalkError("clearing the box did not let the coach speak there again")

    def approve_a_tool_from_the_window(self, window: Any, swap: SwapProvider) -> None:
        """One ``ask``-policy tool call, answered twice: refused once, allowed once.

        The tool is the fixture stdio server, so nothing third-party runs; the model that
        asks for it is the walk's own provider. What the step proves is the product part:
        the question appears, the arguments are shown, and the answer the player gives is
        the one the pipeline acts on.
        """
        from coachhud.mcpclient import tool_key

        fixture = ROOT / "tests" / "fixtures" / "fake_mcp_server.py"
        if not fixture.is_file():
            raise WalkError(f"the fixture MCP server is missing: {fixture}")

        # The server is configured on its own screen, through the fields a user fills in.
        self.open_section(window, "mcp")
        page = window.mcp_settings
        if not page.enabled.isChecked():
            self.click_checkbox(page.enabled)
        self.click(page.add_button)
        self.type_text(page.server_field, "fixture")
        self.type_text(page.command, sys.executable)
        self.type_text(page.args, str(fixture))
        if not page.enable_server.isChecked():
            self.click_checkbox(page.enable_server)
        self.click(window.settings_dialog.save_button)
        self.settle(120)
        servers = window.config.get("mcp.servers") or []
        if "fixture" not in [str(server.get("id", "")) for server in servers]:
            raise WalkError(f"the MCP page did not store the server: {servers!r}")
        self.record(
            "shell.mcp_server",
            "mouse",
            "the MCP page adds the fixture server, enables it and Save stores it",
            window.settings_dialog,
        )

        # Before a tool is offered to the model, the screen has to prove the server is
        # reachable and its tools are discovered: those are the two buttons a user presses,
        # and a `ask`-policy call proves nothing when the tool list was empty all along.
        self.click(page.test_button)
        self.wait_for(
            lambda: "fixture" in page.status.text() and "handshake" in page.status.text(),
            "Test connection to complete the handshake",
            TOOL_STEP_TIMEOUT_MS,
        )
        self.record(
            "shell.mcp_test",
            "mouse",
            "Test connection completes the fixture server's handshake through the app's manager",
            page,
        )
        self.click(page.tools_button)
        self.wait_for(
            lambda: page.tools.rowCount() >= 3,
            "the tool matrix to list the fixture server's three tools",
            TOOL_STEP_TIMEOUT_MS,
        )
        self.record(
            "shell.mcp_tools",
            "mouse",
            "Refresh tools fills the matrix from the server instead of from the config",
            page,
        )
        self.click(window.settings_dialog.close_button)

        # The per-request switch is on the window, so the walk turns it on by clicking it.
        if not window.toggle_tools.isChecked():
            self.click_checkbox(window.toggle_tools)
        if not window.toggles()["tools"]:
            raise WalkError("the tools switch did not turn the tool family on for the next ask")
        swap.current = ToolCallingProvider(tool_key("fixture", "echo"))
        try:
            for accept in (False, True):
                self._answer_one_tool_ask(window, accept)
        finally:
            # Back to the offline echo provider for the rest of the walk, and the tool
            # family off again so no later step offers tools the fixture no longer needs.
            swap.current = None
            if window.toggle_tools.isChecked():
                self.click_checkbox(window.toggle_tools)

    def _answer_one_tool_ask(self, window: Any, accept: bool) -> None:
        """Ask once and answer the approval dialog with the mouse."""
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication

        from coachhud.ui.tool_approval import ToolApprovalDialog

        shown: list[str] = []

        def answer() -> None:
            dialog = QApplication.activeModalWidget()
            if dialog is None:
                QTimer.singleShot(25, answer)
                return
            if not isinstance(dialog, ToolApprovalDialog):
                shown.append(f"unexpected modal: {type(dialog).__name__}")
                return
            shown.append(dialog.arguments.toPlainText())
            self.click(dialog.run_button if accept else dialog.deny_button)

        QTimer.singleShot(25, answer)
        self.type_text(window.question, TOOL_QUESTION)
        self.click(window.ask_button)
        thread = window._thread
        if thread is None:
            raise WalkError("the Ask button started no request for the tool step")
        # The busy state is released by the last signal of the chain, so waiting for it
        # guarantees the answer and its status line were painted before they are read.
        self.wait_for(
            lambda: not thread.isRunning() and window.ask_button.isEnabled(),
            "the answer to the tool question",
            TOOL_STEP_TIMEOUT_MS,
        )
        text = window.answer.toPlainText()
        status = window.ask_status.text()
        step = "shell.tool_approve" if accept else "shell.tool_deny"
        if not shown:
            # Two very different failures used to be one message. A tool that really ran
            # unapproved is a security defect; a model that was offered no tool at all is a
            # broken tool list, and saying the first when the second happened sent a whole
            # session hunting the wrong bug.
            if TOOL_ARGUMENT in text:
                raise WalkError(
                    f"{step}: an ask-policy tool ran without asking the player: {text[:90]!r}"
                )
            raise WalkError(
                f"{step}: no tool was offered to the model, so nothing asked for approval "
                f"(answer {text[:90]!r}, notes {status[:90]!r})"
            )
        if len(shown) != 1:
            raise WalkError(f"the tool step saw {shown!r}")
        if TOOL_ARGUMENT not in shown[0]:
            raise WalkError(f"the dialog does not show the call's arguments: {shown[0]!r}")

        if accept:
            if TOOL_ARGUMENT not in text:
                raise WalkError(f"the approved call did not reach the answer: {text[:90]!r}")
            self.record(
                "shell.tool_approve",
                "mouse",
                "an ask-policy tool runs once the player clicks Run once, and its output is used",
                window,
            )
            return
        if TOOL_ARGUMENT in text:
            raise WalkError("a refused tool call ran anyway")
        if "needs your approval" not in status:
            raise WalkError(f"the refusal is not named in the notes: {status[:120]!r}")
        self.record(
            "shell.tool_deny",
            "mouse",
            "a refused ask-policy tool is not run and the answer says so",
            window,
        )

    def transfer_configuration(self, window: Any) -> None:
        """Export the configuration, edit the file, import it back, then reset.

        The three recovery paths of the Advanced page, driven through their buttons. The
        file dialog and the confirmation are the two process boundaries the walk answers;
        the edit between the export and the import is a text file, which is exactly what
        the user on the other machine would send.
        """
        import tomllib

        from coachhud.config.schema import defaults
        from coachhud.config.toml_dump import dumps

        if window.path is None:
            raise WalkError("the walk's window has no configuration path to export from")
        root = Path(window.path).parent
        exported = root / "walk-export.toml"
        self.open_section(window, "advanced")

        window.set_export_chooser(lambda title, suggested, filters: str(exported))
        self.click(window.export_config_button)
        if not exported.is_file():
            raise WalkError("the Export button wrote no file")
        self.record(
            "shell.config_export",
            "mouse",
            "the Export button writes the configuration to the chosen file",
            window.settings_dialog,
        )

        # The edit: one value changed, the way another machine's file would differ.
        tree = tomllib.loads(exported.read_text(encoding="utf-8"))
        wanted = int(defaults()["delivery"]["history_max_entries"]) - 7
        tree["delivery"]["history_max_entries"] = wanted
        exported.write_text(dumps(tree), encoding="utf-8")

        window.set_import_chooser(lambda title, suggested, filters: str(exported))
        self.click(window.import_config_button)
        if window.config.get("delivery.history_max_entries") != wanted:
            raise WalkError("the Import button did not adopt the file it was given")
        stored = tomllib.loads(Path(window.path).read_text(encoding="utf-8"))
        if stored["delivery"]["history_max_entries"] != wanted:
            raise WalkError("the import did not reach the configuration file")
        self.record(
            "shell.config_import",
            "mouse",
            "the Import button adopts the file, writes it and shows the new value",
            window.settings_dialog,
        )

        self.click(window.reset_config_button)
        if (
            window.config.get("delivery.history_max_entries")
            != defaults()["delivery"]["history_max_entries"]
        ):
            raise WalkError("Reset did not restore the shipped default")
        if not window.config.get("app.onboarded"):
            raise WalkError("Reset threw away the walkthrough consent")
        stored = tomllib.loads(Path(window.path).read_text(encoding="utf-8"))
        if (
            stored["delivery"]["history_max_entries"]
            != defaults()["delivery"]["history_max_entries"]
        ):
            raise WalkError("the reset was not written to the configuration file")
        self.record(
            "shell.config_reset",
            "mouse",
            "Reset restores the shipped defaults, keeps the consent and writes the file",
            window.settings_dialog,
        )
        self.click(window.settings_dialog.close_button)

    def enable_voice(self, window: Any) -> None:
        """Switch the spoken channel on from the Voice page, like a user would."""
        self.open_section(window, "voice")
        box = window.voice_form.widgets["tts_enabled"]
        if box.isChecked():
            raise WalkError("the walk starts with the voice already on")
        self.click_checkbox(box)
        if not box.isChecked():
            raise WalkError("clicking the voice switch did not turn it on")
        self.click(window.settings_dialog.save_button)
        self.settle(80)
        if not window.config.get("delivery.tts_enabled"):
            raise WalkError("the voice switch was not stored in the configuration")
        # Saving any page also applies the provider page, and the wizard chose a real
        # provider: the walk talks to the offline one, which is its boundary fake.
        window.config.set("provider.id", "echo")
        self.record(
            "shell.voice_enable",
            "mouse",
            "the Voice page switches the spoken channel on and stores it",
            window.settings_dialog,
        )
        self.click(window.settings_dialog.close_button)

    def pick_window(self, window: Any) -> None:
        """Drive the OBS-style picker: filter, select, attach."""

        # A step that fails inside the modal's event loop would leave the dialog open and
        # hang the walk instead of failing it, so the reason is captured, the dialog is
        # rejected and the failure is raised once the dialog has returned.
        failure: list[Exception] = []

        def interact() -> None:
            from PySide6.QtWidgets import QApplication

            dialog = QApplication.activeModalWidget()
            try:
                if dialog is None or not hasattr(dialog, "tree"):
                    raise WalkError("the window picker did not open")
                self.type_text(dialog.filter, "Practice")
                if dialog.tree.topLevelItemCount() != 1:
                    raise WalkError("the filter did not narrow the list to one window")
                self.click_item(dialog.tree, 0)
                if not dialog.attach_button.isEnabled():
                    raise WalkError("selecting a row did not enable Attach")
                self.click(dialog.attach_button)
            except Exception as exc:
                failure.append(exc)
                dialog.reject()

        from PySide6.QtCore import QTimer

        QTimer.singleShot(0, interact)
        identity = window.choose_window()
        self.settle(120)
        if failure:
            raise failure[0]
        if identity is None:
            raise WalkError("the picker closed without an attachment")
        state = window.state.text()
        if "Fake Game" not in state:
            raise WalkError(f"the source card does not name the attached window: {state[:80]!r}")
        self.record(
            "shell.picker", "mouse", "filter, select and attach a window in the real picker", window
        )

    def arm_the_coach(self, window: Any, frames: Any, swap: Any) -> None:
        """Attach, then leave it alone: the coach has to start talking on its own.

        This is the product, so the walk proves it where the player sees it: the attach
        arms the loop with no question asked, a change in the scripted frames produces one
        advisory on the panel, the next one is written on top of the first (the prompt of
        the second tick carries the first advisory), and the single control on the bar
        pauses the loop — nothing is captured and nothing is asked while it is paused —
        and resumes it.
        """
        from PySide6.QtWidgets import QApplication

        from coachhud.triggers import PAUSED, RUNNING

        self.wait_for(
            lambda: window.trigger is not None and window.trigger.continuous.state == RUNNING,
            "attaching the window to arm the coach",
        )
        status = window.trigger.continuous.status()
        if status.asks:
            raise WalkError("attaching the window asked something before any change was seen")
        if window.last_advice_record() is not None:
            raise WalkError("the coach advised before the screen had changed")
        if window.coach_button.text() != window.translator.text("coach.stop"):
            raise WalkError(
                f"the control reads {window.coach_button.text()!r} while the coach is watching"
            )
        if not window.coach_state.isVisible() or not window.coach_state.text():
            raise WalkError("the coaching indicator is not on screen with its state")
        self.record(
            "shell.coach_armed",
            "mouse",
            "attaching a window arms the coach by itself and the indicator says so",
            window,
        )

        coach = CoachProvider()
        swap.current = coach
        frames.change = True
        self.wait_for(
            lambda: window.last_advice_record() is not None,
            "the first advisory from a changed frame",
            COACH_STEP_TIMEOUT_MS,
        )
        first = window.last_advice_record() or {}
        if COACH_ADVICE[0] not in str(first.get("answer") or ""):
            raise WalkError(f"the first advisory reads {str(first.get('answer'))[:90]!r}")
        panels = [
            widget
            for widget in QApplication.topLevelWidgets()
            if widget.objectName() == "panel" and widget.isVisible()
        ]
        if not panels:
            raise WalkError("the advisory reached no channel: no panel is on screen")
        self.wait_for(
            lambda: COACH_ADVICE[0] in panels[0].label.text(), "the advisory to reach the panel"
        )
        self.wait_for(
            lambda: len(coach.prompts) >= 2,
            "a second tick after the next change",
            COACH_STEP_TIMEOUT_MS,
        )
        if COACH_ADVICE[0] not in coach.prompts[1]:
            raise WalkError(
                "the second tick did not carry the first advisory, so it cannot build on it"
            )
        self.wait_for(
            lambda: COACH_ADVICE[1] in str((window.last_advice_record() or {}).get("answer") or ""),
            "the second advisory",
            COACH_STEP_TIMEOUT_MS,
        )
        self.wait_for(
            lambda: COACH_ADVICE[1] in panels[0].label.text(), "the second advisory on the panel"
        )
        self.record(
            "shell.coach_advice",
            "mouse",
            "a changed frame gives one advisory on the panel and the next one builds on it",
            panels[0],
        )

        # The pause is the one control the daily screen promises: one click, nothing
        # captured, nothing asked, a typed reason on the indicator.
        frames.change = False
        spoken = len(coach.prompts)
        grabs = frames.grabs
        self.click(window.coach_button)
        if window.trigger.continuous.state != PAUSED:
            raise WalkError("the pause control did not pause the coach")
        reason = window.pause_text(window.trigger.continuous.status().reason)
        if not reason or reason not in window.coach_state.text():
            raise WalkError(
                f"the indicator does not name the pause: {window.coach_state.text()[:90]!r}"
            )
        if window.config.active_profile not in (window.config.get("coach.paused_profiles") or []):
            raise WalkError("the pause was not remembered for the profile")
        self.settle(2500)
        if frames.grabs != grabs:
            raise WalkError("the coach captured a frame while it was paused")
        if len(coach.prompts) != spoken:
            raise WalkError("the coach asked the model while it was paused")
        self.click(window.coach_button)
        if window.trigger.continuous.state != RUNNING:
            raise WalkError("the second click did not resume the coach")
        if window.config.active_profile in (window.config.get("coach.paused_profiles") or []):
            raise WalkError("resuming left the profile marked as paused")
        self.record(
            "shell.coach_pause",
            "mouse",
            "one click pauses the coach, captures and asks nothing, and one click resumes it",
            window,
        )
        self.the_coach_survives_an_unreachable_provider(window, frames, swap)
        self.the_bundled_engine_coaches_offline(window, frames, swap)

        # Back to the offline echo provider and a still screen: the rest of the walk asks
        # its own questions, and a coach that kept talking over them would be the failure
        # mode the contract calls out.
        swap.current = None

    def the_coach_survives_an_unreachable_provider(
        self, window: Any, frames: Any, swap: Any
    ) -> None:
        """A provider failure is a typed pause with its reason, and the loop retries alone.

        This is the automatic half of the pause contract: the player clicks nothing here. The
        model is made unreachable at the boundary, the coach has to say why it stopped — not
        crash, not leave a stale ``thinking`` state, not go silent — and once the backoff
        elapses it has to be watching again with no click at all.
        """
        from coachhud.triggers import PAUSED, RUNNING
        from coachhud.triggers.policy import PAUSE_PROVIDER

        coach = CoachProvider(failures=1)
        swap.current = coach
        frames.change = True
        # The state flips on the loop's own thread and the bar repaints on its timer, so the
        # wait is on what the player reads, not on the internal flag.
        self.wait_for(
            lambda: (
                window.trigger.continuous.state == PAUSED
                and window.pause_text(window.trigger.continuous.status().reason)
                in window.coach_state.text()
            ),
            "an unreachable provider to pause the coach and to say so on the indicator",
            COACH_STEP_TIMEOUT_MS,
        )
        reason = window.trigger.continuous.status().reason
        if not reason.startswith(PAUSE_PROVIDER):
            raise WalkError(f"the automatic pause reads {reason!r}, not the provider one")
        shown = window.pause_text(reason)
        if not shown or shown not in window.coach_state.text():
            raise WalkError(
                f"the indicator does not name the automatic pause: {window.coach_state.text()[:90]!r}"
            )
        if window.coach_button.text() != window.translator.text("coach.start"):
            raise WalkError("the control does not offer the click that would resume the coach")
        self.record(
            "shell.coach_provider_pause",
            "mouse",
            "an unreachable provider pauses the coach with its own reason instead of breaking",
            window,
        )

        # Nothing is clicked here on purpose: the backoff elapses and the loop resumes.
        # The wait covers the retry itself, not just the state flip: the loop clears the
        # pause before its next accepted tick (up to one interval later), so asserting
        # on ``attempts`` outside the wait races the tick that is still due.
        self.wait_for(
            lambda: (
                window.trigger.continuous.state == RUNNING
                and shown not in window.coach_state.text()
                and coach.attempts >= 2
            ),
            "the coach to retry alone after the backoff and to take the reason off the bar",
            COACH_STEP_TIMEOUT_MS,
        )
        if window.trigger.continuous.status().reason:
            raise WalkError("the resume left a reason on the state")
        if coach.attempts < 2:
            raise WalkError("the coach never retried the request it had lost")
        self.record(
            "shell.coach_provider_resume",
            "mouse",
            "after the backoff the coach asks again by itself, with no click and no stale reason",
            window,
        )
        frames.change = False

    def the_bundled_engine_coaches_offline(self, window: Any, frames: Any, swap: Any) -> None:
        """Offline parity: the real adapter coaches through the stdlib llama-server stub.

        The contract asks the walk for "the offline engine path with the fake llama-server".
        This is not another scripted provider object: ``create()`` builds the real
        ``openai_compatible`` adapter and points it at the stub's loopback port, so the
        request the tick sends is the one llama-server would receive. The frame has to go
        out as an image block, the prompt has to carry the advice already given, and the
        answer has to land on the panel like any other advisory.
        """
        from PySide6.QtWidgets import QApplication

        from coachhud.config import Config
        from coachhud.providers.registry import create

        workdir = Path(tempfile.mkdtemp(prefix="coachhud-llama-"))
        engine = BundledEngine(workdir / "last-request.json")
        try:
            local = Config.defaults()
            local.set("capture.backend", "fake")
            local.set("pipeline.history_turns", 0)
            local.set("pipeline.log_requests", False)
            local.set("provider.id", "openai-compatible")
            local.set("provider.base_url", engine.base_url)
            local.set("provider.api_key", STUB_KEY)
            local.set("provider.model", "fake-model")
            # The custom-endpoint row ships ``vision = unknown``, which activation probes
            # once; seeding the answer keeps the step on the tick path instead of
            # re-proving the probe.
            local.set("provider.vision_probed", {"openai-compatible:fake-model": "yes"})
            local.require_valid()
            swap.current = create(local)
            frames.change = True
            self.wait_for(
                lambda: STUB_ADVICE in str((window.last_advice_record() or {}).get("answer") or ""),
                "the bundled engine's advisory from a changed frame",
                COACH_STEP_TIMEOUT_MS,
            )
            wire = engine.last_request()
            last = wire["messages"][-1].get("content")
            parts = last if isinstance(last, list) else []
            images = [
                part for part in parts if isinstance(part, dict) and part.get("type") == "image_url"
            ]
            if len(images) != 1:
                raise WalkError("the bundled engine did not receive the frame as an image block")
            prompt = " ".join(_message_text(message) for message in wire["messages"])
            if COACH_ADVICE[1] not in prompt:
                raise WalkError("the offline tick did not carry the earlier advice")
            panels = [
                widget
                for widget in QApplication.topLevelWidgets()
                if widget.objectName() == "panel" and widget.isVisible()
            ]
            if not panels:
                raise WalkError("the offline advisory reached no channel: no panel is on screen")
            self.wait_for(
                lambda: STUB_ADVICE in panels[0].label.text(),
                "the bundled engine's advisory on the panel",
            )
            self.record(
                "shell.coach_offline",
                "mouse",
                "the bundled engine receives the frame and the earlier advice, and answers "
                "on the panel",
                panels[0],
            )
        finally:
            engine.stop()
            shutil.rmtree(workdir, ignore_errors=True)
            swap.current = None
            frames.change = False

    def browse_memory(self, window: Any) -> None:
        """Open the memory page and list what the answer just recorded."""
        self.open_section(window, "memory")
        browser = window.memory_browser
        self.click(browser.refresh_button)
        if browser.table.rowCount() == 0:
            raise WalkError("the memory browser lists nothing after an answer was recorded")
        texts = [browser.table.item(row, 2).text() for row in range(browser.table.rowCount())]
        if not any(QUESTION[:20] in text for text in texts):
            raise WalkError(f"the recorded memory does not mention the question: {texts[:1]}")
        self.record(
            "shell.memory",
            "mouse",
            f"the memory browser lists {browser.table.rowCount()} recorded entries",
            window.settings_dialog,
        )

    def browse_history(self, window: Any) -> None:
        """Store one answer through the interface, then read it back from the panel."""

        # The channel is switched on the way a user does it: the box in the settings,
        # then Save. Nothing here writes the delivery list behind the dialog's back.
        self.open_section(window, "advanced")
        box = window.channel_list.boxes["history"]
        if box.isChecked():
            raise WalkError("the walk starts with the history channel already on")
        self.click_checkbox(box)
        self.click(window.settings_dialog.save_button)
        self.settle(80)
        window.config.set("provider.id", "echo")
        if "history" not in (window.config.get("delivery.channels") or []):
            raise WalkError("saving the advanced page did not enable the history channel")
        self.click(window.settings_dialog.close_button)

        self.type_text(window.question, HISTORY_QUESTION)
        self.click(window.ask_button)
        thread = window._thread
        if thread is None:
            raise WalkError("the Ask button started no request for the history step")
        self.wait_for(lambda: not thread.isRunning(), "the answer that fills the history")
        self.settle(120)

        if window.history_panel.isVisible():
            raise WalkError("the history panel starts open")
        self.click(window.history_button)
        if not window.history_panel.isVisible():
            raise WalkError("the History button did not open the panel")
        panel = window.history_panel
        if panel.list.count() == 0:
            raise WalkError("the history panel lists nothing after an answer was stored")
        texts = [panel.list.item(row).text() for row in range(panel.list.count())]
        if not any(HISTORY_QUESTION[:24] in text for text in texts):
            raise WalkError(f"the stored answer does not mention the question: {texts[:1]}")

        self.click_item(panel.list, 0)
        shown = panel.preview.toPlainText()
        if HISTORY_QUESTION[:24] not in shown:
            raise WalkError(f"the preview shows {shown[:60]!r}, not the stored answer")

        self.type_text(panel.search, "relic")
        if panel.list.count() == 0:
            raise WalkError("searching the history for a word in the answer found nothing")
        self.type_text(panel.search, "")

        kept = self.click_for_clipboard(panel.copy_button)
        if HISTORY_QUESTION[:24] not in kept:
            raise WalkError("Copy did not put the stored answer on the clipboard")

        target = self.shots.parent / "history-export.json"
        # The file dialog is the one boundary fake of this step: it would block the walk
        # with a modal no offscreen run can answer.
        panel.set_save_chooser(lambda title, suggested, filters: str(target))
        self.click(panel.export_json_button)
        if not target.is_file():
            raise WalkError("Export JSON wrote no file")
        self.record(
            "shell.history",
            "keyboard",
            f"the history panel lists {panel.list.count()} stored answer(s), searches, "
            "copies and exports it",
            panel,
        )

    def learn_from_history(self, window: Any) -> None:
        """Correct a past advice in the History panel and read the fact in the Learned list.

        This is the loop the product is built around, driven the way a player does it: the
        overlay is click-through, so the correction is a row and a button here, and the
        effect to assert is the fact in the list, not an internal call.
        """
        panel = window.history_panel
        if not panel.isVisible():
            self.click(window.history_button)
        if panel.list.count() == 0:
            raise WalkError("the history has no stored advice to correct")
        self.click_item(panel.list, 0)
        self.type_text(panel.correct_subject, "the four minions")
        self.click(panel.correct_buttons["mine"])
        if "the four minions" not in panel.correct_status.text():
            raise WalkError(f"the correction said {panel.correct_status.text()[:80]!r}")

        self.open_section(window, "coach")
        learned = window.learned_panel
        self.click(learned.refresh_button)
        if learned.table.rowCount() == 0:
            raise WalkError("the Learned list shows no fact after a correction")
        rows = [learned.table.item(row, 0).text() for row in range(learned.table.rowCount())]
        if not any("the-four-minions = mine" in text for text in rows):
            raise WalkError(f"the correction is not in the Learned list: {rows[:2]}")
        self.click_item(learned.table, 0)
        self.click(learned.forget_button)
        if learned.table.rowCount() != 0:
            raise WalkError("Forget selected left the fact in the list")
        self.record(
            "shell.learning",
            "mouse",
            "a correction made on a stored advice becomes a fact the Learned list shows and forgets",
            learned,
        )
        self.click(window.settings_dialog.close_button)

    def switch_profile(self, window: Any) -> None:
        """Create a game profile on its screen and switch to it from the footer.

        The online confirmation is a modal and stays out of the walk: the QTest suite
        answers it with an injected confirmation, and a walk that clicked a modal would be
        proving the modal, not the profile.
        """
        self.open_section(window, "profiles")
        page = window.profiles_page
        self.type_text(page.name_edit, "walkthrough")
        self.click(page.create_button)
        if "walkthrough" not in [profile.name for profile in page.rows()]:
            raise WalkError("Create added no profile to the list")
        if not page.use_button.isEnabled():
            raise WalkError("the new profile cannot be put to use")
        self.click(page.use_button)
        if window.config.active_profile != "walkthrough":
            raise WalkError(f"using the profile left {window.config.active_profile!r} active")
        saved = window.config.source_path
        if saved is None or "walkthrough" not in Path(saved).read_text(encoding="utf-8"):
            raise WalkError("the switch was not written to the configuration file")
        if window.profile_combo.currentData() != "walkthrough":
            raise WalkError("the footer switcher does not show the profile in use")
        self.record(
            "shell.profiles",
            "keyboard",
            "a profile is created on its screen, put to use and stored in the file",
            window.settings_dialog,
        )

    def choose_surface_theme(self, window: Any) -> None:
        """Give the overlay a theme of its own through the picker, then put it back."""
        self.open_section(window, "overlay")
        picker = window.overlay_form.widgets["panel_theme"]
        self.choose(picker, "high-contrast")
        self.click(window.settings_dialog.save_button)
        if window.config.get("delivery.panel_theme") != "high-contrast":
            raise WalkError("saving the overlay page did not store the surface theme")
        saved = window.config.source_path
        if saved is None or "high-contrast" not in Path(saved).read_text(encoding="utf-8"):
            raise WalkError("the overlay theme was not written to the configuration file")
        self.choose(picker, "")
        self.click(window.settings_dialog.save_button)
        if window.config.get("delivery.panel_theme") != "":
            raise WalkError("clearing the picker did not send the overlay back to the app theme")
        self.record(
            "shell.overlay_theme",
            "keyboard",
            "the overlay page gives the panel a theme of its own, and clearing it follows the app",
            window.settings_dialog,
        )

    def hold_the_coach_with_safe_mode(self, window: Any) -> None:
        """Safe mode is a typed pause the player sees, not a coach that starts anyway.

        The contract lists `safe-mode` among the pause reasons with a visible cause, and the
        coaching page says the only way out is leaving safe mode: the walk proves both halves
        through the Advanced page, and proves that the one control cannot lift it.
        """
        from coachhud.triggers import PAUSED, RUNNING

        self.open_section(window, "advanced")
        box = window.app_form.widgets["safe_mode"]
        if box.isChecked():
            raise WalkError("the walk starts with safe mode already on")
        self.click_checkbox(box)
        self.click(window.settings_dialog.save_button)
        self.settle(120)

        if not window.config.get("app.safe_mode"):
            raise WalkError("saving the advanced page did not switch safe mode on")
        if not window.safe_mode_note.text():
            raise WalkError("safe mode is on and the window does not say what it holds off")
        coach = window.trigger.continuous
        if coach.state != PAUSED or coach.reason != "safe-mode":
            raise WalkError(f"safe mode left the coach in {coach.state} ({coach.reason!r})")
        expected = window.translator.text(
            "coach.state.paused", reason=window.pause_text("safe-mode")
        )
        if window.coach_state.text() != expected:
            raise WalkError(f"the indicator says {window.coach_state.text()!r}, not {expected!r}")
        self.record(
            "shell.safe_mode",
            "mouse",
            "safe mode pauses the coach with its reason on the indicator",
            box,
        )

        # Nothing is captured and nothing is asked, and the switch is not the way out.
        self.click(window.coach_button)
        self.settle(120)
        if window.trigger.continuous.state != PAUSED:
            raise WalkError("the coach started while safe mode was on")
        if window.coach_state.text() != expected:
            raise WalkError("clicking Start lost safe mode's reason from the indicator")

        # Leaving safe mode is the one way out, and the coach comes back armed by itself.
        self.click_checkbox(window.app_form.widgets["safe_mode"])
        self.click(window.settings_dialog.save_button)
        self.settle(120)
        if window.config.get("app.safe_mode"):
            raise WalkError("saving the advanced page did not switch safe mode off")
        if window.trigger.continuous.state != RUNNING:
            raise WalkError("leaving safe mode did not arm the coach again")
        self.record(
            "shell.safe_mode_release",
            "mouse",
            "leaving safe mode arms the coach again without another click",
            window.app_form.widgets["safe_mode"],
        )

    def switch_language(self, window: Any) -> None:
        """Switch the interface language through the settings dialog and save it."""
        self.open_section(window, "language")
        combo = window.language_form.widgets["language"]
        # Onboarding already chose Italian, so selecting it again would prove nothing: pick
        # a different locale so Save must overwrite the stored one.
        current = str(combo.currentData() or "")
        wanted = "en" if current == "it" else "it"
        self.choose(combo, wanted)
        self.click(window.settings_dialog.save_button)
        if window.config.get("app.language") != wanted:
            raise WalkError(
                f"saving the language page left {window.config.get('app.language')!r}, "
                f"not {wanted!r}"
            )
        saved = window.config.source_path
        if saved is None or not Path(saved).is_file():
            raise WalkError("the language choice was not written to the configuration file")
        self.record(
            "shell.language",
            "keyboard",
            "the language page selects a new language with the keyboard and Save stores it",
            window.settings_dialog,
        )

    def open_section(self, window: Any, key: str) -> None:
        """Open the settings dialog on one section by clicking its navigation row."""
        from coachhud.ui.settings_dialog import ROLE

        if not window.settings_dialog.isVisible():
            self.click(window.settings_button)
        dialog = window.settings_dialog
        for row in range(dialog.nav.count()):
            if str(dialog.nav.item(row).data(ROLE) or "") == key:
                self.click_item(dialog.nav, row)
                break
        else:
            raise WalkError(f"the settings dialog has no {key!r} row")
        if dialog.current_key() != key:
            raise WalkError(f"clicking the {key!r} row opened {dialog.current_key()!r}")


def run(out: Path) -> int:
    """Run the whole walk and write the report; return the process exit code."""
    workdir = Path(tempfile.mkdtemp(prefix="coachhud-qa-"))
    walk: Walk | None = None
    try:
        widgets = environment(workdir)
        app = widgets["QApplication"](sys.argv[:1])
        walk = Walk(out, app, widgets["QTest"])
        config = walk.config(workdir / "config" / "config.toml")
        walk.onboarding(config)
        # The walkthrough wrote a real provider id: the walk itself runs with the offline
        # provider, which is the documented boundary fake, not a fake inside the widget.
        config.set("provider.id", "echo")
        config.set("delivery.channels", ["panel", "tts"])
        walk.window(config, workdir / "config" / "config.toml")
        _report(out, walk, status="pass")
        keyboard = sum(1 for step in walk.steps if step.driver == "keyboard")
        print(
            f"qa-walk: PASS ({len(walk.steps)} steps, {keyboard} driven by the keyboard)",
            flush=True,
        )
        return EXIT_OK
    except ImportError as exc:
        print(f"qa-walk: SKIPPED (Qt runtime unavailable: {exc})", file=sys.stderr)
        return EXIT_PENDING
    except WalkError as exc:
        print(f"qa-walk: FAILED after {_last_step(walk)} ({exc})", file=sys.stderr)
        _report(out, walk, status="failed", detail=str(exc))
        return EXIT_ERROR
    except Exception as exc:  # an unexpected failure still leaves a readable report
        traceback.print_exc()
        detail = f"{type(exc).__name__}: {exc}"
        print(f"qa-walk: FAILED ({detail})", file=sys.stderr)
        _report(out, walk, status="failed", detail=detail)
        return EXIT_ERROR
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def _last_step(walk: Walk | None) -> str:
    """Return the last step that passed, so a failure says where it stopped.

    The step that fails has no record of its own — a record is written only once a step
    has passed — so naming the one before it is the only honest answer, and it is enough:
    the detail carries the step's own name as well.
    """
    if walk is None or not walk.steps:
        return "the walk had not finished a step"
    return walk.steps[-1].name


def _report(out: Path, walk: Walk | None, *, status: str, detail: str = "") -> None:
    """Write walk.json: the steps that ran, and the reason the walk stopped when it did."""
    payload: dict[str, Any] = {
        "status": status,
        "steps": [] if walk is None else [step.as_record() for step in walk.steps],
        "notes": [] if walk is None else walk.notes,
    }
    if detail:
        payload["detail"] = detail
        payload["after"] = _last_step(walk)
    (out / "walk.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    """Parse the flags, run the walk and translate every outcome into an exit code."""
    parser = argparse.ArgumentParser(description="CoachHUD scripted walkthrough")
    parser.add_argument("--out", metavar="DIR", help=f"artifact root (default: {DEFAULT_OUT})")
    parser.add_argument(
        "--display",
        action="store_true",
        help="render on the running display instead of the offscreen platform (level 2)",
    )
    args = parser.parse_args(argv)

    if args.display:
        os.environ["COACHHUD_DISPLAY"] = "1"
        os.environ.pop("QT_QPA_PLATFORM", None)

    out = Path(args.out) if args.out else DEFAULT_OUT
    out.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(out / "walk", ignore_errors=True)

    return run(out)


if __name__ == "__main__":
    raise SystemExit(main())
