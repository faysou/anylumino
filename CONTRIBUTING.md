# Contributing

Install the development dependencies and build the frontend before running the
checks:

```sh
uv sync --group dev
npm ci
npm run build
```

Run `uv run --no-sync pytest` for Python tests, `npm test` for frontend tests
and the undefined-name check on the widget sources, and `make docs-check` for generated API pages, documentation links, linting,
types, and the production documentation build. Keep generated frontend bundles
current by running `npm run build` after frontend changes, and regenerate
`THIRD_PARTY_LICENSES.md` with `npm run licenses` after frontend dependency
changes. The build writes the bundles gzip-compressed and rewrites one only when
its code changes. A bundle carries its stylesheet, which the loader puts on the
page, and the `.css` file beside it stays as the `_css` of its widget classes.
The pages under `content/docs/api` hold the source of each public method, so run
`make docs-reference` after a change to the Python package. CI verifies the
bundles, the license file, and the API pages.

`make test-browser` runs the tests in `tests/browser`, which the default pytest
run skips. Each one runs a small notebook in a JupyterLab server of its own under
headless Chromium and checks the rendered widgets and the kernel state. Install
the browser once with `uv run --no-sync playwright install chromium`.

To test against a local anywidget checkout in `../anywidget`, run
`make install-dev-anywidget-local`. It builds the checkout's frontend with
`pnpm` and installs the checkout as an editable package into the anylumino
environment. `pyproject.toml` and `uv.lock` stay unchanged, so use
`uv run --no-sync` afterwards: a plain `uv run` or `uv sync` reinstalls
anywidget from PyPI. Run the target again after frontend changes in the
checkout, and set `ANYWIDGET_LOCAL` to use another path.

Keep pull requests focused. Add or update a runnable notebook when a change
introduces a user-facing widget pattern, and update the relevant documentation
when public behavior changes.

Releases run from a `v*` tag. Bump the version in `pyproject.toml`, add a
`## <version>` section to `CHANGELOG.md`, tag the release commit, and push the
tag. The Release workflow builds the distributions, publishes them to PyPI
through Trusted Publishing, and attaches them to the GitHub release, whose
notes come from that changelog section through `scripts/release_notes.py`. The
workflow fails before publishing when the section is missing.
