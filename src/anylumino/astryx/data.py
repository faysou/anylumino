"""Astryx data-display and feedback widgets."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from collections.abc import Iterable
from collections.abc import Mapping
from datetime import datetime
from threading import Lock
from threading import RLock
from typing import Any
from uuid import uuid4
from weakref import WeakSet

import traitlets as t
from IPython import get_ipython
from anylumino.enums import choice
from anylumino.enums import optional_choice

from ..components import ComponentWidget
from ..tabulator import DeltaOp
from .base import Widget
from .base import _clean_props
from .base import _clean_value
from .base import _named_props
from .base import _table_columns
from .base import _table_row_ids
from .base import _table_rows
from .enums import Autolink
from .enums import AvatarSize
from .enums import BannerStatus
from .enums import CitationStyle
from .enums import CompactDensity
from .enums import CompactSize
from .enums import Container
from .enums import ContentAlign
from .enums import Density
from .enums import Display
from .enums import FontWeight
from .enums import IconColor
from .enums import IconSize
from .enums import IndicatorKind
from .enums import IndicatorState
from .enums import PaginationVariant
from .enums import Selects
from .enums import Size
from .enums import SortDirection
from .enums import SpinnerShade
from .enums import StatusVariant
from .enums import TableDividers
from .enums import TextColor
from .enums import TextOverflow
from .enums import TextSize
from .enums import TextType
from .enums import TimerFormat
from .enums import TimestampFormat
from .enums import ToastPosition
from .enums import ToastType
from .enums import TokenColor
from .enums import VerticalAlign


TABLE_SNAPSHOT = "table-snapshot"
TABLE_DELTA = "table-delta"
# Seconds a table with changed rows waits, outside a cell's end, before it sends its whole state.
TABLE_STATE_DELAY = 1.0

# Tables whose synced state is older than their rows.
_stale_tables: WeakSet[Table] = WeakSet()
_stale_lock = Lock()
# The one pending timer: the token it fires with and the loop that runs it.
_state_timer: tuple[object, asyncio.AbstractEventLoop] | None = None


def _send_stale_tables() -> None:
    with _stale_lock:
        tables = list(_stale_tables)
        _stale_tables.clear()

    for table in tables:
        table.send_state("props")


def _send_stale_tables_on_timer(token: object) -> None:
    global _state_timer
    with _stale_lock:
        # A timer of a stopped loop fires late, after another replaced it.
        if _state_timer is None or _state_timer[0] is not token:
            return

        _state_timer = None

    _send_stale_tables()


def _props_with_revision(props: Mapping[str, Any], table: Table) -> dict[str, Any]:
    return {**props, "revision": table._revision}


class Table(Widget):
    """Render a data-driven Astryx table for notebook use.

    Examples
    --------
    ```python
    ax.Table(
        [{"symbol": "AAPL", "qty": 120, "pnl": 312.4}, {"symbol": "MSFT", "qty": -40, "pnl": -86.0}],
        {"symbol": "Symbol", "qty": "Qty", "pnl": "P&L"},
    )
    ```

    Parameters
    ----------
    rows : Iterable[Any], default ()
        Rows or records rendered by the component.
    columns : Iterable[Any] | Mapping[str, Any] | None
        Grid or table column definition.
    row_key : str | None, default 'id'
        Row id field. Use ``None`` to generate notebook-local row ids.
    selected : Iterable[Any], default ()
        Initially selected row ids.
    selects : Selects | str, default ''
        Selection mode. Use ``""`` for no checkbox column.
    sortable : bool, default False
        Whether table columns should be sortable by default.
    sort_key : str, default ''
        Initially sorted table column key.
    sort_direction : SortDirection | str, default ''
        Initial sort direction. Use ``""`` for unsorted.
    select_all_label : str, default 'Select all rows'
        Accessible label for the select-all checkbox.
    width : int | float | str | None
        CSS width. Numbers are normalized by anylumino where supported.
    height : int | float | str | None
        CSS height. Numbers are normalized by anylumino where supported.
    density : Density | str | None, default None
        Compact, balanced, or spacious row density.
    dividers : TableDividers | str | None, default None
        Row, column, grid, or no divider treatment.
    striped : bool | None, default None
        Whether alternating rows receive a background wash.
    hover : bool | None, default None
        Whether rows highlight on pointer hover.
    vertical_align : VerticalAlign | str | None, default None
        Body-cell vertical alignment.
    text_overflow : TextOverflow | str | None, default None
        Wrap or truncate overflowing cell text.
    **props : Any
        JSON-safe Table props forwarded to Astryx. See the ``Astryx Props`` section below.

    Astryx Props
    ------------
    JSON-safe Table props forwarded to Astryx.

    Supported Astryx props include:

    - ``data`` (T[]): Array of data items to render as rows. T must extend Record<string, unknown>
      (use 'interface MyRow extends Record<string, unknown>' for custom types).
    - ``columns`` (TableColumn<T>[]): Column definitions: each column has {key, header, width?,
      align?, renderCell?}. The 'header' field sets the column heading text. If omitted, columns
      are auto-generated from data object keys.
    - ``idKey`` ((keyof T & string) or ((item: T) => string or number)): Row key for React
      reconciliation. Pass a property name string or a function. Falls back to row index if
      omitted.
    - ``density`` ('compact' or 'balanced' or 'spacious'): Row density controlling cell padding and
      font size.
    - ``dividers`` ('rows' or 'columns' or 'grid' or 'none'): Divider style rendered between cells.
    - ``isStriped`` (boolean): Applies a background wash to even-numbered rows.
    - ``hasHover`` (boolean): Applies a hover highlight background to rows on pointer devices.
    - ``verticalAlign`` ('middle' or 'top' or 'bottom'): Vertical alignment for body row cells.
      Controls 'vertical-align' on the '<td>' elements.
    - ``textOverflow`` ('wrap' or 'truncate'): How body cell text behaves when it exceeds the column
      width. 'wrap' lets text wrap and the row grow taller; 'truncate' clips with an ellipsis
      (default-rendered cells show a tooltip on hover when truncated). Header cells always
      truncate.
    - ``children`` (ReactNode): Children mode: render TableRow/TableCell directly instead of using
      data-driven rendering.
    - ``xstyle`` (StyleXStyles): StyleX styles for layout customization (margins, positioning,
      sizing). Must be a stylex.create() value: not an inline style object like style={{}}.

    Props typed as React nodes, render functions, event handlers, refs, or StyleX styles are
    documented for Astryx parity but cannot be serialized directly from Python unless the
    wrapper adapts them.

    See Astryx component docs: <https://astryx.atmeta.com/components/Table>.

    Notes
    -----
    Row checkbox selection is optional. Leave ``selects`` empty for no checkbox column, use ``"single"`` or ``"multiple"`` to enable selection.

    Python holds the rows, and ``props["rows"]`` is that list. ``update_rows``,
    ``add_rows``, ``append_row``, ``prepend_row``, ``remove_row``, and an
    ``update_row`` that keeps the row id change the list in place, send only the
    changed rows to the browser, and do not notify observers of ``props``.
    ``set_rows``, or assigning ``props`` with ``rows``, replaces every row.
    Assigning ``props`` without ``rows`` keeps them.

    The synced state, which saved and exported notebooks keep, gets every row
    once at the end of a cell that changed rows. Rows changed outside a cell
    reach it within a second, or, while a cell blocks the kernel's event loop,
    when that cell ends."""

    props = t.Dict(default_value={}).tag(sync=True, to_json=_props_with_revision)
    selected = t.List(t.Unicode(), default_value=[]).tag(sync=True)
    selects = t.Unicode("").tag(sync=True)
    sort_key = t.Unicode("").tag(sync=True)
    sort_direction = t.Unicode("").tag(sync=True)
    sortable = t.Bool(False).tag(sync=True)
    select_all_label = t.Unicode("Select all rows").tag(sync=True)

    def __init__(
        self,
        rows: Iterable[Any] = (),
        columns: Iterable[Any] | Mapping[str, Any] | None = None,
        *,
        row_key: str | None = "id",
        selected: Iterable[Any] = (),
        selects: Selects | str = "",
        sortable: bool = False,
        sort_key: str = "",
        sort_direction: SortDirection | str = "",
        select_all_label: str = "Select all rows",
        width: int | float | str | None = None,
        height: int | float | str | None = None,
        density: Density | str | None = None,
        dividers: TableDividers | str | None = None,
        striped: bool | None = None,
        hover: bool | None = None,
        vertical_align: VerticalAlign | str | None = None,
        text_overflow: TextOverflow | str | None = None,
        **props: Any,
    ) -> None:
        vertical_align = optional_choice(vertical_align, VerticalAlign, "vertical_align")
        text_overflow = optional_choice(text_overflow, TextOverflow, "text_overflow")
        sort_direction = choice(sort_direction, SortDirection, "sort_direction")
        selects = choice(selects, Selects, "selects")
        dividers = optional_choice(dividers, TableDividers, "dividers")
        density = optional_choice(density, Density, "density")
        row_list = list(rows)
        column_list = _table_columns(columns, row_list)
        self._row_key = row_key or "__row_id"
        self._rows = _table_rows(row_list, column_list, self._row_key)
        self._revision = 0
        # Rows, their revision, and the messages that carry them change together,
        # also when a background thread changes the table.
        self._lock = RLock()
        try:
            self._loop = asyncio.get_running_loop()
        except RuntimeError:
            self._loop = None
        super().__init__(
            "Table",
            props=_named_props(
                props,
                columns=column_list,
                idKey=self._row_key,
                density=density,
                dividers=dividers,
                isStriped=striped,
                hasHover=hover,
                verticalAlign=vertical_align,
                textOverflow=text_overflow,
            ),
            selected=[str(item) for item in selected],
            selects=selects,
            sortable=sortable,
            sort_key=sort_key,
            sort_direction=sort_direction,
            select_all_label=select_all_label,
            width=width,
            height=height,
        )
        self._selection_callbacks: list[Callable[[Table], None]] = []
        self._sort_callbacks: list[Callable[[Table], None]] = []

    @property
    def rows(self) -> list[dict[str, Any]]:
        """Current normalized Astryx table rows."""

        return list(self._rows)

    @property
    def columns(self) -> list[dict[str, Any]]:
        """Current Astryx table column definitions.

        Assigning keys, labels, or column mappings, as `set_rows` takes them,
        replaces the columns and keeps the rows.
        """

        return list(self.props.get("columns", []))

    @columns.setter
    def columns(self, columns: Iterable[Any] | Mapping[str, Any]) -> None:
        self.set_rows(self.rows, columns=columns)

    @property
    def row_key(self) -> str:
        """Current row id property used by Astryx Table."""

        return str(self.props.get("idKey", self._row_key))

    def set_rows(
        self,
        rows: Iterable[Any],
        *,
        columns: Iterable[Any] | Mapping[str, Any] | None = None,
        row_key: str | None = None,
    ) -> None:
        """Replace table rows from raw row mappings, sequences, or scalar values."""
        row_list = list(rows)
        next_row_key = self._row_key if row_key is None else row_key or "__row_id"
        column_list = (
            _table_columns(columns, row_list)
            if columns is not None or not self.columns
            else self.columns
        )
        normalized = _table_rows(row_list, column_list, next_row_key)
        self._row_key = next_row_key
        self._set_table_props(
            columns=column_list,
            idKey=self._row_key,
            rows=normalized,
        )
        self._drop_missing_selection()

    def update_rows(self, rows: Iterable[Mapping[str, Any]]) -> None:
        """Update existing rows by row id, merging the given fields.

        Raises
        ------
        ValueError
            If a row lacks the row key.
        KeyError
            If no row has a given row id. Nothing changes in either case.
        """
        updates = []
        for row in rows:
            if self.row_key not in row:
                raise ValueError(f"row lacks the row key {self.row_key!r}: {row!r}")

            updates.append(_clean_value(row))

        with self._lock:
            positions = {str(row.get(self.row_key)): index for index, row in enumerate(self._rows)}
            for row in updates:
                if str(row[self.row_key]) not in positions:
                    raise KeyError(f"table row not found: {row[self.row_key]}")

            if not updates:
                return

            for row in updates:
                index = positions[str(row[self.row_key])]
                self._rows[index] = {**self._rows[index], **row}

            self._send_delta(DeltaOp.UPDATE, rows=updates)

    def add_rows(self, rows: Iterable[Any], *, top: bool = False) -> None:
        """Append raw rows, or prepend them with ``top=True``.

        Raises
        ------
        ValueError
            If a row id is already taken; nothing changes.
        """
        row_list = list(rows)
        if row_list:
            with self._lock:
                self._add_rows(self._normalize_new_rows(row_list), top=top)

    def append_row(self, row: Any, *, row_key: str | None = None) -> str:
        """Append one raw row and return its normalized row id."""
        with self._lock:
            normalized = self._normalize_new_rows([row], row_key)
            self._add_rows(normalized, top=False)

        return str(normalized[0][self.row_key])

    def prepend_row(self, row: Any, *, row_key: str | None = None) -> str:
        """Prepend one raw row and return its normalized row id."""
        with self._lock:
            normalized = self._normalize_new_rows([row], row_key)
            self._add_rows(normalized, top=True)

        return str(normalized[0][self.row_key])

    def update_row(self, row_value: Any, values: Any) -> None:
        """Update cells by row id, preserving selection if the id changes.

        Row ids must remain unique after conversion to strings. An invalid
        update raises ``ValueError`` without changing rows or selection.
        """
        with self._lock:
            target = str(row_value)
            next_rows = []
            next_id = target
            updated = None
            for row in self.rows:
                if str(row.get(self.row_key)) != target:
                    next_rows.append(row)
                    continue

                updated = self._updated_row(row, values)
                next_id = str(updated[self.row_key])
                next_rows.append(updated)

            if updated is None:
                msg = f"table row not found: {target}"
                raise KeyError(msg)

            _table_row_ids(next_rows, self.row_key)
            with self.hold_sync(), self.hold_trait_notifications():
                # A view finds an updated row by its id, so a new id takes every row.
                if next_id == target:
                    self._rows[:] = next_rows
                    self._send_delta(DeltaOp.UPDATE, rows=[updated])
                else:
                    self._set_table_props(rows=next_rows)

                self.selected = [next_id if item == target else item for item in self.selected]

    def remove_row(self, row_value: Any) -> None:
        """Remove an existing row by row id."""
        target = str(row_value)
        with self._lock:
            removed = [row[self.row_key] for row in self._rows if str(row.get(self.row_key)) == target]
            if not removed:
                msg = f"table row not found: {target}"
                raise KeyError(msg)

            self._rows[:] = [row for row in self._rows if str(row.get(self.row_key)) != target]
            self._send_delta(DeltaOp.DELETE, ids=removed)

        if target in self.selected:
            self.selected = [item for item in self.selected if item != target]

    def on_select(
        self,
        callback: Callable[[Table], None],
        remove: bool = False,
    ) -> None:
        """Register or unregister a callback for table selection changes."""
        if remove:
            self._selection_callbacks = [
                item for item in self._selection_callbacks if item is not callback
            ]

            return

        self._selection_callbacks.append(callback)

    def on_sort(
        self,
        callback: Callable[[Table], None],
        remove: bool = False,
    ) -> None:
        """Register or unregister a callback for table sort changes."""
        if remove:
            self._sort_callbacks = [
                item for item in self._sort_callbacks if item is not callback
            ]

            return

        self._sort_callbacks.append(callback)

    def _normalize_new_rows(
        self, rows: list[Any], row_key: str | None = None
    ) -> list[dict[str, Any]]:
        if row_key is not None:
            self._row_key = row_key or "__row_id"
            self._set_table_props(idKey=self._row_key)

        columns = self.columns
        if not columns:
            columns = _table_columns(None, rows)
            self._set_table_props(columns=columns)

        taken = {str(existing.get(self._row_key)) for existing in self._rows}
        next_index = len(self._rows)
        normalized_rows = []
        for row in rows:
            normalized = _table_rows([row], columns, self._row_key)[0]
            # A row without its own id gets the next index no row uses, of the type
            # the table gives generated ids: a number for mappings, a string otherwise.
            if not (isinstance(row, Mapping) and self._row_key in row):
                while str(next_index) in taken:
                    next_index += 1

                generated = normalized[self._row_key]
                normalized[self._row_key] = next_index if isinstance(generated, int) else str(next_index)

            row_value = str(normalized.get(self._row_key))
            if row_value in taken:
                msg = f"table row already exists: {row_value}"
                raise ValueError(msg)

            taken.add(row_value)
            normalized_rows.append(normalized)

        return normalized_rows

    def _add_rows(self, rows: list[dict[str, Any]], *, top: bool) -> None:
        position = 0 if top else len(self._rows)
        self._rows[position:position] = rows
        self._send_delta(DeltaOp.ADD, top=top, rows=rows)

    def send_state(self, key: str | Iterable[str] | None = None) -> None:
        with self._lock:
            super().send_state(key)

    def _send_delta(self, op: DeltaOp, **content: Any) -> None:
        self._revision += 1
        self.send({"type": TABLE_DELTA, "revision": self._revision, "op": op.value, **content})
        self._send_state_later()

    def _send_state_later(self) -> None:
        shell = get_ipython()
        if shell is not None and _send_stale_tables not in shell.events.callbacks["post_execute"]:
            shell.events.register("post_execute", _send_stale_tables)

        global _state_timer
        if self._loop is None or not self._loop.is_running():
            self.send_state("props")

            return

        with _stale_lock:
            _stale_tables.add(self)
            if _state_timer is not None and _state_timer[1].is_running():
                return

            token = object()
            _state_timer = (token, self._loop)

        # Runs when the loop is free: after the cell, or between the awaits of a running one.
        self._loop.call_soon_threadsafe(self._loop.call_later, TABLE_STATE_DELAY, _send_stale_tables_on_timer, token)

    @t.validate("props")
    def _validate_rows(self, proposal: dict[str, Any]) -> dict[str, Any]:
        props = dict(proposal["value"])
        with self._lock:
            rows = props.get("rows", self._rows)
            if rows is not self._rows and list(rows) != self._rows:
                self._rows = list(rows)
                self._revision += 1

            props["rows"] = self._rows

        return props

    def _updated_row(self, row: Mapping[str, Any], values: Any) -> dict[str, Any]:
        updated = dict(row)
        if isinstance(values, Mapping):
            source = (
                values.get("cells")
                if isinstance(values.get("cells"), Mapping)
                else values
            )
            for column in self.columns:
                key = column["key"]
                if key in source:
                    updated[key] = _clean_value(source[key])

            if self.row_key in source:
                updated[self.row_key] = _clean_value(source[self.row_key])

            return updated

        if isinstance(values, (list, tuple)):
            for index, column in enumerate(self.columns):
                if index < len(values):
                    updated[column["key"]] = _clean_value(values[index])

            return updated

        if self.columns:
            updated[self.columns[0]["key"]] = _clean_value(values)

        return updated

    def _set_table_props(self, **updates: Any) -> None:
        self.props = {**self.props, **_clean_props(updates)}

    def _drop_missing_selection(self) -> None:
        row_values = {str(row.get(self.row_key)) for row in self.rows}
        self.selected = [item for item in self.selected if item in row_values]

    def _handle_frontend_message(
        self, _widget: object, content: dict[str, Any], _buffers: object
    ) -> None:
        msg_type = content.get("type")
        if msg_type == TABLE_SNAPSHOT:
            self.send_state("props")

            return

        if msg_type == "selection":
            for callback in list(self._selection_callbacks):
                callback(self)

            return

        if msg_type == "sort":
            for callback in list(self._sort_callbacks):
                callback(self)

            return

        super()._handle_frontend_message(_widget, content, _buffers)


class EmptyState(Widget):
    """Render an Astryx empty-state message.

    Examples
    --------
    ```python
    ax.EmptyState("No rejected orders", description="Rejected orders appear here.")
    ```

    Parameters
    ----------
    title : str
        Dialog or empty-state title.
    description : str, default ''
        Supporting description text.
    heading_level : int | None, default None
        Semantic heading level.
    compact : bool | None, default None
        Whether to use reduced spacing.
    **props : Any
        JSON-safe EmptyState props forwarded to Astryx. See the ``Astryx Props`` section below.

    Astryx Props
    ------------
    JSON-safe EmptyState props forwarded to Astryx.

    Supported Astryx props include:

    - ``title`` (string; required): Primary message rendered as an <h3> heading inside the empty
      state.
    - ``description`` (string): Optional secondary text providing additional context below the
      title.
    - ``icon`` (ReactNode): Optional icon or illustration displayed above the title; rendered as
      decorative (aria-hidden="true").
    - ``actions`` (ReactNode): Optional action buttons displayed below the description, laid out
      horizontally by default and stacked vertically when isCompact is true.
    - ``headingLevel`` (1 or 2 or 3 or 4 or 5 or 6): Controls the rendered HTML heading tag (h1-h6)
      to fit the document outline.
    - ``isCompact`` (boolean): Enables the compact variant with reduced spacing for constrained
      content areas.
    - ``xstyle`` (StyleXStyles): StyleX styles for layout customization (margins, positioning,
      sizing). Must be a stylex.create() value, not an inline style object like style={{}}.

    Props typed as React nodes, render functions, event handlers, refs, or StyleX styles are
    documented for Astryx parity but cannot be serialized directly from Python unless the
    wrapper adapts them.

    See Astryx component docs: <https://astryx.atmeta.com/components/EmptyState>.
    """

    def __init__(
        self,
        title: str,
        *,
        description: str = "",
        heading_level: int | None = None,
        compact: bool | None = None,
        **props: Any,
    ) -> None:
        super().__init__(
            "EmptyState",
            props=_named_props(
                props,
                title=title,
                description=description,
                headingLevel=heading_level,
                isCompact=compact,
            ),
        )


class Banner(Widget):
    """Render an Astryx banner for prominent status messages.

    Examples
    --------
    ```python
    ax.Banner("Market data connected", status="success", description="Quotes stream from 3 venues.")
    ```

    Parameters
    ----------
    title : str
        Dialog or empty-state title.
    status : BannerStatus | str, default 'info'
        Validation or status record displayed by Astryx.
    description : str, default ''
        Supporting description text.
    dismissable : bool | None, default None
        Whether the user can dismiss the banner.
    container : Container | str | None, default None
        Card or section container presentation.
    expanded : bool | None, default None
        Whether child content starts expanded.
    action_callbacks : Iterable[Callable[[ComponentWidget, Any], None]] | None
        Python callbacks receiving the ``"dismiss"`` action identifier.
    **props : Any
        JSON-safe Banner props forwarded to Astryx. See the ``Astryx Props`` section below.

    Astryx Props
    ------------
    JSON-safe Banner props forwarded to Astryx.

    Supported Astryx props include:

    - ``status`` ('info' or 'warning' or 'error' or 'success'; required): Status type controlling
      icon and color.
    - ``title`` (ReactNode; required): Title text or ReactNode displayed in the header.
    - ``description`` (ReactNode): Description text rendered below the title in the header.
    - ``icon`` (ReactNode): Override the default status icon.
    - ``isDismissable`` (boolean): Whether the banner can be dismissed by the user.
    - ``onDismiss`` (() => void): Called when the dismiss button is clicked; banner hides itself
      regardless of whether this is provided.
    - ``endContent`` (ReactNode): Action content rendered in the header area, end-aligned. Typically
      a button or link.
    - ``container`` ('card' or 'section'): Container type: card has border-radius; section is
      full-width with no border-radius for page-level use.
    - ``children`` (ReactNode): Content rendered in the card-background area below the colored
      header.
    - ``defaultIsExpanded`` (boolean): Whether the content area (children) starts expanded. Only
      relevant when children are provided.
    - ``xstyle`` (StyleXStyles): StyleX styles for layout customization (margins, positioning,
      sizing). Must be a stylex.create() value, not an inline style object like style={{}}.

    Props typed as React nodes, render functions, event handlers, refs, or StyleX styles are
    documented for Astryx parity but cannot be serialized directly from Python unless the
    wrapper adapts them.

    See Astryx component docs: <https://astryx.atmeta.com/components/Banner>.
    """

    def __init__(
        self,
        title: str,
        *,
        status: BannerStatus | str = "info",
        description: str = "",
        dismissable: bool | None = None,
        container: Container | str | None = None,
        expanded: bool | None = None,
        action_callbacks: Iterable[Callable[[ComponentWidget, Any], None]]
        | None = None,
        **props: Any,
    ) -> None:
        status = choice(status, BannerStatus, "status")
        container = optional_choice(container, Container, "container")
        super().__init__(
            "Banner",
            label=title,
            action_callbacks=action_callbacks,
            props=_named_props(
                props,
                title=title,
                status=status,
                description=description,
                isDismissable=dismissable,
                container=container,
                defaultIsExpanded=expanded,
            ),
        )


class Pagination(Widget):
    """Page through a data set with an Astryx pagination control.

    ``value`` holds the current one-based page. When ``page_size_options`` is
    given, choosing a new page size arrives through ``on_action`` rather than
    ``value``, so the page number stays the synchronized state.

    Examples
    --------
    ```python
    ax.Pagination(2, total_items=120, page_size=20)
    ```

    Parameters
    ----------
    page : int, default 1
        Current one-based page, synchronized as ``value``.
    total_items : int | None, default None
        Total row count, used to derive the page count.
    total_pages : int | None, default None
        Explicit page count when the total row count is unknown.
    page_size : int | None, default None
        Rows per page.
    page_size_options : Iterable[int] | None, default None
        Selectable page sizes. Selecting one fires ``on_action``.
    more : bool | None, default None
        Whether more pages exist, for cursor-style paging.
    sibling_count : int | None, default None
        Page buttons shown either side of the current page.
    variant : PaginationVariant | str | None, default None
        How the pages show: numbered pages, a count, dots, or a page input.
    size : CompactSize | str | None, default None
        Control size.
    label : str, default ''
        Accessible label for the control.
    disabled : bool, default False
        Whether the component should render disabled.
    **props : Any
        JSON-safe Pagination props forwarded to Astryx.

    Notes
    -----
    See Astryx component docs: <https://astryx.atmeta.com/components/Pagination>.
    """

    def __init__(
        self,
        page: int = 1,
        *,
        total_items: int | None = None,
        total_pages: int | None = None,
        page_size: int | None = None,
        page_size_options: Iterable[int] | None = None,
        more: bool | None = None,
        sibling_count: int | None = None,
        variant: PaginationVariant | str | None = None,
        size: CompactSize | str | None = None,
        label: str = "",
        disabled: bool = False,
        **props: Any,
    ) -> None:
        size = optional_choice(size, CompactSize, "size")
        variant = optional_choice(variant, PaginationVariant, "variant")
        super().__init__(
            "Pagination",
            value=page,
            label=label,
            variant=variant or "",
            disabled=disabled,
            props=_named_props(
                props,
                totalItems=total_items,
                totalPages=total_pages,
                pageSize=page_size,
                pageSizeOptions=list(page_size_options)
                if page_size_options is not None
                else None,
                hasMore=more,
                siblingCount=sibling_count,
                size=size,
            ),
        )


class StatusDot(Widget):
    """Render an inline Astryx status indicator.

    Astryx renders a fixed 8px dot and surfaces ``label`` as ``aria-label``, so
    the label never appears as visible text. Pair the dot with a ``Text``
    widget in a horizontal ``Stack`` when the status needs a visible caption.

    Examples
    --------
    ```python
    ax.StatusDot("Connected", variant="success")
    ```

    Parameters
    ----------
    label : str
        Accessible label describing the status. Screen readers announce it; it
        is not rendered as visible text.
    variant : StatusVariant | str, default 'neutral'
        Astryx visual variant.
    pulsing : bool | None, default None
        Whether to animate the status dot.
    tooltip : str | None, default None
        Hover explanation for the status.
    **props : Any
        JSON-safe StatusDot props forwarded to Astryx. See the ``Astryx Props`` section below.

    Astryx Props
    ------------
    JSON-safe StatusDot props forwarded to Astryx.

    Supported Astryx props include:

    - ``variant`` ('success' or 'warning' or 'error' or 'accent' or 'neutral'; required): Semantic
      color variant.
    - ``label`` (string; required): Accessible label surfaced via aria-label.
    - ``isPulsing`` (boolean): Enables a pulse animation; respects prefers-reduced-motion: reduce.
    - ``tooltip`` (string): Tooltip text shown on hover to explain the status meaning.
    - ``xstyle`` (StyleXStyles): StyleX styles for layout customization (margins, positioning,
      sizing). Must be a stylex.create() value, not an inline style object like style={{}}.

    Props typed as React nodes, render functions, event handlers, refs, or StyleX styles are
    documented for Astryx parity but cannot be serialized directly from Python unless the
    wrapper adapts them.

    See Astryx component docs: <https://astryx.atmeta.com/components/StatusDot>.
    """

    def __init__(
        self,
        label: str,
        *,
        variant: StatusVariant | str = "neutral",
        pulsing: bool | None = None,
        tooltip: str | None = None,
        **props: Any,
    ) -> None:
        variant = choice(variant, StatusVariant, "variant")
        super().__init__(
            "StatusDot",
            label=label,
            variant=variant,
            props=_named_props(props, isPulsing=pulsing, tooltip=tooltip),
        )


class ProgressBar(Widget):
    """Render an Astryx progress bar.

    Examples
    --------
    ```python
    ax.ProgressBar(58, label="Backfill", variant="success", value_label=True, width=280)
    ```

    Parameters
    ----------
    value : int | float, default 0
        Synchronized component value.
    label : str
        Visible or accessible label for the component.
    variant : StatusVariant | str, default 'accent'
        Astryx visual variant.
    max : int | float | None, default None
        Maximum progress value.
    label_hidden : bool | None, default None
        Whether to visually hide the accessible label.
    value_label : bool | None, default None
        Whether to display the formatted value.
    indeterminate : bool | None, default None
        Whether progress is unknown.
    disabled : bool, default False
        Whether to render the inactive visual state.
    **props : Any
        JSON-safe ProgressBar props forwarded to Astryx. See the ``Astryx Props`` section below.

    Astryx Props
    ------------
    JSON-safe ProgressBar props forwarded to Astryx.

    Supported Astryx props include:

    - ``label`` (string; required): accessible label
    - ``value`` (number): Current value (ignored when indeterminate).
    - ``max`` (number): Maximum value.
    - ``isLabelHidden`` (boolean): Visually hide the label (remains accessible).
    - ``hasValueLabel`` (boolean): Show formatted value text (ignored when indeterminate).
    - ``formatValueLabel`` ((value: number, max: number) => string): Custom value label formatter;
      defaults to a percentage string.
    - ``variant`` ('accent' or 'success' or 'warning' or 'error' or 'neutral'): Semantic color
      variant.
    - ``isIndeterminate`` (boolean): Animated loading indicator for unknown progress.
    - ``isDisabled`` (boolean): Visually disabled state: grays out the fill and text. Use for
      canceled or inactive operations.
    - ``xstyle`` (StyleXStyles): StyleX styles for layout customization (margins, positioning,
      sizing). Must be a stylex.create() value, not an inline style object like style={{}}.

    Props typed as React nodes, render functions, event handlers, refs, or StyleX styles are
    documented for Astryx parity but cannot be serialized directly from Python unless the
    wrapper adapts them.

    See Astryx component docs: <https://astryx.atmeta.com/components/ProgressBar>.
    """

    def __init__(
        self,
        value: int | float = 0,
        *,
        label: str,
        variant: StatusVariant | str = "accent",
        max: int | float | None = None,
        label_hidden: bool | None = None,
        value_label: bool | None = None,
        indeterminate: bool | None = None,
        disabled: bool = False,
        **props: Any,
    ) -> None:
        variant = choice(variant, StatusVariant, "variant")
        super().__init__(
            "ProgressBar",
            label=label,
            value=value,
            variant=variant,
            disabled=disabled,
            props=_named_props(
                props,
                max=max,
                isLabelHidden=label_hidden,
                hasValueLabel=value_label,
                isIndeterminate=indeterminate,
            ),
        )


class Spinner(Widget):
    """Render an Astryx loading spinner.

    Examples
    --------
    ```python
    ax.Spinner(label="Loading fills")
    ```

    Parameters
    ----------
    label : str, default 'Loading'
        Visible or accessible label for the component.
    size : Size | str | None, default None
        Spinner size.
    shade : SpinnerShade | str | None, default None
        Spinner color treatment for its background.
    **props : Any
        JSON-safe Spinner props forwarded to Astryx. See the ``Astryx Props`` section below.

    Astryx Props
    ------------
    JSON-safe Spinner props forwarded to Astryx.

    Supported Astryx props include:

    - ``size`` ('sm' or 'md' or 'lg'): Spinner size (10px, 14px, 18px).
    - ``shade`` ('default' or 'onMedia' or 'subtle' or 'inherit'): Color shade for light or dark
      backgrounds.
    - ``label`` (ReactNode): Visible content below the spinner. String labels auto-set aria-label.
    - ``aria-label`` (string): Accessible name for screen readers. Defaults to label (if string) or
      "Loading".
    - ``xstyle`` (StyleXStyles): StyleX styles for layout customization (margins, positioning,
      sizing). Must be a stylex.create() value, not an inline style object like style={{}}.

    Props typed as React nodes, render functions, event handlers, refs, or StyleX styles are
    documented for Astryx parity but cannot be serialized directly from Python unless the
    wrapper adapts them.

    See Astryx component docs: <https://astryx.atmeta.com/components/Spinner>.
    """

    def __init__(
        self,
        *,
        label: str = "Loading",
        size: Size | str | None = None,
        shade: SpinnerShade | str | None = None,
        **props: Any,
    ) -> None:
        size = optional_choice(size, Size, "size")
        shade = optional_choice(shade, SpinnerShade, "shade")
        super().__init__(
            "Spinner",
            label=label,
            props=_named_props(
                props, size=size, shade=shade, **{"aria-label": label}
            ),
        )


class Skeleton(Widget):
    """Render an Astryx skeleton placeholder.

    Examples
    --------
    ```python
    ax.Skeleton(width=200, height=16)
    ```

    Parameters
    ----------
    width : int | str, default '100%'
        CSS width. Numbers are normalized by anylumino where supported.
    height : int | str, default 16
        CSS height. Numbers are normalized by anylumino where supported.
    radius : str | int | None, default None
        Skeleton corner radius.
    index : int | None, default None
        Staggered animation index.
    **props : Any
        JSON-safe Skeleton props forwarded to Astryx. See the ``Astryx Props`` section below.

    Astryx Props
    ------------
    JSON-safe Skeleton props forwarded to Astryx.

    Supported Astryx props include:

    - ``width`` (number or string): Width in pixels (number) or CSS value (string).
    - ``height`` (number or string): Height in pixels (number) or CSS value (string).
    - ``radius`` ('none' or 0 or 1 or 2 or 3 or 4 or 'rounded'): Border radius using design token
      scale. Use none for sharp corners, rounded for fully rounded (avatars, pills, circles).
    - ``index`` (number): Index for staggered animation timing. For element at index n, animation
      starts at DELAY_TIME + (STAGGER_TIME x n).

    See Astryx component docs: <https://astryx.atmeta.com/components/Skeleton>.
    """

    def __init__(
        self,
        *,
        width: int | str = "100%",
        height: int | str = 16,
        radius: str | int | None = None,
        index: int | None = None,
        **props: Any,
    ) -> None:
        super().__init__(
            "Skeleton",
            width=width,
            height=height,
            props=_named_props(
                props, width=width, height=height, radius=radius, index=index
            ),
        )


class Token(Widget):
    """Render an Astryx token or chip.

    Examples
    --------
    ```python
    ax.Token("paper", color="blue")
    ```

    Parameters
    ----------
    label : str
        Visible or accessible label for the component.
    color : TokenColor | str, default 'default'
        Astryx component option.
    size : Size | str | None, default None
        Token size.
    disabled : bool, default False
        Whether the token is disabled.
    href : str | None, default None
        Optional link destination.
    description : str | None, default None
        Accessible description.
    label_hidden : bool | None, default None
        Whether to visually hide the label.
    removable : bool, default False
        Whether to show the remove control.
    clickable : bool, default False
        Whether the token acts as a button.
    action_callbacks : Iterable[Callable[[ComponentWidget, Any], None]] | None
        Python callbacks receiving ``"remove"`` or ``"click"``.
    **props : Any
        JSON-safe Token props forwarded to Astryx. See the ``Astryx Props`` section below.

    Astryx Props
    ------------
    JSON-safe Token props forwarded to Astryx.

    Supported Astryx props include:

    - ``label`` (string; required): Text label displayed inside the token.
    - ``size`` ('sm' or 'md' or 'lg'): The size of the token.
    - ``color`` ('default' or 'red' or 'orange' or 'yellow' or 'green' or 'teal' or 'cyan' or 'blue'
      or 'purple' or 'pink' or 'gray'): Color variant of the token.
    - ``icon`` (ReactNode): Optional icon rendered before the label.
    - ``isDisabled`` (boolean): Whether the token is disabled; reduces opacity and blocks
      interactions.
    - ``onRemove`` ((e: React.MouseEvent) => void): Callback fired when the remove button is
      clicked. When provided, an X button is rendered inside the token.
    - ``onClick`` ((e: React.MouseEvent) => void): Click handler. When provided, the token renders
      as a <span> container with an invisible <button> inside for accessibility.
    - ``href`` (string): Link URL. When provided, the token renders as an <a> element.
    - ``description`` (string): Accessible description applied via aria-description on the root
      element.
    - ``endContent`` (ReactNode): Content rendered after the label and before the remove button.
    - ``isLabelHidden`` (boolean): Visually hides the label using a screen-reader-only clip
      technique; the label remains accessible.
    - ``xstyle`` (StyleXStyles): StyleX styles for layout customization (margins, positioning,
      sizing). Must be a stylex.create() value, not an inline style object like style={{}}.

    Props typed as React nodes, render functions, event handlers, refs, or StyleX styles are
    documented for Astryx parity but cannot be serialized directly from Python unless the
    wrapper adapts them.

    See Astryx component docs: <https://astryx.atmeta.com/components/Token>.
    """

    def __init__(
        self,
        label: str,
        *,
        color: TokenColor | str = "default",
        size: Size | str | None = None,
        disabled: bool = False,
        href: str | None = None,
        description: str | None = None,
        label_hidden: bool | None = None,
        removable: bool = False,
        clickable: bool = False,
        action_callbacks: Iterable[Callable[[ComponentWidget, Any], None]]
        | None = None,
        **props: Any,
    ) -> None:
        size = optional_choice(size, Size, "size")
        color = choice(color, TokenColor, "color")
        super().__init__(
            "Token",
            label=label,
            disabled=disabled,
            action_callbacks=action_callbacks,
            props=_named_props(
                props,
                color=color,
                size=size,
                href=href,
                description=description,
                isLabelHidden=label_hidden,
                onRemove=removable,
                clickable=clickable,
            ),
        )


class Kbd(Widget):
    """Render keyboard shortcut text with Astryx styling.

    Examples
    --------
    ```python
    ax.Kbd("mod+enter")
    ```

    Parameters
    ----------
    keys : str
        Keyboard shortcut text.
    **props : Any
        JSON-safe Kbd props forwarded to Astryx. See the ``Astryx Props`` section below.

    Astryx Props
    ------------
    JSON-safe Kbd props forwarded to Astryx.

    Supported Astryx props include:

    - ``keys`` (string; required): Keyboard shortcut string. Use "+" to separate keys. Special keys:
      mod (Cmd on Mac), ctrl, alt, shift, enter, backspace, escape, tab, up, down, left, right.
    - ``xstyle`` (StyleXStyles): StyleX styles for layout customization (margins, positioning,
      sizing). Must be a stylex.create() value, not an inline style object like style={{}}.
    - ``className`` (string): CSS class name for the root element. Prefer xstyle for styling;
      className is provided for integration with non-StyleX systems.
    - ``style`` (CSSProperties): Inline styles for the root element. Prefer xstyle for styling;
      inline styles bypass StyleX optimization.

    Props typed as React nodes, render functions, event handlers, refs, or StyleX styles are
    documented for Astryx parity but cannot be serialized directly from Python unless the
    wrapper adapts them.

    See Astryx component docs: <https://astryx.atmeta.com/components/Kbd>.
    """

    def __init__(self, keys: str, **props: Any) -> None:
        super().__init__("Kbd", props={"keys": keys, **props})


class Link(Widget):
    """Render an Astryx text link.

    Examples
    --------
    ```python
    ax.Link("Open the run report", href="#")
    ```

    Parameters
    ----------
    label : str
        Visible or accessible label for the component.
    href : str, default ''
        Link destination URL.
    underline : bool | None, default None
        Whether the underline is always visible.
    disabled : bool, default False
        Whether the link is disabled.
    external : bool | None, default None
        Whether to use external-link behavior.
    target : str | None, default None
        Browser navigation target.
    tooltip : str | None, default None
        Hover tooltip text.
    standalone : bool | None, default None
        Whether to apply standalone text sizing.
    text_type : TextType | str | None, default None
        Semantic text type.
    size : TextSize | str | None, default None
        Explicit text-size override.
    weight : FontWeight | str | None, default None
        Font-weight override.
    color : TextColor | str | None, default None
        Theme text color.
    max_lines : int | None, default None
        Maximum rendered lines before truncation.
    **props : Any
        JSON-safe Link props forwarded to Astryx. See the ``Astryx Props`` section below.

    Astryx Props
    ------------
    JSON-safe Link props forwarded to Astryx.

    Supported Astryx props include:

    - ``as`` (LinkComponentType): Custom component to render instead of an anchor when href is
      provided.
    - ``label`` (string): Accessible label when the visible content is not self-descriptive.
    - ``href`` (string): Link destination. When omitted, Astryx renders a button styled as a link.
    - ``hasUnderline`` (boolean; default false): Always shows underline; otherwise underline appears
      on hover.
    - ``isDisabled`` (boolean; default false): Disables the link.
    - ``isExternalLink`` (boolean; default false): Opens in a new tab, adds an external icon, and
      sets safe target/rel defaults.
    - ``newTabLabel`` (string; default '(opens in new tab)'): Screen-reader text appended to
      external links.
    - ``target`` (string): Where to open the linked document; overridden to _blank when
      isExternalLink is true.
    - ``rel`` (string): Link relationship; automatically includes noopener noreferrer for external
      links.
    - ``download`` (string or boolean): Requests browser download and optionally supplies a
      filename.
    - ``referrerPolicy`` (HTMLAttributeReferrerPolicy): Referrer policy for the link.
    - ``onClick`` (MouseEventHandler): Click handler before navigation, or primary action when href
      is omitted.
    - ``tooltip`` (string): Tooltip text shown on hover.
    - ``isStandalone`` (boolean; default false): Applies base font sizing for non-inline links.
    - ``type`` (TextType; default 'body'): Semantic Text type forwarded to the internal Text
      component.
    - ``size`` (TextSize): Explicit font size override forwarded to Text.
    - ``weight`` (TextWeight): Font weight override forwarded to Text.
    - ``color`` (TextColor; default 'accent'): Text color forwarded to Text.
    - ``display`` (TextDisplay; default 'inline'): Display type forwarded to Text.
    - ``maxLines`` (number; default 0): Maximum lines before truncation.
    - ``children`` (ReactNode; required): Link content.
    - ``xstyle`` (StyleXStyles): StyleX styles for the root element.
    - ``className`` (string): CSS class names for the root element.
    - ``style`` (CSSProperties): Inline styles for the root element.

    Props typed as React nodes, render functions, event handlers, refs, or StyleX styles are
    documented for Astryx parity but cannot be serialized directly from Python unless the
    wrapper adapts them.

    See Astryx component docs: <https://astryx.atmeta.com/components/Link>.
    """

    def __init__(
        self,
        label: str,
        *,
        href: str = "",
        underline: bool | None = None,
        disabled: bool = False,
        external: bool | None = None,
        target: str | None = None,
        tooltip: str | None = None,
        standalone: bool | None = None,
        text_type: TextType | str | None = None,
        size: TextSize | str | None = None,
        weight: FontWeight | str | None = None,
        color: TextColor | str | None = None,
        max_lines: int | None = None,
        **props: Any,
    ) -> None:
        color = optional_choice(color, TextColor, "color")
        weight = optional_choice(weight, FontWeight, "weight")
        size = optional_choice(size, TextSize, "size")
        text_type = optional_choice(text_type, TextType, "text_type")
        super().__init__(
            "Link",
            text=label,
            label=label,
            disabled=disabled,
            props=_named_props(
                props,
                href=href or None,
                hasUnderline=underline,
                isExternalLink=external,
                target=target,
                tooltip=tooltip,
                isStandalone=standalone,
                type=text_type,
                size=size,
                weight=weight,
                color=color,
                maxLines=max_lines,
            ),
        )


class Avatar(Widget):
    """Render an Astryx avatar.

    Examples
    --------
    ```python
    ax.Avatar("Ada Lovelace")
    ```

    Parameters
    ----------
    name : str
        Astryx component option.
    src : str | None, default None
        Primary image URL.
    fallback_src : str | None, default None
        Fallback image URL.
    alt : str | None, default None
        Alternative image text.
    size : AvatarSize | str | int | None, default None
        Named or pixel avatar size.
    **props : Any
        JSON-safe Avatar props forwarded to Astryx. See the ``Astryx Props`` section below.

    Astryx Props
    ------------
    JSON-safe Avatar props forwarded to Astryx.

    Supported Astryx props include:

    - ``src`` (string): Primary image source URL.
    - ``fallbackSrc`` (string): Fallback image when primary fails.
    - ``name`` (string): User name for initials and alt text.
    - ``alt`` (string): Alt text (falls back to name).
    - ``size`` (AvatarSize): Avatar size (named or numeric pixel value).
    - ``status`` (ReactNode): Corner content for status indicators.

    Props typed as React nodes, render functions, event handlers, refs, or StyleX styles are
    documented for Astryx parity but cannot be serialized directly from Python unless the
    wrapper adapts them.

    See Astryx component docs: <https://astryx.atmeta.com/components/Avatar>.
    """

    def __init__(
        self,
        name: str,
        *,
        src: str | None = None,
        fallback_src: str | None = None,
        alt: str | None = None,
        size: AvatarSize | str | int | None = None,
        **props: Any,
    ) -> None:
        if not isinstance(size, int):
            size = optional_choice(size, AvatarSize, "size")
        super().__init__(
            "Avatar",
            label=name,
            props=_named_props(
                props,
                name=name,
                src=src,
                fallbackSrc=fallback_src,
                alt=alt,
                size=size,
            ),
        )


class Icon(Widget):
    """Render an Astryx icon by name.

    Examples
    --------
    ```python
    ax.Icon("check", size="md", color="success")
    ```

    Parameters
    ----------
    icon : str
        Astryx icon name.
    color : IconColor | str | None, default None
        Theme icon color.
    size : IconSize | str | None, default None
        Icon size.
    **props : Any
        JSON-safe Icon props forwarded to Astryx. See the ``Astryx Props`` section below.

    Astryx Props
    ------------
    JSON-safe Icon props forwarded to Astryx.

    Supported Astryx props include:

    - ``icon`` (IconName or ComponentType<SVGProps>; required): Semantic icon name or SVG component.
      Valid semantic names: close, chevronDown, chevronLeft, chevronRight, check, success,
      error, warning, info, calendar, clock, externalLink, menu, moreHorizontal, search,
      arrowUp, arrowDown, arrowsUpDown, funnel, eyeSlash, viewColumns, copy, checkDouble,
      wrench, stop, microphone. For any icon not in this list, pass an SVG component directly
      (e.g. import from lucide-react or @heroicons/react). Note: this prop is called 'icon', not
      'name'.
    - ``color`` ('primary' or 'secondary' or 'tertiary' or 'disabled' or 'accent' or 'success' or
      'error' or 'warning' or 'inherit'): Color variant mapped to Astryx icon color tokens.
    - ``size`` ('xsm' or 'sm' or 'md' or 'lg'): Icon size.

    See Astryx component docs: <https://astryx.atmeta.com/components/Icon>.
    """

    def __init__(
        self,
        icon: str,
        *,
        color: IconColor | str | None = None,
        size: IconSize | str | None = None,
        **props: Any,
    ) -> None:
        size = optional_choice(size, IconSize, "size")
        color = optional_choice(color, IconColor, "color")
        super().__init__(
            "Icon",
            text=icon,
            icon=icon,
            props=_named_props(props, color=color, size=size),
        )


class Thumbnail(Widget):
    """Render an Astryx thumbnail image or placeholder.

    Examples
    --------
    ```python
    ax.Thumbnail(src="https://picsum.photos/id/1015/160/90", alt="River valley", label="valley.jpg")
    ```

    Parameters
    ----------
    label : str, default ''
        Visible or accessible label for the component.
    src : str, default ''
        Image or media source URL.
    alt : str, default ''
        Accessible alternative text.
    loading : bool | None, default None
        Whether to show the loading presentation.
    disabled : bool, default False
        Whether interaction is disabled.
    removable : bool, default False
        Whether to show the remove control.
    clickable : bool, default False
        Whether the thumbnail acts as a button.
    action_callbacks : Iterable[Callable[[ComponentWidget, Any], None]] | None
        Python callbacks receiving ``"remove"`` or ``"click"``.
    **props : Any
        JSON-safe Thumbnail props forwarded to Astryx. See the ``Astryx Props`` section below.

    Astryx Props
    ------------
    JSON-safe Thumbnail props forwarded to Astryx.

    Supported Astryx props include:

    - ``src`` (string): Image source URL.
    - ``alt`` (string): Alt text for the image.
    - ``label`` (string): Accessible label (e.g. file name). Shown as tooltip on hover.
    - ``onRemove`` ((e: React.MouseEvent) => void): Callback for the overlaid remove button.
    - ``onClick`` ((e: React.MouseEvent) => void): Click handler. Adds button semantics and hover
      shadow.
    - ``isLoading`` (boolean): Shows skeleton (no src) or upload overlay (with src).
    - ``isDisabled`` (boolean): Whether the thumbnail is disabled.
    - ``xstyle`` (StyleXStyles): StyleX styles for layout customization (margins, positioning,
      sizing). Must be a stylex.create() value, not an inline style object like style={{}}.
    - ``className`` (string): CSS class name for the root element. Prefer xstyle for styling;
      className is provided for integration with non-StyleX systems.
    - ``style`` (CSSProperties): Inline styles for the root element. Prefer xstyle for styling;
      inline styles bypass StyleX optimization.
    - ``data-testid`` (string): Test selector for automated testing frameworks.

    Props typed as React nodes, render functions, event handlers, refs, or StyleX styles are
    documented for Astryx parity but cannot be serialized directly from Python unless the
    wrapper adapts them.

    See Astryx component docs: <https://astryx.atmeta.com/components/Thumbnail>.
    """

    def __init__(
        self,
        *,
        label: str = "",
        src: str = "",
        alt: str = "",
        loading: bool | None = None,
        disabled: bool = False,
        removable: bool = False,
        clickable: bool = False,
        action_callbacks: Iterable[Callable[[ComponentWidget, Any], None]]
        | None = None,
        **props: Any,
    ) -> None:
        super().__init__(
            "Thumbnail",
            label=label,
            disabled=disabled,
            action_callbacks=action_callbacks,
            props=_named_props(
                props,
                src=src or None,
                alt=alt or label,
                isLoading=loading,
                onRemove=removable,
                clickable=clickable,
            ),
        )


class CodeBlock(Widget):
    """Render syntax-highlighted code with Astryx styling.

    Examples
    --------
    ```python
    ax.CodeBlock("total = sum(fill.qty for fill in fills)", language="python")
    ```

    Parameters
    ----------
    code : str
        Astryx component option.
    language : str, default 'python'
        Code language used for syntax highlighting.
    title : str | None, default None
        Header filename or label.
    language_label : bool | None, default None
        Whether to show the language in the header.
    line_numbers : bool | None, default None
        Whether to show the line-number gutter.
    highlight_lines : Iterable[int] | None, default None
        One-indexed lines to highlight.
    copy_button : bool | None, default None
        Whether to show the copy control.
    wrapped : bool | None, default None
        Whether long lines wrap instead of scrolling.
    max_height : int | float | str | None, default None
        Maximum height before vertical scrolling.
    size : CompactSize | str | None, default None
        Code text size.
    width : str | None, default None
        CSS width of the code block.
    container : Container | str | None, default None
        Card or section presentation.
    collapsible : bool | None, default None
        Whether long code can collapse.
    collapsible_threshold : int | None, default None
        Minimum line count for the collapse control.
    **props : Any
        JSON-safe CodeBlock props forwarded to Astryx. See the ``Astryx Props`` section below.

    Astryx Props
    ------------
    JSON-safe CodeBlock props forwarded to Astryx.

    Supported Astryx props include:

    - ``code`` (string; required): The code string to display.
    - ``language`` (string): Language for syntax highlighting. Use "plaintext" to disable.
    - ``title`` (string): Filename or label shown in the header bar.
    - ``hasLanguageLabel`` (boolean): Show the language name in the header bar. Hidden when language
      is "plaintext".
    - ``hasLineNumbers`` (boolean): Show a line number gutter.
    - ``highlightLines`` (number[]): 1-indexed line numbers to highlight.
    - ``hasCopyButton`` (boolean): Show a copy-to-clipboard button.
    - ``onCopy`` (() => void): Callback after the code is copied.
    - ``isWrapped`` (boolean): Wrap long lines instead of enabling horizontal scroll.
    - ``maxHeight`` (number or string): Max height before the block scrolls vertically.
    - ``size`` ('sm' or 'md'): Text size variant.
    - ``width`` (string): Width of the code block. Any CSS width value. 'fit-content' (default)
      shrinks to longest line. '100%' fills parent width.
    - ``container`` ('card' or 'section'): Container presentation style. 'card' (default): border
      and radius with the muted syntax background for a standalone card look. 'section': no
      border or radius and a transparent background so the block blends into the card or panel
      it's embedded in.
    - ``tokenizer`` ((code: string, language: string) => Array<{type: string; start: number; end:
      number}>): Custom tokenizer override for unsupported languages.
    - ``isCollapsible`` (boolean): Allow collapsing the code body into just the header bar. Starts
      expanded; the header becomes clickable to toggle. Only shows the toggle when the code
      exceeds collapsibleThreshold lines.
    - ``collapsibleThreshold`` (number): Minimum number of lines before the collapse toggle appears.
      Below this threshold the code block renders normally even when isCollapsible is true.
    - ``xstyle`` (StyleXStyles): StyleX styles for layout customization. Must be a stylex.create()
      value.
    - ``className`` (string): CSS class name for the root element. Prefer xstyle for styling.
    - ``style`` (CSSProperties): Inline styles. Prefer xstyle for StyleX-optimized styling.
    - ``data-testid`` (string): Test selector for automated testing frameworks.

    Props typed as React nodes, render functions, event handlers, refs, or StyleX styles are
    documented for Astryx parity but cannot be serialized directly from Python unless the
    wrapper adapts them.

    See Astryx component docs: <https://astryx.atmeta.com/components/CodeBlock>.
    """

    def __init__(
        self,
        code: str,
        *,
        language: str = "python",
        title: str | None = None,
        language_label: bool | None = None,
        line_numbers: bool | None = None,
        highlight_lines: Iterable[int] | None = None,
        copy_button: bool | None = None,
        wrapped: bool | None = None,
        max_height: int | float | str | None = None,
        size: CompactSize | str | None = None,
        width: str | None = None,
        container: Container | str | None = None,
        collapsible: bool | None = None,
        collapsible_threshold: int | None = None,
        **props: Any,
    ) -> None:
        size = optional_choice(size, CompactSize, "size")
        container = optional_choice(container, Container, "container")
        super().__init__(
            "CodeBlock",
            width=width,
            props=_named_props(
                props,
                code=code,
                language=language,
                title=title,
                hasLanguageLabel=language_label,
                hasLineNumbers=line_numbers,
                highlightLines=list(highlight_lines)
                if highlight_lines is not None
                else None,
                hasCopyButton=copy_button,
                isWrapped=wrapped,
                maxHeight=max_height,
                size=size,
                width=width,
                container=container,
                isCollapsible=collapsible,
                collapsibleThreshold=collapsible_threshold,
            ),
        )


class Markdown(Widget):
    """Render Markdown content through Astryx.

    Examples
    --------
    ```python
    ax.Markdown("**Filled** 100 AAPL at `184.50`\\n\\n- venue: XNAS\\n- fee: 0.35")
    ```

    Parameters
    ----------
    text : str
        Text content synchronized to the frontend component.
    display : Display | str | None, default None
        Block or inline display.
    density : CompactDensity | str | None, default None
        Default or compact block spacing.
    heading_level_start : int | None, default None
        Heading level corresponding to Markdown ``#``.
    streaming : bool | None, default None
        Whether to use incremental streaming presentation.
    sources : Mapping[str, Any] | None, default None
        Citation sources keyed by identifier.
    citation_style : CitationStyle | str | None, default None
        Label or numeric citations.
    content_width : int | float | str | None, default None
        Maximum prose width.
    content_align : ContentAlign | str | None, default None
        Prose alignment inside the available width.
    autolink : Autolink | str | None, default None
        Optional GFM bare-link handling.
    **props : Any
        JSON-safe Markdown props forwarded to Astryx. See the ``Astryx Props`` section below.

    Astryx Props
    ------------
    JSON-safe Markdown props forwarded to Astryx.

    Supported Astryx props include:

    - ``children`` (string; required): The markdown string to render.
    - ``display`` ('block' or 'inline'): Display type. Markdown defaults to block. Use 'inline' for
      markdown spans embedded inside text.
    - ``density`` ('default' or 'compact'): Controls spacing between block-level elements.
    - ``headingLevelStart`` (1 or 2 or 3 or 4 or 5 or 6): The HTML heading level that markdown #
      maps to. Shifts all heading levels down to fit the surrounding page hierarchy. Levels
      exceeding h6 are clamped to h6.
    - ``isStreaming`` (boolean): Enables streaming mode; it uses incremental parsing and a smooth
      fade-in animation for chunk-by-chunk text delivery.
    - ``onLinkClick`` ((href: string, event: MouseEvent) => void or false): Handler for link clicks.
      Return false to prevent the default navigation behavior.
    - ``sources`` (Record<string, MarkdownSource>): Citation sources keyed by ID. When provided,
      [id] and [id] markers in the markdown that match a key are rendered as citation chips.
    - ``citationStyle`` ('label' or 'number'): How citations are displayed inline. 'label' shows a
      chip with source title, icon, and border. 'number' shows a compact numbered badge.
    - ``contentWidth`` (number or string): Max width for prose content (paragraphs, headings, lists,
      blockquotes). Tables and code blocks are unconstrained and can expand to the full
      container width. Use for readable line lengths in wide layouts.
    - ``contentAlign`` ('start' or 'center'): Alignment of prose content within the container when
      contentWidth is narrower than the available space.
    - ``inlinePlugins`` (MarkdownInlinePlugin[]): Transforms regex matches in parsed text nodes into
      custom inline React elements. Use for issue refs, diff refs, mentions, and other shorthand
      patterns. Inline code and fenced code blocks are unaffected.
    - ``autolink`` ('gfm'): Opt-in autolinking of bare URLs and emails. 'gfm' applies
      GitHub-Flavored Markdown autolink-literal rules: bare https?://..., www...., <scheme:url>,
      <email>, and user@host all become links. Trailing sentence punctuation and unbalanced
      trailing close-parens are excluded; matches inside code spans, code blocks, existing
      links, and image alt text are skipped. Default behavior (option unset) is unchanged.
    - ``xstyle`` (StyleXStyles): StyleX styles for layout customization (margins, positioning,
      sizing). Must be a stylex.create() value, not an inline style object like style={{}}.
    - ``className`` (string): CSS class name for the root element. Prefer xstyle for styling;
      className is provided for integration with non-StyleX systems.
    - ``style`` (CSSProperties): Inline styles for the root element. Prefer xstyle for styling;
      inline styles bypass StyleX optimization.
    - ``data-testid`` (string): Test selector for automated testing frameworks.

    Props typed as React nodes, render functions, event handlers, refs, or StyleX styles are
    documented for Astryx parity but cannot be serialized directly from Python unless the
    wrapper adapts them.

    See Astryx component docs: <https://astryx.atmeta.com/components/Markdown>.
    """

    def __init__(
        self,
        text: str,
        *,
        display: Display | str | None = None,
        density: CompactDensity | str | None = None,
        heading_level_start: int | None = None,
        streaming: bool | None = None,
        sources: Mapping[str, Any] | None = None,
        citation_style: CitationStyle | str | None = None,
        content_width: int | float | str | None = None,
        content_align: ContentAlign | str | None = None,
        autolink: Autolink | str | None = None,
        **props: Any,
    ) -> None:
        autolink = optional_choice(autolink, Autolink, "autolink")
        display = optional_choice(display, Display, "display")
        density = optional_choice(density, CompactDensity, "density")
        content_align = optional_choice(content_align, ContentAlign, "content_align")
        citation_style = optional_choice(citation_style, CitationStyle, "citation_style")
        super().__init__(
            "Markdown",
            text=text,
            props=_named_props(
                props,
                display=display,
                density=density,
                headingLevelStart=heading_level_start,
                isStreaming=streaming,
                sources=sources,
                citationStyle=citation_style,
                contentWidth=content_width,
                contentAlign=content_align,
                autolink=autolink,
            ),
        )


class Blockquote(Widget):
    """Render quoted text with Astryx blockquote styling.

    Examples
    --------
    ```python
    ax.Blockquote("Cut losses early and let winners run.")
    ```

    Parameters
    ----------
    text : str
        Text content synchronized to the frontend component.
    cite : str | None, default None
        Optional quote attribution.
    **props : Any
        JSON-safe Blockquote props forwarded to Astryx. See the ``Astryx Props`` section below.

    Astryx Props
    ------------
    JSON-safe Blockquote props forwarded to Astryx.

    Supported Astryx props include:

    - ``children`` (ReactNode; required): Content of the blockquote.
    - ``cite`` (ReactNode): Optional attribution for the quote. Rendered in a <footer> with <cite>.
    - ``xstyle`` (StyleXStyles): StyleX styles for layout customization (margins, positioning,
      sizing). Must be a stylex.create() value, not an inline style object like style={{}}.

    Props typed as React nodes, render functions, event handlers, refs, or StyleX styles are
    documented for Astryx parity but cannot be serialized directly from Python unless the
    wrapper adapts them.

    See Astryx component docs: <https://astryx.atmeta.com/components/Blockquote>.
    """

    def __init__(self, text: str, *, cite: str | None = None, **props: Any) -> None:
        super().__init__("Blockquote", text=text, props=_named_props(props, cite=cite))


class Timestamp(Widget):
    """Render a timestamp value with Astryx formatting.

    Examples
    --------
    ```python
    ax.Timestamp("2026-10-21T14:30:00Z", format="system_date_time")
    ```

    Parameters
    ----------
    value : str | int | float
        Synchronized component value.
    format : TimestampFormat | str | None, default None
        Relative, automatic, date, time, or system display format.
    auto_threshold : int | float | None, default None
        Automatic-format threshold in seconds.
    tooltip : bool | None, default None
        Whether relative timestamps show the full value on hover.
    timezone : bool | None, default None
        Whether to append the timezone abbreviation.
    live : bool | None, default None
        Whether relative text updates over time.
    text_type : TextType | str | None, default None
        Semantic text type.
    size : TextSize | str | None, default None
        Explicit text-size override.
    color : TextColor | str | None, default None
        Theme text color.
    weight : FontWeight | str | None, default None
        Font-weight override.
    **props : Any
        JSON-safe Timestamp props forwarded to Astryx. See the ``Astryx Props`` section below.

    Astryx Props
    ------------
    JSON-safe Timestamp props forwarded to Astryx.

    Supported Astryx props include:

    - ``value`` (string or number; required): The date/time to display. Accepts Unix timestamps
      (seconds) or ISO 8601 strings.
    - ``format`` ('relative' or 'auto' or 'date' or 'date_time' or 'time' or 'system_date' or
      'system_date_time' or 'system_time'): Display format. 'relative' shows '2 hours ago',
      'date' shows 'Mar 21, 2025', 'date_time' shows 'Mar 21, 2025, 2:51 PM', 'time' shows '2:51
      PM', 'system_*' variants use ISO-style formatting, 'auto' switches from relative to
      date_time based on recency.
    - ``autoThreshold`` (number): Threshold in seconds for 'auto' format to switch from relative to
      date_time.
    - ``hasTooltip`` (boolean): Whether to show a tooltip with the full date/time on hover when
      displaying relative time.
    - ``isTimezoneShown`` (boolean): Whether to append the timezone abbreviation. Applies to
      date_time, time, system_date_time, and system_time formats.
    - ``isLive`` (boolean): Whether the relative time should update live (e.g. "2 min ago" -> "3 min
      ago").
    - ``type`` (TextType): Semantic text type from Text. Determines size, weight, and line-height.
    - ``size`` (TextSize): Explicit font size override. Overrides the size from type.
    - ``color`` (TextColor): Text color.
    - ``weight`` (TextWeight): Font weight override.

    See Astryx component docs: <https://astryx.atmeta.com/components/Timestamp>.
    """

    def __init__(
        self,
        value: str | int | float,
        *,
        format: TimestampFormat | str | None = None,
        auto_threshold: int | float | None = None,
        tooltip: bool | None = None,
        timezone: bool | None = None,
        live: bool | None = None,
        text_type: TextType | str | None = None,
        size: TextSize | str | None = None,
        color: TextColor | str | None = None,
        weight: FontWeight | str | None = None,
        **props: Any,
    ) -> None:
        weight = optional_choice(weight, FontWeight, "weight")
        color = optional_choice(color, TextColor, "color")
        size = optional_choice(size, TextSize, "size")
        text_type = optional_choice(text_type, TextType, "text_type")
        format = optional_choice(format, TimestampFormat, "format")
        super().__init__(
            "Timestamp",
            value=value,
            props=_named_props(
                props,
                format=format,
                autoThreshold=auto_threshold,
                hasTooltip=tooltip,
                isTimezoneShown=timezone,
                isLive=live,
                type=text_type,
                size=size,
                color=color,
                weight=weight,
            ),
        )


class Timer(Widget):
    """Render an Astryx timer that counts up from a start time.

    Examples
    --------
    ```python
    ax.Timer(format="clock")
    ```

    Parameters
    ----------
    start_time : datetime | int | float | None, default None
        Start of the count as a ``datetime`` or Unix milliseconds. ``None``
        counts from when the widget renders.
    format : TimerFormat | str | None, default None
        Elapsed ``"1h 2m 3s"`` or clock ``"01:02:03"`` text.
    text_type : TextType | str | None, default None
        Semantic text type.
    size : TextSize | str | None, default None
        Explicit text-size override.
    color : TextColor | str | None, default None
        Text color.
    weight : FontWeight | str | None, default None
        Font weight override.
    **props : Any
        JSON-safe Timer props forwarded to Astryx. See the ``Astryx Props`` section below.

    Astryx Props
    ------------
    JSON-safe Timer props forwarded to Astryx.

    Supported Astryx props include:

    - ``startTime`` (number): Unix milliseconds the timer counts from. Omit it to count from mount.
    - ``format`` ('elapsed' or 'clock'; default 'elapsed'): Elapsed duration text or a clock
      readout.
    - ``type`` (TextType; default 'supporting'): Semantic text type.
    - ``size`` (TextSize): Explicit font size override.
    - ``color`` (TextColor; default 'secondary'): Text color.
    - ``weight`` (TextWeight): Font weight override.

    Props typed as React nodes, render functions, event handlers, refs, or StyleX styles are
    documented for Astryx parity but cannot be serialized directly from Python unless the
    wrapper adapts them.

    See Astryx component docs: <https://astryx.atmeta.com/components/Timer>.
    """

    def __init__(
        self,
        start_time: datetime | int | float | None = None,
        *,
        format: TimerFormat | str | None = None,
        text_type: TextType | str | None = None,
        size: TextSize | str | None = None,
        color: TextColor | str | None = None,
        weight: FontWeight | str | None = None,
        **props: Any,
    ) -> None:
        weight = optional_choice(weight, FontWeight, "weight")
        color = optional_choice(color, TextColor, "color")
        size = optional_choice(size, TextSize, "size")
        text_type = optional_choice(text_type, TextType, "text_type")
        format = optional_choice(format, TimerFormat, "format")
        if isinstance(start_time, datetime):
            start_time = start_time.timestamp() * 1000

        super().__init__(
            "Timer",
            props=_named_props(
                props,
                startTime=start_time,
                format=format,
                type=text_type,
                size=size,
                color=color,
                weight=weight,
            ),
        )


class Indicator(Widget):
    """Render a decorative Astryx check, checkbox, or radio mark.

    Examples
    --------
    ```python
    ax.Indicator("indeterminate", kind="checkbox")
    ```

    Parameters
    ----------
    value : IndicatorState | str, default 'checked'
        Synchronized indicator state. ``"indeterminate"`` applies to the
        checkbox kind only.
    kind : IndicatorKind | str, default 'checkbox'
        Which mark to draw.
    size : CompactSize | str | None, default None
        Indicator size.
    disabled : bool, default False
        Whether the mark uses the disabled style. Indicators are not interactive.
    **props : Any
        JSON-safe Indicator props forwarded to Astryx. See the ``Astryx Props`` section below.

    Astryx Props
    ------------
    JSON-safe Indicator props forwarded to Astryx.

    Supported Astryx props include:

    - ``state`` ('unchecked' or 'checked' or 'indeterminate'; required): Visual state.
      ``CheckIndicator`` and ``RadioIndicator`` accept 'unchecked' or 'checked'.
    - ``size`` ('sm' or 'md'; default 'md'): Indicator size.
    - ``isDisabled`` (boolean): Visual disabled style only.

    Props typed as React nodes, render functions, event handlers, refs, or StyleX styles are
    documented for Astryx parity but cannot be serialized directly from Python unless the
    wrapper adapts them.

    See Astryx component docs: <https://astryx.atmeta.com/components/Indicator>.
    """

    def __init__(
        self,
        value: IndicatorState | str = IndicatorState.CHECKED,
        *,
        kind: IndicatorKind | str = IndicatorKind.CHECKBOX,
        size: CompactSize | str | None = None,
        disabled: bool = False,
        **props: Any,
    ) -> None:
        value = choice(value, IndicatorState, "value")
        kind = choice(kind, IndicatorKind, "kind")
        size = optional_choice(size, CompactSize, "size")
        super().__init__(
            "Indicator",
            value=value,
            disabled=disabled,
            props=_named_props(props, kind=kind, size=size),
        )


class NavIcon(Widget):
    """Render an Astryx icon on the circular accent background navigation headings use.

    Examples
    --------
    ```python
    ax.NavIcon("menu")
    ```

    Parameters
    ----------
    icon : str
        Astryx icon name.
    **props : Any
        JSON-safe NavIcon props forwarded to Astryx. See the ``Astryx Props`` section below.

    Astryx Props
    ------------
    JSON-safe NavIcon props forwarded to Astryx.

    Supported Astryx props include:

    - ``icon`` (ReactNode; required): Icon rendered on the accent circle. The wrapper renders the
      named Astryx icon.

    Props typed as React nodes, render functions, event handlers, refs, or StyleX styles are
    documented for Astryx parity but cannot be serialized directly from Python unless the
    wrapper adapts them.

    See Astryx component docs: <https://astryx.atmeta.com/components/NavIcon>.
    """

    def __init__(self, icon: str, **props: Any) -> None:
        super().__init__("NavIcon", text=icon, icon=icon, props=_named_props(props))


class Toast(Widget):
    """Show Astryx toast notifications from Python.

    Display the widget once, then call :meth:`notify`. The widget itself takes
    no space; toasts stack in a corner of the browser window. Notifications
    sent before the widget renders are dropped.

    Examples
    --------
    ```python
    ax.Toast(position="bottomEnd")
    ```

    Parameters
    ----------
    position : ToastPosition | str | None, default None
        Window corner the toasts stack in.
    max_visible : int | None, default None
        Most toasts shown at once; older ones queue.
    **props : Any
        JSON-safe toast viewport props forwarded to Astryx. See the ``Astryx Props`` section below.

    Astryx Props
    ------------
    JSON-safe toast viewport props forwarded to Astryx.

    Supported Astryx props include:

    - ``position`` ('topEnd' or 'topStart' or 'bottomEnd' or 'bottomStart'; default 'bottomEnd'):
      Window corner the toasts stack in.
    - ``maxVisible`` (number; default 5): Most toasts shown at once.
    - ``inset`` ({top, bottom, start, end: number}): Extra distance from the window edges.

    Props typed as React nodes, render functions, event handlers, refs, or StyleX styles are
    documented for Astryx parity but cannot be serialized directly from Python unless the
    wrapper adapts them.

    See Astryx component docs: <https://astryx.atmeta.com/components/Toast>.
    """

    def __init__(
        self,
        *,
        position: ToastPosition | str | None = None,
        max_visible: int | None = None,
        **props: Any,
    ) -> None:
        position = optional_choice(position, ToastPosition, "position")
        super().__init__(
            "Toast",
            props=_named_props(props, position=position, maxVisible=max_visible),
        )

    def notify(
        self,
        body: str,
        *,
        type: ToastType | str = ToastType.INFO,
        auto_hide: bool | None = None,
        duration: int | None = None,
        toast_id: str | None = None,
    ) -> str:
        """Show a toast and return its identifier.

        Parameters
        ----------
        body : str
            Message text.
        type : ToastType | str, default 'info'
            Info or error styling.
        auto_hide : bool | None, default None
            Whether the toast hides itself. Astryx hides info toasts and keeps
            error toasts by default.
        duration : int | None, default None
            Milliseconds before an auto-hiding toast hides, 5000 by default.
        toast_id : str | None, default None
            Identifier for :meth:`dismiss`. A toast with the identifier of one
            still shown replaces it.

        Returns
        -------
        str
            The toast identifier.
        """
        toast_id = toast_id or uuid4().hex
        self.send(
            {
                "type": "toast",
                "id": toast_id,
                "body": body,
                "toast_type": choice(type, ToastType, "type"),
                "auto_hide": auto_hide,
                "duration": duration,
            }
        )

        return toast_id

    def dismiss(self, toast_id: str) -> None:
        """Hide the toast shown with ``toast_id``."""
        self.send({"type": "toast-dismiss", "id": toast_id})


class RichTextView(Widget):
    """Render Markdown read-only with the Astryx rich text viewer.

    Examples
    --------
    ```python
    ax.RichTextView("## Plan\\n\\n- Buy **AAPL** on the open")
    ```

    Parameters
    ----------
    text : str
        Markdown content synchronized to the frontend.
    **props : Any
        JSON-safe RichTextView props forwarded to Astryx. See the ``Astryx Props`` section below.

    Astryx Props
    ------------
    JSON-safe RichTextView props forwarded to Astryx.

    Supported Astryx props include:

    - ``value`` (string; required): Serialized editor state. The wrapper converts ``text`` from
      Markdown.
    - ``namespace`` (string; default 'astryx-view'): Lexical editor namespace.

    Props typed as React nodes, render functions, event handlers, refs, or StyleX styles are
    documented for Astryx parity but cannot be serialized directly from Python unless the
    wrapper adapts them.

    See Astryx component docs: <https://astryx.atmeta.com/components/RichTextView>.
    """

    def __init__(self, text: str, **props: Any) -> None:
        super().__init__("RichTextView", text=text, props=props)
