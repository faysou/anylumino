# Changelog

## 0.10.2

This release sends each widget stylesheet to a page once, with the widget code,
instead of with every widget.

Changed:

- The widget code holds the stylesheet, and widgets with a code bundle sync an
  empty `_css`. Every Astryx widget synced 571 KB of text there before. In
  JupyterLab, 15 Astryx widgets now take 3.4 MB instead of 12.1 MB, one takes
  3.3 MB instead of 3.8 MB, and a dashboard of layout panels, a Tabulator table,
  and Astryx widgets takes 3.6 MB instead of 5.9 MB.
- A notebook saved with widget state is much smaller: 138 KB instead of 8.8 MB
  for 15 Astryx buttons.
- A widget subclass that sets its own `_css` or `_esm`, and a widget given its
  own `_anywidget_id`, syncs `_css` as before. A subclass's own `_css` still
  replaces the built-in stylesheet for its widgets, and in JupyterLab it now
  wins over that stylesheet also when it reaches the page first.
- The `_css` of a built-in widget is empty. CSS set there applies on top of the
  stylesheet, and in JupyterLab it still reaches every widget of the class. To
  change the text of the stylesheet, read it from the class, such as
  `str(ax.Button._css)`, in a subclass.

Fixed:

- A `Tabulator` table no longer cuts off its rows or header when the first
  Astryx widget of a page appears after the table.
- A scrolled `Tabulator` table in a `TabPanel` tab is no longer blank after a
  switch to another tab and back.
- Assigning `Tabulator.columns` from Python now changes the columns shown.

## 0.10.1

This release sends the widget code compressed, about a third of its former size,
and brings the API reference up to date.

Changed:

- The kernel sends the widget code gzip-compressed, and the page unpacks it with
  `DecompressionStream`: 3.2 MB instead of 10 MB for Astryx widgets, and 3.5 MB
  instead of 11.3 MB for all widgets. A browser without `DecompressionStream`
  shows a load error that says so.
- The wheel holds the widget code compressed only, so an installed package is
  about 8 MB smaller.
- Restart running kernels after upgrading: a 0.10.0 kernel looks for code files
  that 0.10.1 no longer has.

Fixed:

- The API reference matches the code again and has pages for every public class,
  and its sidebar lists every module.
- API pages no longer repeat module names in return types or show
  reStructuredText roles, and the layout panels describe `fit_content`.

## 0.10.0

This release makes `ax.Table` send only the rows that change, so a table that
updates often no longer sends every row each time.

Added:

- `ax.Table.update_rows` merges fields into rows by row id, and `add_rows`
  appends rows, or prepends them with `top=True`.

Changed:

- `append_row`, `prepend_row`, `update_row`, and `remove_row` send only the
  affected row. `set_rows`, and an `update_row` that changes the row id, still
  send every row. A view that misses a change reloads every row once the kernel
  is free.
- `observe` on `props` no longer reports the row changes that send only the
  affected rows.
- Those row changes modify the `props["rows"]` list in place, so copy the list
  to keep the rows as they are.
- Assigning `props` with `rows` still replaces the rows. Assigning `props`
  without `rows` now keeps them.
- Saved and exported notebooks get every row at the end of a cell that changed
  rows. Rows changed outside a cell reach the synced state within a second, or,
  while a cell blocks the kernel's event loop, when that cell ends.

Fixed:

- In JupyterLab, widgets render while cells run, also with Run All, on a page
  that is connected when the kernel creates the first widget that needs their
  code, because that widget sends the code unasked. Before, such a page showed
  nothing until the kernel was free, and a load error after 10 seconds. A page
  that connects later, such as a reloaded one, still waits for the kernel.
- The unasked code, 10 MB for Astryx widgets, also goes to a page that already
  has it, such as after Restart and Run All.
- A `Tabulator` view that renders while a background thread changes rows no
  longer applies that change twice.

## 0.9.2

- Update the bundled Astryx, Lumino, CodeMirror, KaTeX, and Mermaid dependencies.
- Refresh the JupyterLab test environment and documentation site dependencies.

## 0.9.1

This release ships the same package as 0.9.0 with a CI fix.

Fixed:

- The browser tests no longer fail when JupyterLab cancels a pending kernel
  request, an error that names no widget code and made CI fail at random.

## 0.9.0

This release adds a Markdown editor with a live preview, renders math and
Mermaid diagrams in every Astryx Markdown view, and lets the workbench place
the editor pane.

