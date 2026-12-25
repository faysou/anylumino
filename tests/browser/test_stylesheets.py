from __future__ import annotations

import pytest


# One rule of each family's stylesheet that no browser or JupyterLab default gives.
FAMILY_RULES = """
const RULES = [
  [".anylumino-AstryxWidgetHost", "lineHeight", "17.55px"],
  [".anylumino-TabPanelHost", "minHeight", "180px"],
  [".anylumino-LayoutHost", "minHeight", "160px"],
  [".anylumino-ActionHost", "minWidth", "220px"],
  [".anylumino-Tabulator", "maxWidth", "100%"],
  [".anylumino-NativeControl", "minWidth", "180px"],
];
"""

# Records the hosts that have no stylesheet when the page first reports them.
WATCH_UNSTYLED_JS = FAMILY_RULES + """
window.__anyluminoHosts = 0;
window.__anyluminoUnstyled = [];
const seen = new WeakSet();
new MutationObserver(() => {
  for (const [selector, property, expected] of RULES) {
    for (const node of document.querySelectorAll(selector)) {
      if (seen.has(node)) {
        continue;
      }
      seen.add(node);
      window.__anyluminoHosts += 1;
      const value = getComputedStyle(node)[property];
      if (value !== expected) {
        window.__anyluminoUnstyled.push(`${selector} ${property}: ${value}`);
      }
    }
  }
}).observe(document, { childList: true, subtree: true });
"""

UNSTYLED_JS = "() => {" + FAMILY_RULES + """
  return RULES.flatMap(([selector, property, expected]) =>
    [...document.querySelectorAll(selector)]
      .map((node) => getComputedStyle(node)[property])
      .filter((value) => value !== expected)
      .map((value) => `${selector} ${property}: ${value}`),
  );
}"""

# How often the page holds the text of each bundle stylesheet, in any <style>.
COPIES_JS = """() => {
  const texts = [...document.querySelectorAll("style")].map((style) => style.textContent);
  return [...document.querySelectorAll('style[id^="anylumino-bundle-css-"]')]
    .map((style) => [style.textContent.length > 0, texts.filter((text) => text === style.textContent).length]);
}"""

ALL_FAMILIES = """
from IPython.display import display
import anylumino as al
import anylumino.astryx as ax

buttons = [ax.Button(f"Run {index}") for index in range(12)]
text = ax.Text("Ready")
tables = [al.Tabulator([{"id": 1, "symbol": "ES"}], height=160) for _ in range(2)]
panels = [
    al.TabPanel({"one": al.TextWidget("first")}),
    al.SplitPanel([al.TextWidget("left"), al.TextWidget("right")]),
    al.VBox([al.DatePicker(), al.TimePicker()]),
    al.Toolbar([{"id": "go", "label": "Go"}]),
]
display(*buttons, text, *tables, *panels)
"""


def test_each_stylesheet_is_on_the_page_once_and_no_widget_shows_without_it(notebook):
    nb = notebook(ALL_FAMILIES, init_script=WATCH_UNSTYLED_JS)
    nb.page.wait_for_function("() => window.__anyluminoHosts >= 20", timeout=60_000)

    # Astryx, Tabulator, the three layout bundles, and the native controls.
    assert nb.page.evaluate(COPIES_JS) == [[True, 1]] * 6
    assert nb.page.evaluate("() => window.__anyluminoUnstyled") == []
    assert nb.value("[widget._css for widget in [*buttons, text, *tables, *panels]]") == [""] * 19
    assert nb.frontend_errors() == []


def test_the_stylesheets_stay_when_widgets_close(notebook):
    nb = notebook(ALL_FAMILIES)
    nb.page.wait_for_selector(".anylumino-NativeControl", timeout=60_000)

    nb.execute("for widget in [*buttons[1:], tables[0], panels[0]]:\n    widget.close()")
    nb.page.wait_for_function("() => document.querySelectorAll('.anylumino-AstryxWidgetHost').length === 2", timeout=10_000)

    assert nb.page.evaluate(COPIES_JS) == [[True, 1]] * 6
    assert nb.page.evaluate(UNSTYLED_JS) == []
    assert nb.frontend_errors() == []


BUNDLE_STYLES_JS = """(count) => [...document.querySelectorAll('style[id^="anylumino-bundle-css-"]')]
  .filter((style) => style.textContent).length === count"""

RUN_CELL_JS = """async (index) => {
  window.jupyterapp.shell.currentWidget.content.activeCellIndex = index;
  await window.jupyterapp.commands.execute("notebook:run-cell");
}"""

