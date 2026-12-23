import nbformat
import pytest

from jupyterlab_runner import run_notebook


def test_a_failing_cell_fails_the_run(lab):
    document = nbformat.v4.new_notebook(cells=[nbformat.v4.new_code_cell("raise ValueError('no such size')")])
    document.metadata["kernelspec"] = {"name": "python3", "display_name": "Python 3", "language": "python"}
    nbformat.write(document, lab.root / "failing.ipynb")
    page = lab.browser.new_page()

    try:
        with pytest.raises(RuntimeError, match=r"^failing\.ipynb: 1 cells failed: ValueError: no such size$"):
            run_notebook(page, lab.url, lab.token, "failing.ipynb", idle_ms=1000)
    finally:
        page.close()