Added:

- `anylumino.MarkdownEditor` edits Markdown files in closable tabs. Its File
  menu has New, Open, Save, and Save as with icons and keyboard shortcuts, the
  path of the selected file shows under the menu, a tab title starts with `*`
  while its text differs from the saved file, and closing such a tab asks
  whether to save or discard the changes.
- `ax.MarkdownEditorPane` puts a CodeMirror 6 source editor beside its
  rendered view, with a draggable split that can hide either side. The source
  is highlighted, Python code blocks included, and the view scrolls to the
  block holding the caret line.
- `ax.Markdown`, the chat messages, and the editor typeset inline math written
  as ``$`...`$`` and display math in `$$` blocks with KaTeX, and draw
  `mermaid` code blocks as diagrams. Plain `$...$` stays literal text.
- The workbench catalog has a `MarkdownEditorPane` component whose `on_change`
  runs with the new Markdown.
- `al.TabPanel(tabs_closable=True)` shows a close button on each tab, and
  `on_tab_close` registers what a close does.
- `al.MenuBar` items take a `shortcut`, such as `"Accel S"`, shown beside the
  item and active while focus is inside the widget that holds the menu bar.
  The bundled icons add `FolderOpen`, `Save`, and `SaveAs`.
- `ax.List(clickable=True)` sets `value` from a click on an item.
- Enums cover more fixed choices, such as `AvatarSize`, `PaginationVariant`,
  `TabLayout`, and `Autolink`. Every choice still accepts its string value.
- The bundle includes `katex` 0.18.11, `mermaid` 12.3.0, and CodeMirror 6.

Changed:

- Widget classes that share a stylesheet inject it once per page instead of
  once per class, and the KaTeX fonts load once, which keeps typing responsive
  in pages with many widgets.
- The Astryx bundle grows from 3.0 MB to 9.3 MB with KaTeX, Mermaid, and
  CodeMirror.
- The folder dialogs list entries in one clickable list, so changing folders
  takes tens of milliseconds instead of most of a second.

## 0.8.0

This release adds `al.Tabulator`, a virtualized data grid built on Tabulator
6.7 for large and live data.

Added:

- `al.Tabulator` takes Tabulator column definitions and options under
  Tabulator's own names. Python holds the rows; `update_rows`, `add_rows`,
  `upsert_rows`, and `delete_rows` send only the changed rows, and a view that
  misses a change reloads every row.
- A pandas or polars DataFrame travels as Arrow IPC when `pyarrow` is
  installed. `transport` takes a `Transport` to force JSON or Arrow.
- `selected`, `on_select`, `on_edit` with a `CellEdit`, `on_click`, and
  `on_action` report selection, cell edits, and row clicks.
- `al.JsCode` passes a JavaScript function wherever Tabulator takes one.
  Tabulator's `datetime` formatter, sorter, and editors work by name.
- The workbench catalog has a `Tabulator` component. Its columns and options
  take JavaScript functions as `{"$js": "<source>"}`, so an agent program can
  run JavaScript in the page that shows the workbench.
- The bundle includes `tabulator-tables` 6.7.1, `luxon` 3.7.2, and
  `@uwdata/flechette` 2.8.0.

## 0.7.0

This release fixes defects across the layout widgets, the Astryx widgets, the
native pickers, and the workbench, and adds checks that keep the Python classes
and the browser code in agreement.

Breaking changes:

- Option values are strings. `ax.SelectionSlider([1, 2, 3]).value` is `"1"`,
  not `1`, and a selection after a drag is a string too, as it already was.
  `ax.Selector([1, 5, 10], value=5)` renders, and its `value` is `"5"`.
- `label`, `variant`, `disabled`, and `icon` live in their traits only, not
  also in `props`. Assigning one of them after display now updates the widget.
- `ComponentWidget` no longer has the traits `tag`, `indeterminate`,
  `placement`, `orientation`, `icon_src`, `icon_size`, and `attributes`, and
  `astryx.Widget` no longer has `theme`; no frontend read them. `last_action`
  and `component_family` stay as Python attributes but no longer sync.
- `FieldStatus` keeps its placement in the `variant` trait and its status type
  in `props["type"]`. Before, the `variant` trait held the status type.
- `workbench.openui.parse` returns a `ParseResult` with attributes, such as
  `result.errors`, instead of a dictionary.

Fixed:

- `stretches`, `sizes`, and `areas` stay with their child when children move,
  are reassigned, or are added, as they did on removal.