# Each cell's height as the table set it and as its text needs it.
CELL_HEIGHTS_JS = """() => [...document.querySelectorAll(".tabulator-cell")]
  .map((cell) => [parseInt(cell.style.height, 10), cell.scrollHeight])"""

# The first row in view, and how far the table is scrolled sideways.
TABLE_POSITION_JS = """() => {
  const holder = document.querySelector(".tabulator-tableholder");
  const top = holder.getBoundingClientRect().top;
  const first = [...holder.querySelectorAll(".tabulator-row")].find((row) => row.getBoundingClientRect().bottom > top + 1);
  return first ? [first.querySelector(".tabulator-cell").textContent, holder.scrollLeft] : null;
}"""

# A 200 row table that is wider than its output.
WIDE_TABLE = (
    "al.Tabulator([{'id': index, 'name': 'n'} for index in range(200)], "
    "[{'field': 'id', 'width': 900}, {'field': 'name', 'width': 900}], height=200)"
)


def assert_cells_fit(page) -> None:
    heights = page.evaluate(CELL_HEIGHTS_JS)
    assert heights != []
    assert [needed for _, needed in heights] == [height for height, _ in heights]


def test_a_table_measures_again_when_a_later_stylesheet_restyles_the_page(notebook):
    nb = notebook(
        "import anylumino as al\nimport anylumino.astryx as ax\nlater = False",
        WIDE_TABLE,
        "ax.Button('later') if later else None",
    )
    nb.page.wait_for_selector(".tabulator-cell", timeout=60_000)
    nb.page.eval_on_selector(".tabulator-tableholder", "(holder) => { holder.scrollTop = 1200; holder.scrollLeft = 300; }")
    nb.page.wait_for_timeout(500)
    position = nb.page.evaluate(TABLE_POSITION_JS)
    height = nb.page.evaluate(CELL_HEIGHTS_JS)[0][0]

    # The Astryx reset, which this first Astryx widget brings, sets the line height of the whole page.
    nb.execute("later = True")
    nb.page.evaluate(RUN_CELL_JS, 2)
    nb.page.wait_for_function(BUNDLE_STYLES_JS, arg=2, timeout=60_000)
    nb.page.wait_for_timeout(1000)

    assert_cells_fit(nb.page)
    assert nb.page.evaluate(CELL_HEIGHTS_JS)[0][0] > height
    # The rows are taller now; the table still starts at the row it showed.
    assert position != ["0", 0]
    assert nb.page.evaluate(TABLE_POSITION_JS) == position
    assert nb.frontend_errors() == []


def test_a_table_stays_as_it_is_when_a_later_stylesheet_leaves_its_rows_fitting(notebook):
    nb = notebook(
        "import anylumino as al",
        "al.Tabulator([{'id': index} for index in range(200)], [{'field': 'id'}], height=200)",
        "box = al.VBox([al.TextWidget('x')], height=200); box",
    )
    nb.page.wait_for_selector(".anylumino-LayoutChild", timeout=60_000)
    nb.page.wait_for_selector(".tabulator-cell", timeout=60_000)
    # Partway into a row, which a redraw would not come back to.
    nb.page.eval_on_selector(".tabulator-tableholder", "(holder) => { holder.scrollTop = 1210; }")
    nb.page.wait_for_timeout(500)

    nb.execute("box.add_widget(al.DatePicker())")
    nb.page.wait_for_function(BUNDLE_STYLES_JS, arg=3, timeout=60_000)
    nb.page.wait_for_timeout(1000)

    assert nb.page.eval_on_selector(".tabulator-tableholder", "(holder) => holder.scrollTop") == 1210
    assert nb.frontend_errors() == []


def test_a_new_widget_leaves_an_open_cell_editor(notebook):
    nb = notebook(
        "import anylumino as al",
        "al.Tabulator([{'c0': f'v{i}'} for i in range(20)], [{'field': 'c0', 'editor': 'input'}], height=220)",
        "box = al.VBox([al.TextWidget('x')], height=200); box",
    )
    nb.page.wait_for_selector(".anylumino-LayoutChild", timeout=60_000)
    nb.page.wait_for_selector(".tabulator-cell", timeout=60_000)
    nb.page.wait_for_timeout(1500)
    nb.page.locator(".tabulator-cell").first.click()
    nb.page.keyboard.type(" HALF")

    # The date picker brings a stylesheet that leaves the rows as high as they are.
    nb.execute("box.add_widget(al.DatePicker())")
    nb.page.wait_for_function(BUNDLE_STYLES_JS, arg=3, timeout=60_000)
    nb.page.wait_for_timeout(1000)

    assert nb.page.locator(".tabulator-editing input").input_value() == "v0 HALF"
    assert nb.frontend_errors() == []


