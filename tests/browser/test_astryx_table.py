import re

import pytest
from playwright.sync_api import expect

ROW_CHECKBOXES_JS = """(output) => [...output.querySelectorAll("tr")].slice(1).map((row) =>
  row.querySelectorAll("input[type=checkbox]").length)"""


def test_row_flag_outside_the_columns_blocks_selection(notebook):
    nb = notebook(
        "import anylumino.astryx as ax\n"
        "table = ax.Table([{'id': 'x', 'a': 1, 'selectable': False}, {'id': 'y', 'a': 2}], "
        "columns=['a'], selects='multiple')\n"
        "table"
    )
    output = nb.output(0)
    output.get_by_text("Select all rows").wait_for(state="attached")

    assert output.evaluate(ROW_CHECKBOXES_JS) == [0, 1]
    assert nb.frontend_errors() == []


def test_select_all_label_names_the_select_all_checkbox(notebook):
    nb = notebook(
        "import anylumino.astryx as ax\n"
        "ax.Table([{'id': 'x', 'a': 1}], columns=['a'], selects='multiple', select_all_label='Pick every row')"
    )
    output = nb.output(0)

    output.get_by_text("Pick every row").wait_for(state="attached")
    assert output.get_by_text("Select all rows").count() == 0


def expect_cells(nb, cells, views=(0, 2)):
    for index in views:
        expect(nb.output(index).locator("tbody td")).to_have_text(cells)


# Changes a table until the test creates `stop`, so the kernel answers no message in between.
BLOCKING_LOOP = """
for step in range(1, 600):
    table.update_rows([{'id': 'x', 'a': step}])
    if Path('__STOP__').exists():
        break
    time.sleep(0.1)
table.add_rows([{'id': 'y', 'a': -1}])
"""
BLOCKING_SETUP = (
    "import time\nfrom pathlib import Path\nimport anylumino.astryx as ax\nfrom IPython.display import display\n"
    "table = ax.Table([{'id': 'x', 'a': 0}], columns=['id', 'a'])\n"
)


@pytest.mark.parametrize(
    "cells",
    [
        pytest.param([BLOCKING_SETUP + "display(table)" + BLOCKING_LOOP], id="one-cell"),
        pytest.param([BLOCKING_SETUP + "ax.Stack([table])", BLOCKING_LOOP], id="dashboard-run-all"),
    ],
)
def test_rows_show_while_a_cell_blocks_the_kernel(notebook, lab, request, cells):
    stop = lab.root / f"stop-{request.node.callspec.id}"
    nb = notebook(*[cell.replace("__STOP__", stop.name) for cell in cells], wait=False)
    shown = nb.output(0).locator("tbody td")
    try:
        expect(shown.nth(1)).to_have_text(re.compile(r"^[1-9][0-9]*$"), timeout=30_000)
        expect(shown.nth(1)).not_to_have_text(shown.nth(1).inner_text())
        assert nb.page.locator(".jp-NotebookPanel .jp-InputPrompt", has_text="*").count() > 0
    finally:
        stop.touch()

    expect_cells(nb, ["x", re.compile(r"^[1-9][0-9]*$"), "y", "-1"], views=(0,))
    last = nb.value("table.rows[0]['a']")
    expect_cells(nb, ["x", str(last), "y", "-1"], views=(0,))
    assert nb.frontend_errors() == []


def test_a_view_does_not_wait_for_a_reply_that_never_comes(notebook):
    nb = notebook(
        "import anylumino.astryx as ax\n"
        "table = ax.Table([{'id': 'x', 'a': 1}], columns=['id', 'a'])\n"
        "handle = table._handle_frontend_message\n"
        "table.on_msg(handle, remove=True)\n"
        "table.on_msg(lambda w, content, buffers: content.get('type') == 'table-snapshot' or handle(w, content, buffers))\n"
        "table"
    )
    expect_cells(nb, ["x", "1"], views=(0,))

    # A change that the views never receive, as when the server drops messages
    nb.execute("table._revision += 1\ntable.update_rows([{'id': 'x', 'a': 2}])")
    expect_cells(nb, ["x", "2"], views=(0,))


def test_row_changes_reach_every_view(notebook):
    nb = notebook(
        "import anylumino.astryx as ax\n"
        "table = ax.Table([{'id': 'x', 'a': 1}, {'id': 'y', 'a': 2}], columns=['id', 'a'])\n"
        "table",
        "table.update_rows([{'id': 'y', 'a': 3}])\ntable.add_rows([{'id': 'z', 'a': 4}], top=True)\ntable.remove_row('x')",
        "ax.Stack([table])",
    )
    expect_cells(nb, ["z", "4", "y", "3"])

    nb.execute("table.update_rows([{'id': 'z', 'a': 5}])\ntable.add_rows([{'id': 'w', 'a': 6}])")
    expect_cells(nb, ["z", "5", "y", "3", "w", "6"])

    nb.execute("table.set_rows([{'id': 'v', 'a': 7}, {'id': 'u', 'a': 8}])")
    expect_cells(nb, ["v", "7", "u", "8"])

    # A view that misses a change asks for every row again.
    nb.execute("table._revision += 1\ntable.update_rows([{'id': 'u', 'a': 9}])")
    expect_cells(nb, ["v", "7", "u", "9"])

    assert nb.frontend_errors() == []