- A scrolling `BoxPanel` applies `spacing`.
- A toolbar action or menu item with `separator: True` renders a separator.
- Menus on one page that share an action id show their own icons.
- A widget whose code does not arrive shows why instead of staying blank, and a
  later widget retries.
- `Table.append_row` and `prepend_row` work on tables with generated row ids.
  Table rows keep keys outside `columns`, so row flags such as `selectable`
  work, and widening `columns` shows the values rows already had.
- `Table(select_all_label=...)`, `Pagination(disabled=...)`,
  `ContextMenu(disabled=...)`, and `ButtonGroup(disabled=...)` take effect.
- `Typeahead` and `Tokenizer` with a Python `search` show picked items, and a
  `Tokenizer` adds each pick to the earlier ones. A widget change during a
  search keeps its results.
- A child widget keeps its state when its parent hides and shows it, such as a
  `SplitPanel` in an unselected tab or a reopened `Dialog`, and stays one view.
- `FileInput` shows the chosen file.
- An Astryx `AccordionPanel` drops a removed child from its open keys and runs
  no callback while it is built.
- `DatePicker`, `TimePicker`, and `DatetimePicker` store a `date`, `time`, or
  `datetime` assigned after construction as an ISO string. `DatetimePicker`
  syncs a value only when it has both a date and a time and keeps seconds on a
  date edit. The time popup starts from the current value, and the pickers
  release their listeners and apply a changed `continuous_update`.
- The workbench returns to Ready after any failed turn, import, or restore,
  such as an import of a file that is not UTF-8. A stop between the reply and
  its apply leaves the UI unchanged, and a stopped turn leaves no tool call
  running.
- A program that uses an undefined name is rejected with the name and its
  statement, and a string used as a child names its statement.
- The workbench shows the agent's own error when the CLI then exits with an
  error status, and the CLI's error output when it exits before reading a
  large prompt.
- `Workbench(session=..., cwd=...)` uses the given directory for a restored
  session.
- A new workbench on a session stops the turn an earlier workbench still runs
  on it, and marimo stops a running turn when its cell runs again.
- Chat messages posted from another thread during a reply are kept.

Added:

- `make test-browser` runs browser tests in JupyterLab under headless
  Chromium, and CI runs them.
- A contract test fails when a synced trait is unread by the browser code, a
  component name is not registered there, or a message type has no handler.
- An unknown component name renders an error in the output.
- `npm test` checks the widget sources for undefined names.

Changed:

- The Astryx frontend is a table of component specs, split into modules by
  widget family.
- The workbench catalog reads option values from constructor annotations, not
  from docstrings.
- `docs/openui.md` describes the shipped OpenUI design.

## 0.6.4

This release fixes JupyterLab's layout when an anylumino layout widget renders,
and builds Astryx from a release.

Fixed:

- Displaying a layout widget in JupyterLab no longer collapses the JupyterLab
  window to a grey page. The bundled Lumino styles overrode JupyterLab's own
  layout rules since 0.6.0.
- The `PowerSearch` docstring example gives each operator and filter a typed
  value, which Astryx 0.7.12 requires to render it.
- A README example used an undefined `next_order_rows`; it uses
  `next_order_snapshot`.

Changed:

- The frontend uses Astryx 0.7.12 instead of a canary build.
- The README shows the quick start, the workbench, and an Astryx dashboard
  rendered in JupyterLab.

## 0.6.3

This release ships the complete list of third-party licenses.

Fixed:

- `THIRD_PARTY_LICENSES.md` in the wheel lists every package that the frontend
  bundles include, with its notice. The 0.6.0, 0.6.1, and 0.6.2 wheels missed
  the Astryx themes and richtext, Lexical, and `@preact/signals-core`, and
  listed older versions of Astryx, Lumino widgets, React, and lucide-react.

## 0.6.2

This release fixes the workbench's charts, file dialogs, and menus in marimo.

Fixed:

- A Plotly chart in a workbench UI shows what `setup` added to it in marimo.
  Before, marimo drew the chart with empty axes, because the figure lost its
  traces before its frontend first rendered.
- The workbench's Export and Import dialogs open in marimo. Before, they did
  nothing when clicked.
- Clicking an option in a `Selector`, `DropdownMenu`, or `ContextMenu` selects
  it in marimo. Before, the click only closed the list. The frontend uses an
  Astryx canary build with the fix until Astryx releases it.