def test_an_empty_table_measures_its_header_again(notebook):
    nb = notebook(
        "import anylumino as al\nimport anylumino.astryx as ax\nlater = False",
        "al.Tabulator([], [{'field': 'a', 'headerFilter': 'input'}, {'field': 'b'}], height=150)",
        "ax.Button('later') if later else None",
    )
    nb.page.wait_for_selector(".tabulator-header-filter", timeout=60_000)
    headers = "(headers) => headers.map((header) => [header.clientHeight, header.scrollHeight])"
    before = nb.page.eval_on_selector_all(".tabulator-col", headers)

    nb.execute("later = True")
    nb.page.evaluate(RUN_CELL_JS, 2)
    nb.page.wait_for_function(BUNDLE_STYLES_JS, arg=2, timeout=60_000)
    nb.page.wait_for_timeout(1000)
    after = nb.page.eval_on_selector_all(".tabulator-col", headers)

    assert [needed for _, needed in after] == [height for height, _ in after]
    assert after[0][0] > before[0][0]
    assert nb.frontend_errors() == []


def test_a_grouped_table_takes_data_after_a_later_stylesheet(notebook):
    nb = notebook(
        "import anylumino as al\nimport anylumino.astryx as ax",
        "t = al.Tabulator([{'id': i, 'g': i // 5, 'x': 'value'} for i in range(40)], [{'field': 'x'}], "
        "height=220, options={'groupBy': 'g'}); t",
        # The button brings the Astryx stylesheet, and the table measures again with a group header first.
        "ax.Button('Run')",
        "import asyncio\nawait asyncio.sleep(3)",
        "t.data = [{'id': 900, 'g': 1, 'x': 'fresh'}]",
    )
    nb.page.wait_for_timeout(4000)

    assert nb.page.locator(".tabulator-row .tabulator-cell").all_inner_texts() == ["fresh"]
    assert nb.frontend_errors() == []


@pytest.mark.parametrize(("key", "value"), [("Enter", "v0 HALF"), ("Escape", "v0")])
def test_a_table_waits_for_an_open_cell_editor_before_it_measures_again(notebook, key, value):
    nb = notebook(
        "import anylumino as al\nimport anylumino.astryx as ax",
        "t = al.Tabulator([{'c0': f'v{i}'} for i in range(20)], [{'field': 'c0', 'editor': 'input'}], height=220); t",
        "box = al.VBox([al.TextWidget('x')], height=200); box",
    )
    nb.page.wait_for_selector(".anylumino-LayoutChild", timeout=60_000)
    nb.page.wait_for_selector(".tabulator-cell", timeout=60_000)
    nb.page.wait_for_timeout(1500)
    height = nb.page.evaluate(CELL_HEIGHTS_JS)[1][0]
    nb.page.locator(".tabulator-cell").first.click()
    nb.page.keyboard.type(" HALF")

    # The kernel adds the widget, so the page focus does not move.
    nb.execute("box.add_widget(ax.Button('later'))")
    nb.page.wait_for_function(BUNDLE_STYLES_JS, arg=3, timeout=60_000)
    nb.page.wait_for_timeout(1000)

    assert nb.page.locator(".tabulator-editing input").input_value() == "v0 HALF"
    assert nb.page.evaluate(CELL_HEIGHTS_JS)[1][0] == height

    nb.page.keyboard.press(key)
    nb.page.wait_for_timeout(1000)

    assert_cells_fit(nb.page)
    assert nb.page.evaluate(CELL_HEIGHTS_JS)[1][0] > height
    assert nb.value("t.data[0]['c0']") == value
    assert nb.frontend_errors() == []


@pytest.mark.parametrize("options", [{}, {"renderVertical": "basic"}], ids=["virtual", "basic"])
def test_a_table_in_a_tab_keeps_its_rows_across_tab_switches(notebook, options):
    nb = notebook(
        "import anylumino as al\nimport anylumino.astryx as ax",
        f"table = al.Tabulator([{{'id': index}} for index in range(1000)], [{{'field': 'id'}}], height=150, options={options})\n"
        "al.TabPanel({'table': table, 'other': al.TextWidget('other')}, height=220)",
        "box = al.VBox([al.TextWidget('x')], height=200); box",
    )
    nb.page.wait_for_selector(".anylumino-LayoutChild", timeout=60_000)
    nb.page.wait_for_selector(".tabulator-cell", timeout=60_000)
    nb.page.wait_for_timeout(1000)
    nb.page.eval_on_selector(".tabulator-tableholder", "(holder) => { holder.scrollTop = 3350; }")
    nb.page.wait_for_timeout(500)
    position = nb.page.evaluate(TABLE_POSITION_JS)

    def open_tab(label):
        nb.page.locator(".lm-TabBar-tabLabel", has_text=label).click()
        nb.page.wait_for_timeout(800)

    for _ in range(2):
        open_tab("other")
        open_tab("table")

        assert nb.page.evaluate(TABLE_POSITION_JS) == position

    # A later stylesheet restyles the page while the table is hidden.
    open_tab("other")
    nb.execute("box.add_widget(ax.Button('later'))")
    nb.page.wait_for_function(BUNDLE_STYLES_JS, arg=4, timeout=60_000)
    open_tab("table")

    assert_cells_fit(nb.page)
    assert nb.page.evaluate(TABLE_POSITION_JS) == position
    assert nb.frontend_errors() == []


