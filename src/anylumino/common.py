from __future__ import annotations

from collections.abc import Callable
import hashlib
import sys
from collections.abc import Iterable
from collections.abc import Mapping
from datetime import date
from datetime import datetime
from datetime import time
from functools import cache
from pathlib import Path
from typing import Any

import anywidget


PACKAGE_DIR = Path(__file__).resolve().parent
STATIC_DIR = PACKAGE_DIR / "static"


class ActivationCallbacks:
    """Shared activation callback registration for anylumino widgets.

    Every anylumino widget family registers Python callbacks the same way:
    ``on_click(callback)`` runs for each frontend activation, and
    ``on_action(callback)`` runs only for activations that carry a value, such
    as a chosen menu item or a changed control value. Both accept
    ``remove=True`` to unregister the same callable.

    Event widgets such as buttons and menus notify from a frontend message.
    Value widgets notify from a ``value`` trait change through
    ``_notify_value_change``, so the callbacks also run when Python assigns
    ``value``. Use ``traitlets.link`` or ``observe`` to keep sibling widgets in
    sync; callbacks are for reacting to activations, not for mirroring state.
    """

    def _init_callbacks(self) -> None:
        self._click_callbacks: list[Callable[..., None]] = []
        self._action_callbacks: list[Callable[..., None]] = []

    def _register_callbacks(
        self,
        callbacks: Iterable[Callable[..., None]] | None = None,
        action_callbacks: Iterable[Callable[..., None]] | None = None,
    ) -> None:
        for callback in callbacks or ():
            self.on_click(callback)

        for callback in action_callbacks or ():
            self.on_action(callback)

    def on_click(self, callback: Callable[..., None], remove: bool = False) -> None:
        """Register or unregister a callback for activations."""
        if remove:
            self._click_callbacks = [item for item in self._click_callbacks if item is not callback]

            return

        self._click_callbacks.append(callback)

    def on_action(self, callback: Callable[..., None], remove: bool = False) -> None:
        """Register or unregister a callback for activations that carry a value."""
        if remove:
            self._action_callbacks = [item for item in self._action_callbacks if item is not callback]

            return

        self._action_callbacks.append(callback)

    def _notify_action(self, value: Any) -> None:
        for callback in list(self._action_callbacks):
            callback(self, value)

    def _notify_click(self) -> None:
        for callback in list(self._click_callbacks):
            callback(self)

    def _notify_value_change(self, change: dict[str, Any]) -> None:
        self._notify_action(change["new"])
        self._notify_click()


class LazyStaticAsset:
    def __init__(self, path: Path) -> None:
        self._path = path

    def __str__(self) -> str:
        return self.read_bytes().decode("utf-8")

    def read_bytes(self) -> bytes:
        try:
            return self._path.read_bytes()
        except FileNotFoundError as exc:
            msg = f"anylumino static asset is missing: {self._path}. Run `npm run build`."
            raise FileNotFoundError(msg) from exc


def static_asset(filename: str) -> Path | LazyStaticAsset:
    path = STATIC_DIR / filename
    if path.is_file():
        return path

    return LazyStaticAsset(path)


BUNDLE_REQUEST = "anylumino-bundle"
# Bundles this kernel has sent to the page unasked.
_sent_bundles: set[Path] = set()


class SharedBundleWidget(anywidget.AnyWidget):
    """anywidget base whose frontend bundle loads once per page.

    anywidget syncs ``_esm`` to every widget model and imports each copy as its
    own module, so a large bundle would cost its full size in every widget. The
    ``_esm`` of these widgets is a small loader built next to the bundle, and a
    page imports the bundle once. The first widget of a kernel sends it unasked
    in an ``anylumino-bundle`` message, so widgets render while cells still run;
    a page that misses that message, such as a reloaded one, requests the bundle.
    In marimo every page requests it.
    Subclasses set ``_esm`` to the loader, ``_bundle`` to the gzip file of the
    bundle it loads, which travels compressed, and ``_css`` to the stylesheet
    that the bundle carries. The loader puts that stylesheet on the page, so the
    ``_css`` of their models is empty, and CSS set on one widget applies on top
    of it. A further subclass that sets its own ``_css`` or ``_esm`` syncs
    ``_css`` as any anywidget does, and so does a widget given its own
    ``_anywidget_id``.
    """

    _bundle: Path | LazyStaticAsset

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        # A caller who names the `<style>` of a widget gets `_css` synced into it, as anywidget does.
        if hasattr(type(self), "_css") and "_anywidget_id" not in kwargs:
            kwargs["_anywidget_id"] = css_id(type(self))
            if _stylesheet_in_bundle(type(self)):
                kwargs.setdefault("_css", "")
        super().__init__(*args, **kwargs)
        self.on_msg(self._send_bundle)
        # A missing bundle is reported when a page asks for it. marimo drops a message that
        # precedes its view, so it would get the unasked bundle twice.
        if isinstance(self._bundle, Path) and self._bundle not in _sent_bundles and not _in_marimo_notebook():
            _sent_bundles.add(self._bundle)
            self._send_bundle_code()

    def _send_bundle(self, _widget: object, content: dict[str, Any], _buffers: object) -> None:
        if content.get("type") == BUNDLE_REQUEST:
            self._send_bundle_code()

    def _send_bundle_code(self) -> None:
        self.send({"type": BUNDLE_REQUEST}, buffers=[self._bundle.read_bytes()])


def _in_marimo_notebook() -> bool:
    marimo = sys.modules.get("marimo")
    return marimo is not None and marimo.running_in_notebook()


@cache
def _stylesheet_in_bundle(cls: type) -> bool:
    """Whether the frontend bundle of ``cls`` puts its ``_css`` on the page.

    That holds while ``_esm`` and ``_css`` both come from a class that names the
    bundle: another frontend would not add the stylesheet, and another
    stylesheet is not in the bundle.
    """
    return all("_bundle" in vars(next(base for base in cls.__mro__ if name in vars(base))) for name in ("_esm", "_css"))


@cache
def css_id(cls: type) -> str:
    """Name the page ``<style>`` that holds the CSS of ``cls``.

    anywidget writes a widget's ``_css`` into one ``<style>`` per
    ``_anywidget_id``, which defaults to the class name, so every class that
    shares a stylesheet would add its own copy. Each copy multiplies the cost
    of every style recalculation of the page: with ten copies of the Astryx
    CSS, a page of typeset math took a second to restyle after each kernel
    status change. Naming the tag after the CSS content keeps one copy. A
    bundle's loader takes the name as the sign that a widget uses the
    stylesheet of the bundle.
    """
    return f"anylumino-css-{hashlib.sha256(str(cls._css).encode()).hexdigest()[:16]}"


def json_value(value: Any) -> Any:
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()

    if isinstance(value, tuple):
        return [json_value(item) for item in value]

    if isinstance(value, list):
        return [json_value(item) for item in value]

    return value


def options_tuple(options: Iterable[Any] | None) -> tuple[Any, ...]:
    if options is None:
        return ()

    if isinstance(options, Mapping):
        return tuple((str(label), json_value(value)) for label, value in options.items())

    normalized = []
    for option in options:
        if isinstance(option, (list, tuple)) and len(option) == 2:
            label, value = option
            normalized.append((str(label), json_value(value)))
        else:
            normalized.append(json_value(option))

    return tuple(normalized)


def option_value(option: Any) -> Any:
    if isinstance(option, (list, tuple)) and len(option) == 2:
        return option[1]

    return option