Added:

- `notebooks/marimo_workbench.py` opens the workbench with a real agent in
  marimo.

## 0.6.1

This release builds the workbench's UI in marimo, without waiting for a marimo
change.

Fixed:

- In a marimo cell, the workbench runs its turns on a `mo.Thread` that the cell
  starts, so the widgets a reply builds belong to that cell and close when it
  reruns. Before, building a reply's UI failed in marimo with an
  `AssertionError`. Outside marimo, such as in JupyterLab, nothing changes, and
  anylumino does not import marimo.

## 0.6.0

This release adds Astryx app frames, rich text, status widgets, and six
bundled themes, loads each frontend bundle once per page instead of once per
widget, and runs the widgets in marimo. Widgets now need a running kernel, so
read the breaking change below.

Breaking changes:

- Widgets load their frontend bundle from Python through a widget message, so
  they render only with a running kernel. A notebook saved with widget state
  no longer shows the widgets without one. In exchange, a page with 81 widgets
  uses about 35 MB of browser memory instead of 757 MB.

Added:

- Astryx widgets for app frames and navigation: `AppShell`, `Layout`,
  `TopNav`, `SideNav`, `NavIcon`, `HStack`, and `VStack`. A slot takes a list
  of widgets and stacks them.
- Astryx `Stepper`, `Timer`, `Indicator`, `OverflowList`, and
  `ComplexSelector`, and `Toast`, whose `notify` shows notifications from
  Python.
- `RichTextEditor` and `RichTextView`, which exchange Markdown.
- The workbench catalog and its component skill cover the new widgets.
- `BundledTheme` and the butter, chocolate, gothic, matcha, stone, and y2k
  Astryx themes: `ax.BuiltTheme(ax.BundledTheme.MATCHA)` needs no CSS path.
- Every widget class has a docstring example, and its API reference page shows
  a screenshot of it. `make docs-screenshots-components` captures them with
  Playwright.
- `notebooks/marimo_workbench_fake_agent.py` runs the workbench in marimo.
  Building a reply's UI there needs a marimo release that runs widget messages
  as part of the cell that created the widget; marimo 0.25.2 does not.

Fixed:

- `label_hidden` on `NumberInput`, `Slider`, `MultiSelector`, `DateInput`,
  `DateRangeInput`, `DateTimeInput`, `TimeInput`, and `ComplexSelector` was
  ignored, so an input inside a `Field` or `InputGroup` repeated its label.
- In marimo and other hosts without JupyterLab's Lumino stylesheet, inactive
  tabs of `TabPanel` and the other Lumino panels stayed visible and covered the
  selected one.
- `AppShell` no longer stretches to the window height inside a notebook output.

## 0.5.0

This release lets notebook skills add OpenUI components for their libraries'
widgets, and lets notebook code start, export, and import the workbench. The
export call changed, so read the breaking change below.

Breaking changes:

- `Workbench.export` takes the file path, such as
  `workbench.export("exports/sales.py")`, instead of a folder and a name.
  Exporting before a UI exists writes nothing and says so in the chat.

Added:

- A skill folder can hold a `components.py` whose `COMPONENTS` list adds
  OpenUI components, such as a chart widget from another library. The program
  lays them out like built-in components, the agent sees them in its prompt,
  and exported files import their modules.
- `Workbench(prompt=...)` sends a first chat message when the workbench is
  created, so a cell can start a turn.
- `workbench.import_file` accepts a string path, so another cell can import an
  exported file.
- `Table.columns` can be assigned after the table is created; the rows stay.

Fixed:

- An exported file no longer imports a name twice when the UI code and the
  callbacks both import it, such as `Event` from `anylumino.workbench`.

## 0.4.0

This release makes option values enums across the library and gives the
workbench's generated UI a cleaner contract. Both change user code, so read the
breaking changes below.

Breaking changes:

- Keywords that take a fixed set of values, such as `size`, `variant`, or
  `orientation`, now reject unknown values with a `ValueError` that lists the
  allowed ones. Before, an unknown value was passed to Astryx and rendered
  wrong without an error. Valid strings keep working.
- The workbench generates `UI` as a subclass of `anylumino.workbench.View`
  instead of `ax.Stack`. The root widget is `ui.widget`; anylumino containers
  and notebook cells still accept the `UI` itself. Statement names are now free
  except `app` and `widget`.
- Workbench handlers receive an `Event` with `source`, `value`, and `context`
  attributes instead of a dict: write `event.value`, not `event["value"]`.