def stylesheet_listeners(page) -> int:
    session = page.context.new_cdp_session(page)
    target = session.send("Runtime.evaluate", {"expression": "document"})["result"]["objectId"]
    listeners = session.send("DOMDebugger.getEventListeners", {"objectId": target})["listeners"]

    return sum(listener["type"] == "anylumino-stylesheet" for listener in listeners)


def test_a_closed_table_stops_listening_for_stylesheets(notebook):
    nb = notebook(
        "from IPython.display import display\nimport anylumino as al",
        "tables = [al.Tabulator([{'id': 1}], height=150) for _ in range(2)]\ndisplay(*tables)",
    )
    nb.page.wait_for_function("() => document.querySelectorAll('.tabulator-cell').length === 2", timeout=60_000)
    listening = stylesheet_listeners(nb.page)

    nb.execute("tables[0].close()")
    nb.page.wait_for_function("() => document.querySelectorAll('.tabulator-cell').length === 1", timeout=10_000)

    assert [listening, stylesheet_listeners(nb.page)] == [2, 1]
    assert nb.frontend_errors() == []


def test_css_set_on_one_widget_keeps_every_widget_styled(notebook):
    nb = notebook(
        "from IPython.display import display\nimport anylumino as al\nimport anylumino.astryx as ax",
        # A frontend of its own makes this subclass sync the stylesheet of its class in `_css`.
        "class Custom(ax.Button):\n    _esm = \"export default { render() {} }\"\nCustom('custom')",
        "marked = al.Tabulator([{'id': 1}], height=150, _css='.anylumino-Tabulator { letter-spacing: 3px; }')\nmarked",
        "tables = [al.Tabulator([{'id': 1}], height=150), al.Tabulator([{'id': 1}], height=150)]\ndisplay(*tables)",
        "buttons = [ax.Button('b'), ax.Button('c')]\ndisplay(*buttons)",
    )
    nb.page.wait_for_selector(".anylumino-AstryxWidgetHost button >> nth=1", timeout=60_000)
    nb.page.wait_for_function("() => document.querySelectorAll('.tabulator-cell').length === 3", timeout=60_000)
    nb.page.wait_for_timeout(1000)
    heights = "() => [...document.querySelectorAll('.anylumino-AstryxWidgetHost button')].map((b) => getComputedStyle(b).height)"
    before = nb.page.evaluate(heights)

    nb.execute("buttons[0]._css = buttons[0]._css + '.anylumino-AstryxWidgetHost { color: rgb(255, 0, 0); }'")
    nb.page.wait_for_timeout(2000)
    styles = "(nodes, property) => nodes.map((node) => getComputedStyle(node)[property])"

    assert nb.page.evaluate(heights) == before
    assert nb.page.evaluate(UNSTYLED_JS) == []
    # The CSS of one widget applies on top of the stylesheet, to its whole class as before.
    assert nb.page.eval_on_selector_all(".anylumino-AstryxWidgetHost", styles, "color") == ["rgb(255, 0, 0)"] * 2
    assert nb.page.eval_on_selector_all(".anylumino-Tabulator", styles, "letterSpacing") == ["3px"] * 3
    assert nb.frontend_errors() == []


def test_css_that_a_subclass_sets_wins_over_the_bundle_stylesheet(notebook):
    nb = notebook(
        "import anylumino.astryx as ax\n"
        "class Large(ax.Button):\n"
        '    _css = ".anylumino-AstryxWidgetHost { font-size: 17px; }"\n'
        "Large('Large')",
        "ax.Button('Plain')",
    )
    nb.page.wait_for_function("() => document.querySelectorAll('.anylumino-AstryxWidgetHost').length === 2", timeout=60_000)
    sizes = nb.page.eval_on_selector_all(".anylumino-AstryxWidgetHost", "(hosts) => hosts.map((h) => getComputedStyle(h).fontSize)")

    # The rule of the subclass names the host class as the bundle rule does, so the later one wins.
    assert sizes == ["17px", "17px"]
    assert nb.frontend_errors() == []
