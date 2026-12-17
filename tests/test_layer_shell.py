"""The Wayland layer-shell overlay: selection, fallback and pure rendering."""

from __future__ import annotations

from coachhud.config import Config
from coachhud.delivery import transport
from coachhud.delivery.layer_shell import (
    LayerShellPresenter,
    LayerShellUnavailable,
    anchor_mask,
    render_panel_image,
)
from coachhud.theme import surface_theme


def test_the_layer_shell_path_is_chosen_only_when_binding_and_compositor_agree(
    monkeypatch,
) -> None:
    assert transport.overlay_backend("x11") == "frameless"
    monkeypatch.setattr(transport, "layer_shell_available", lambda: True)
    monkeypatch.setattr(transport, "compositor_advertises_layer_shell", lambda: True)
    assert transport.overlay_backend("wayland") == "layer-shell"
    described = transport.overlay_transport("wayland")
    assert described.startswith("frameless click-through window, anchored")
    assert "layer shell" in described


def test_a_compositor_without_zwlr_layer_shell_keeps_the_frameless_fallback(monkeypatch) -> None:
    monkeypatch.setattr(transport, "layer_shell_available", lambda: True)
    monkeypatch.setattr(transport, "compositor_advertises_layer_shell", lambda: False)
    assert transport.overlay_backend("wayland") == "frameless"
    described = transport.overlay_transport("wayland")
    assert "frameless click-through window" in described
    assert "placement decided by the compositor" in described
    assert "zwlr_layer_shell_v1" in described
    assert "no [layer-shell] binding installed" not in described


def test_a_failing_compositor_probe_is_a_fallback_and_never_an_exception(monkeypatch) -> None:
    monkeypatch.setattr(transport, "layer_shell_available", lambda: True)

    def _boom() -> bool:
        raise RuntimeError("no wayland socket")

    monkeypatch.setattr(transport, "compositor_advertises_layer_shell", _boom)
    assert transport.overlay_backend("wayland") == "frameless"


def test_the_binding_probe_is_a_boolean_and_never_raises() -> None:
    assert isinstance(transport.layer_shell_available(), bool)
    assert isinstance(transport.compositor_advertises_layer_shell(), bool)
    if not transport.layer_shell_available():
        assert transport.layer_shell_protocol() is None


def test_the_presenter_refuses_to_invent_a_surface_without_the_binding() -> None:
    if transport.layer_shell_available():
        return
    config = Config.defaults()
    try:
        LayerShellPresenter(config)
    except LayerShellUnavailable as exc:
        assert str(exc)
    else:  # pragma: no cover - only when the optional extra is installed
        raise AssertionError("the presenter started without any layer-shell binding")


def test_the_router_falls_back_to_the_qt_panel_when_the_presenter_cannot_start(
    monkeypatch,
) -> None:
    from coachhud.delivery import layer_shell as layer_shell_module
    from coachhud.delivery.panel import AnswerPanel
    from coachhud.delivery.router import PanelChannel

    config = Config.defaults()
    monkeypatch.setattr(transport, "overlay_backend", lambda display=None: "layer-shell")

    def _fail(*_args, **_kwargs):
        raise LayerShellUnavailable("test failure")

    monkeypatch.setattr(layer_shell_module, "LayerShellPresenter", _fail)
    channel = PanelChannel(config)
    try:
        widget = channel.widget()
        assert isinstance(widget, AnswerPanel)
    finally:
        channel.close()


def test_anchor_names_map_to_the_protocol_edges() -> None:
    assert anchor_mask("top-left") == 1 | 4
    assert anchor_mask("top-right") == 1 | 8
    assert anchor_mask("bottom-left") == 2 | 4
    assert anchor_mask("bottom-right") == 2 | 8
    assert anchor_mask("top-center") == 1 | 4 | 8
    assert anchor_mask("bottom-center") == 2 | 4 | 8


def test_the_anchored_panel_renders_plain_text_with_the_theme_tokens() -> None:
    config = Config.defaults()
    theme, _warning = surface_theme("coachhud-dark", "")
    image = render_panel_image(config, theme, "Turn left at the arch", 440)
    assert image.size[0] == 440
    assert image.size[1] > 28
    centre = image.getpixel((image.size[0] // 2, image.size[1] // 2))
    assert centre[3] > 0