- An `App` drives one UI: a second `UI(app)` raises `RuntimeError`.

Added:

- `StrEnum`s for the option values: 62 in `anylumino.astryx`, such as `Size`,
  `Density`, `ButtonVariant`, and `ColorMode`, and `Orientation`, `Direction`,
  `TabPlacement`, and `DockMode` in `anylumino`.
- `anylumino.workbench.Agent` for the agent CLIs, and the chat enums
  `ChatRole`, `MessageStatus`, and `ToolCallStatus` in `anylumino.astryx`.
- The workbench catalog reads option values from the enum annotations.

## 0.3.0

This release lets the workbench use a notebook's own libraries through
skills, and makes layout panels fit content that changes size, such as charts.

- Added `Workbench(skills=[...])` for skill folders in the Claude Code format,
  a `SKILL.md` with `name` and `description` front matter. The agent sees each
  skill's name and description and loads it when it needs it: Claude as a
  plugin for each turn, Codex by path. The skill paths are saved with the
  session.
- Layout panels with `fit_content` now follow their children: they refit when a
  child's content changes size, such as a chart frame that gains or loses
  panes, keep the fitted height instead of resetting to `height`, and split
  panels measure their panes like boxes, so they can also shrink.
- A container's `widgets` can be assigned objects that expose a `.widget`, such
  as a lightweight-charts `NotebookChart`, as the constructors already allowed.
- A click inside a layout panel no longer re-notifies children that are already
  shown, which reset a chart's visible range.
- Closing a workbench UI no longer fails on child widgets without a `widgets`
  trait, such as a chart's widget.

## 0.2.1

- GitHub releases now carry the version's changelog entry as their notes,
  instead of only a link to the compare view. The Release workflow stops
  before publishing when the changelog has no entry for the tagged version.

## 0.2.0

This release adds the workbench: build notebook UIs by chatting with a local
coding agent, then export them as plain Python.

- Added `anylumino.workbench.Workbench`, which builds notebook UIs by chatting
  with a local Claude Code or Codex CLI. The agent writes an OpenUI program and
  an `App` subclass with the callbacks; the workbench shows the live UI, the
  program, the generated Python, and the callbacks. Turns run read-only, named
  sessions resume the agent's conversation, and `model` and `effort` choose the
  agent's model and reasoning effort. The workbench needs `node` on `PATH`.
- The workbench catalog covers layout panels, cards, text, inputs, badges,
  tables, code blocks, Plotly figures through `Plot`, and namespace widgets.
  Handlers can fill an empty container for content that repeats per data item.
- Workbench **Export** writes one Python file with the OpenUI program, the `UI`
  class, and the `App` class. `anylumino.workbench.load(path, **namespace)`
  shows it in a notebook, and the file also imports as a module. **Import**
  reads an edited export back and asks the agent to reconcile a hand-edited
  `UI` class.
- Added `ax.Chat`, assembled from the Astryx chat components, with submit and
  stop events.
- Layout and tab panels refit when their container resizes, and a
  `fit_content` tab panel follows content changes.
- Added the `suppress_shortcuts` layout trait, so typing inside a panel does
  not trigger notebook shortcuts.
- Long Astryx chat system messages wrap instead of being clipped.

## 0.1.1

- Astryx value widgets now run `callbacks`, `on_click`, and `on_action` on every
  `value` change, matching the native date and time controls.
- Added a release workflow that builds the distributions, attaches them to the
  GitHub release, and publishes to PyPI from a `v*` tag.
- Published the documentation to GitHub Pages and linked it from the readme.
- Added runnable examples with screenshots to the documentation.

## 0.1.0

Initial public release.

- Lumino layout widgets: `TabPanel`, `SplitPanel`, `DockPanel`, `Toolbar`,
  `MenuBar`, and `CommandPalette`, composing child anywidgets through the
  anywidget 0.11 composition API.
- Astryx notebook components for inputs, layout panels, tables, surfaces, and
  overlays, with brand and theme wrappers and Python-backed search.
- Browser-native date, time, and datetime controls.
- Shared activation callbacks through `on_click`, `on_action`, and the
  `callbacks` constructor arguments.
- Rendering inside shadow DOM hosts such as marimo.
- Fumadocs documentation site with generated API reference pages.
- Documented the `uv` build, validation, TestPyPI, and PyPI release workflow.
- Added contributor setup and verification guidance.
