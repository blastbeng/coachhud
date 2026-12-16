"""Picker state without Qt: the list, the filter, the selection.

Keeping this out of the dialog means the OBS-style picker's behaviour — what is
listed, what is selected, which region is highlighted — is testable on a machine
without the Qt runtime libraries.
"""

from __future__ import annotations

from collections.abc import Iterable

from coachhud.capture.identity import Identity, is_own_window
from coachhud.capture.targets import Target


class PickerModel:
    """The window list the user sees, with a filter and one selection."""

    def __init__(self, targets: Iterable[Target] = ()) -> None:
        self._hidden_own = 0
        self._targets: list[Target] = self._keep(targets)
        self._filter = ""
        self._selected_handle = ""

    def _keep(self, targets: Iterable[Target]) -> list[Target]:
        """Return the targets the user may attach, dropping this app's own windows.

        The probe drops the same windows from its candidate list through the same
        ``is_own_window`` rule: attaching CoachHUD to itself feeds the overlay back into
        the model and produces advice about advice. A silent omission would read as a
        missing window, so the count is kept for the status line.
        """
        kept: list[Target] = []
        hidden = 0
        for target in targets:
            if is_own_window(target):
                hidden += 1
                continue
            kept.append(target)
        self._hidden_own = hidden
        return kept

    @property
    def hidden_own(self) -> int:
        """Return how many of this app's own windows were kept out of the list."""
        return self._hidden_own

    @property
    def targets(self) -> tuple[Target, ...]:
        """Return every window currently listed, in enumeration order."""
        return tuple(self._targets)

    @property
    def filter_text(self) -> str:
        """Return the current filter text."""
        return self._filter

    def set_targets(self, targets: Iterable[Target]) -> None:
        """Replace the list, keeping the selection only when it still exists."""
        self._targets = self._keep(targets)
        if self._selected_handle not in {target.handle for target in self._targets}:
            self._selected_handle = ""

    def set_filter(self, text: str) -> None:
        """Filter by title, process, class or handle, case-insensitively."""
        self._filter = text.strip()

    def visible(self) -> list[Target]:
        """Return the targets that pass the current filter."""
        if not self._filter:
            return list(self._targets)
        needle = self._filter.casefold()
        return [
            target
            for target in self._targets
            if needle in target.title.casefold()
            or needle in target.process.casefold()
            or needle in target.window_class.casefold()
            or needle in target.handle.casefold()
        ]

    def select(self, handle: str) -> bool:
        """Select a window by handle; return False when it is not listed."""
        if not any(target.handle == handle for target in self._targets):
            return False
        self._selected_handle = handle
        return True

    def select_first_visible(self) -> Target | None:
        """Select and return the first visible window, useful after a refresh."""
        visible = self.visible()
        if not visible:
            self._selected_handle = ""
            return None
        self._selected_handle = visible[0].handle
        return visible[0]

    def clear_selection(self) -> None:
        """Forget the current selection."""
        self._selected_handle = ""

    def selected(self) -> Target | None:
        """Return the selected window, or None."""
        for target in self._targets:
            if target.handle == self._selected_handle:
                return target
        return None

    def highlight_box(self) -> dict[str, int] | None:
        """Return the screen rectangle to outline for the selected window."""
        target = self.selected()
        if target is None:
            return None
        return {
            "left": target.left,
            "top": target.top,
            "width": target.width,
            "height": target.height,
        }

    def identity(self) -> Identity | None:
        """Return what the picker would store for the selected window."""
        target = self.selected()
        return None if target is None else Identity.from_target(target)

    def counts(self) -> tuple[int, int]:
        """Return ``(visible, total)`` so a caller can render its own status line.

        The dialog needs the numbers with translated words around them; this method gives
        the numbers and nothing else, so the English sentence below is not the only option.
        """
        return len(self.visible()), len(self._targets)

    def summary(self) -> str:
        """Return a one-line status describing the list and the selection."""
        visible = len(self.visible())
        total = len(self._targets)
        selected = self.selected()
        state = f"selected: {selected.label}" if selected else "nothing selected"
        line = f"{visible} of {total} window(s), {state}"
        if self._hidden_own:
            line += f" ({self._hidden_own} hidden: this app)"
        return line


__all__ = ["PickerModel"]
