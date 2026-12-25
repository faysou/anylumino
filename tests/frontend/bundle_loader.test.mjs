import assert from "node:assert/strict";
import { createHash, randomUUID } from "node:crypto";
import test from "node:test";
import { gzipSync } from "node:zlib";

import { loaderSource } from "../../scripts/bundle-loader.mjs";

// The loader imports the bundle from a blob URL, which Node cannot import; a
// data URL of the same code stands in for it.
URL.createObjectURL = (blob) => blob.dataUrl;
URL.revokeObjectURL = () => {};
globalThis.Blob = class {
  constructor([code]) {
    this.dataUrl = `data:text/javascript,${encodeURIComponent(code)}`;
  }
};

// What Python sends: the message and its buffers.
function bundleMessage(code) {
  return [{ type: "anylumino-bundle" }, [gzipSync(code)]];
}

// The names of the stylesheet that the test loaders are built with.
const STYLE_HASH = createHash("sha256").update(".base {}").digest("hex").slice(0, 16);
const CLASS_STYLE = `anylumino-css-${STYLE_HASH}`;
const BUNDLE_STYLE = `anylumino-bundle-css-${STYLE_HASH}`;

// The parts of the DOM that the loader puts a stylesheet into.
class FakeHead {
  constructor(...styles) {
    this.styles = styles;
  }

  querySelector(selector) {
    const id = /^style\[id="(.*)"\]$/.exec(selector)?.[1];
    if (id !== undefined) {
      return this.styles.find((style) => style.id === id) ?? null;
    }
    assert.equal(selector, 'style[id^="anylumino-css-"]');
    return this.styles.find((style) => style.id.startsWith("anylumino-css-")) ?? null;
  }

  insertBefore(style, next) {
    this.styles.splice(next === null ? this.styles.length : this.styles.indexOf(next), 0, style);
  }
}

class FakeShadowRoot {
  adoptedStyleSheets = [];
}

globalThis.ShadowRoot = FakeShadowRoot;
globalThis.CSSStyleSheet = class {
  replaceSync(text) {
    this.text = text;
  }

  get cssRules() {
    return [{ cssText: this.text }];
  }
};

function fakeStyle(id = "", textContent = "") {
  return { id, textContent };
}

let dispatched = [];
const events = () => dispatched;

function fakeDocument(...styles) {
  const head = new FakeHead(...styles);
  const querySelector = (selector) => head.querySelector(selector);
  dispatched = [];
  const dispatchEvent = (event) => dispatched.push(event.type);
  globalThis.document = { head, querySelector, dispatchEvent, createElement: () => ({ ...fakeStyle(), className: "" }) };
  return head;
}

test.beforeEach(() => {
  fakeDocument();
});

function fakeModel(answer, state = {}) {
  // Listeners for the kernel's messages, and for changes of `_css`.
  const handlers = new Set();
  const changes = new Set();
  const listeners = (event) => (event === "change:_css" ? changes : handlers);
  const traits = { _anywidget_id: CLASS_STYLE, _css: "", ...state };
  const model = {
    sent: 0,
    handlers,
    changes,
    get: (name) => traits[name],
    set: (name, value) => {
      traits[name] = value;
      changes.forEach((callback) => callback());
    },
    on: (event, callback) => listeners(event).add(callback),
    off: (event, callback) => listeners(event).delete(callback),
    send: () => {
      model.sent += 1;
      if (answer !== undefined) {
        setTimeout(() => model.receive(...bundleMessage(answer)), 0);
      }
    },
  };
  model.receive = (content, buffers) => [...handlers].forEach((callback) => callback(content, buffers));
  return model;
}

function fakeElement(root = globalThis.document) {
  return {
    children: [],
    isConnected: true,
    getRootNode: () => root,
    replaceChildren(...children) {
      this.children = children;
    },
  };
}

// anywidget imports the loader once for every widget model; `copy` gives another of one bundle.
async function importLoader(pushWaitMs = 0, outfile = `${randomUUID()}.bundle.js`, copy = 0) {
  // A fresh outfile name gives each test its own globalThis key.
  const source = `${loaderSource(outfile, "code", { stylesheet: ".base {}", timeoutMs: 50, pushWaitMs })}// ${copy}`;
  return (await import(`data:text/javascript,${encodeURIComponent(source)}`)).default;
}

test("a bundle request with no answer shows the failure and lets the next widget retry", async () => {
  const loader = await importLoader();
  const silent = fakeModel(undefined);
  const el = fakeElement();

  await loader.render({ model: silent, el });

  assert.equal(el.children.length, 1);
  assert.equal(el.children[0].className, "anylumino-LoadError");
  assert.match(el.children[0].textContent, /did not send the widget code within 0.05 s/);
  assert.equal(silent.handlers.size, 0);

  const live = fakeModel('export default { render: ({ el }) => el.replaceChildren("rendered") };');
  const retried = fakeElement();
  await loader.render({ model: live, el: retried });

  assert.equal(live.sent, 1);
  assert.deepEqual(retried.children, ["rendered"]);
  assert.equal(live.handlers.size, 0);
});

test("widgets waiting on one request share the module it loads", async () => {
  const loader = await importLoader();
  const first = fakeModel('export default { render: ({ el }) => el.replaceChildren("shared") };');
  const second = fakeModel(undefined);
  const elements = [fakeElement(), fakeElement()];

  await Promise.all([loader.render({ model: first, el: elements[0] }), loader.render({ model: second, el: elements[1] })]);

  assert.equal(first.sent + second.sent, 1);
  assert.deepEqual(elements.map((el) => el.children), [["shared"], ["shared"]]);
});

test("a widget takes the bundle Python sends unasked, without asking for it", async () => {
  const loader = await importLoader(20);
  const first = fakeModel(undefined);
  const pushed = fakeModel(undefined);
  const el = fakeElement();
  const rendering = loader.render({ model: first, el });
  loader.initialize({ model: pushed });

  pushed.receive(...bundleMessage('export default { render: ({ el }) => el.replaceChildren("pushed") };'));
  await rendering;

  assert.deepEqual(el.children, ["pushed"]);
  assert.equal(first.sent + pushed.sent, 0);
});

test("the bundle gets the messages a widget received before it loaded", async () => {
  const loader = await importLoader(20);
  const model = fakeModel(undefined);
  globalThis.initialized = [];
  loader.initialize({ model });

  model.receive({ type: "row" });
  model.receive(...bundleMessage("export default { initialize: ({ messages }) => globalThis.initialized.push(...messages) };"));
  await loader.render({ model, el: fakeElement() }).catch(() => {});

  assert.deepEqual(globalThis.initialized[0], { type: "row" });
  assert.equal(model.handlers.size, 0);
});

test("a load after a failed one initializes, once, the widgets that the failure left", async () => {
  const outfile = `${randomUUID()}.bundle.js`;
  const loader = await importLoader(0, outfile);
  const other = await importLoader(0, outfile, 1);
  const waiting = fakeModel(undefined);
  globalThis.followed = [];
  loader.initialize({ model: waiting });
  const failed = fakeElement();
  await loader.render({ model: waiting, el: failed });
  assert.equal(failed.children[0].className, "anylumino-LoadError");
  waiting.receive({ type: "row" });

  const code = "export default { initialize: ({ model }) => globalThis.followed.push(model), render: () => {} };";
  await other.render({ model: fakeModel(code), el: fakeElement() });
  await loader.render({ model: waiting, el: fakeElement() });

  assert.deepEqual(globalThis.followed, [waiting]);
  assert.equal(waiting.handlers.size, 0);
});

test("a page without DecompressionStream shows why the widget cannot load", async (context) => {
  const native = globalThis.DecompressionStream;
  delete globalThis.DecompressionStream;
  context.after(() => {
    globalThis.DecompressionStream = native;
  });
  const loader = await importLoader();
  const el = fakeElement();

  await loader.render({ model: fakeModel("export default { render: () => {} };"), el });

  assert.equal(el.children[0].className, "anylumino-LoadError");
  assert.match(el.children[0].textContent, /has no DecompressionStream to unpack the widget code/);
});

for (const [name, buffers] of [
  ["no buffers", undefined],
  ["an empty buffer list", []],
  ["cut code", [gzipSync("export default {};").subarray(0, -4)]],
]) {
  test(`a bundle message with ${name} shows the failure without waiting for the timeout`, async () => {
      const loader = await importLoader(20);
    const model = fakeModel(undefined);
    const el = fakeElement();
    const rendering = loader.render({ model, el });

    model.receive({ type: "anylumino-bundle" }, buffers);
    await rendering;

    assert.equal(
      el.children[0].textContent,
      "[anylumino] The widget failed to load: the widget code arrived missing or incomplete. Rerun the cell to retry.",
    );
  });
}

test("a load that a 0.10.0 loader started for the same code is not shared", async () => {
  const outfile = `${randomUUID()}.bundle.js`;
  const hash = createHash("sha256").update("code").digest("hex").slice(0, 16);
  // The keys of 0.10.0, whose loader takes the code as text.
  const module = Promise.resolve({ render: ({ el }) => el.replaceChildren("0.10.0") });
  const waiting = new Set();
  globalThis[Symbol.for(`anylumino:${outfile}:${hash}`)] = { module };
  globalThis[Symbol.for(`anylumino:${outfile}:${hash}:waiting`)] = waiting;
  const loader = await importLoader(0, outfile);
  const model = fakeModel('export default { render: ({ el }) => el.replaceChildren("new") };');
  const el = fakeElement();

  loader.initialize({ model });
  assert.equal(waiting.size, 0);
  await loader.render({ model, el });

  assert.deepEqual(el.children, ["new"]);
});

// A bundle with a stylesheet, whose widgets note the CSS in force when they render.
const STYLED_BUNDLE = `export default {
  render: ({ el }) => {
    const root = el.getRootNode();
    const sheets = root.adoptedStyleSheets ?? root.head.styles;
    el.replaceChildren(sheets.map((sheet) => sheet.text ?? sheet.textContent).join(""));
  },
};
export const anyluminoStylesheet = ".base {}";`;

function bundleStyles(head) {
  return head.styles.map((style) => [style.id, style.textContent]);
}

test("the widgets of a bundle share one stylesheet, which is there when each renders", async () => {
  const head = fakeDocument();
  const outfile = `${randomUUID()}.bundle.js`;
  // Two loader modules of one bundle, as two classes or two kernels send it.
  const loaders = [await importLoader(0, outfile), await importLoader(0, outfile, 1)];
  const widgets = [...loaders, ...loaders].map((loader) => ({ loader, model: fakeModel(STYLED_BUNDLE), el: fakeElement() }));

  for (const { loader, model } of widgets) {
    loader.initialize({ model });
  }
  await Promise.all(widgets.map(({ loader, model, el }) => loader.render({ model, el })));
  const later = fakeElement();
  await loaders[0].render({ model: fakeModel(STYLED_BUNDLE), el: later });

  assert.deepEqual(bundleStyles(head), [[BUNDLE_STYLE, ".base {}"]]);
  // Told once, when the text arrives, so that widgets which measured themselves measure again.
  assert.deepEqual(events(), ["anylumino-stylesheet"]);
  assert.deepEqual([...widgets.map(({ el }) => el.children[0]), later.children[0]], Array(5).fill(".base {}"));
});

test("each shadow root adopts the one parsed sheet once, after the sheets of its host", async () => {
  const head = fakeDocument();
  const loader = await importLoader();
  const roots = [new FakeShadowRoot(), new FakeShadowRoot()];
  const host = { cssRules: [{ cssText: "host {}" }], text: "host" };
  roots[0].adoptedStyleSheets = [host];
  const elements = [fakeElement(roots[0]), fakeElement(roots[0]), fakeElement(roots[1])];

  for (const el of elements) {
    await loader.render({ model: fakeModel(STYLED_BUNDLE), el });
  }

  const sheet = roots[1].adoptedStyleSheets[0];
  assert.equal(sheet.text, ".base {}");
  assert.deepEqual(roots[0].adoptedStyleSheets, [host, sheet]);
  assert.equal(roots[0].adoptedStyleSheets[1], sheet);
  assert.deepEqual(roots[1].adoptedStyleSheets, [sheet]);
  assert.deepEqual(elements.map((el) => el.children[0]), ["host.base {}", "host.base {}", ".base {}"]);
  assert.deepEqual(bundleStyles(head), []);
});

for (const [name, renders] of [
  ["that renders first", [".own {}", ""]],
  ["that renders after a plain one", ["", ".own {}"]],
]) {
  test(`the host's sheet of a widget's own _css ${name} stays above the bundle stylesheet`, async () => {
    fakeDocument();
    const loader = await importLoader();
    const root = new FakeShadowRoot();
    // The host adopted the page's styles and the widget's `_css` before either widget renders.
    const page = new CSSStyleSheet();
    page.replaceSync("page {}");
    const own = new CSSStyleSheet();
    own.replaceSync(".own {}");
    root.adoptedStyleSheets = [page, own];

    for (const css of renders) {
      await loader.render({ model: fakeModel(STYLED_BUNDLE, { _css: css }), el: fakeElement(root) });
    }

    assert.deepEqual(
      root.adoptedStyleSheets.map((sheet) => sheet.text),
      ["page {}", ".base {}", ".own {}"],
    );
    assert.equal(root.adoptedStyleSheets[2], own);
  });
}

for (const [name, startsConnected] of [
  ["a view detached while its bundle loads gets the sheet in the root it left", true],
  ["a view attached while its bundle loads gets the sheet in the root it joined", false],
]) {
  test(name, async () => {
    const head = fakeDocument();
    const loader = await importLoader(20);
    const root = new FakeShadowRoot();
    const el = fakeElement();
    const move = (connected) => {
      el.isConnected = connected;
      el.getRootNode = () => (connected ? root : el);
    };
    const model = fakeModel(undefined);

    move(startsConnected);
    const rendering = loader.render({ model, el });
    move(!startsConnected);
    model.receive(...bundleMessage('export default { render: () => {} };\nexport const anyluminoStylesheet = ".base {}";'));
    await rendering;

    assert.deepEqual(
      root.adoptedStyleSheets.map((sheet) => sheet.text),
      [".base {}"],
    );
    assert.deepEqual(bundleStyles(head), []);
  });
}

test("a widget class with a stylesheet of its own gets no bundle stylesheet", async () => {
  const head = fakeDocument();
  const loader = await importLoader();
  const root = new FakeShadowRoot();
  const elements = [fakeElement(), fakeElement(root)];

  for (const el of elements) {
    const model = fakeModel(STYLED_BUNDLE, { _anywidget_id: "anylumino-css-own", _css: ".own {}" });
    loader.initialize({ model });
    await loader.render({ model, el });
  }

  assert.deepEqual(bundleStyles(head), []);
  assert.deepEqual(root.adoptedStyleSheets, []);
  assert.deepEqual(elements.map((el) => el.children), [[""], [""]]);
});

test("a widget that sets its own _css keeps the bundle stylesheet", async () => {
  // anywidget wrote the CSS of the widget under the name of its class.
  const head = fakeDocument(fakeStyle(CLASS_STYLE, ".own {}"));
  const loader = await importLoader();
  const root = new FakeShadowRoot();
  const elements = [fakeElement(), fakeElement(root)];

  for (const el of elements) {
    const model = fakeModel(STYLED_BUNDLE, { _css: ".own {}" });
    loader.initialize({ model });
    await loader.render({ model, el });
  }

  assert.deepEqual(bundleStyles(head), [
    [BUNDLE_STYLE, ".base {}"],
    [CLASS_STYLE, ".own {}"],
  ]);
  assert.deepEqual(
    root.adoptedStyleSheets.map((sheet) => sheet.text),
    [".base {}"],
  );
});

test("the stylesheet takes its place with the first model, ahead of styles added while the bundle loads", async () => {
  const head = fakeDocument(fakeStyle("host", "h"));
  const loader = await importLoader(20);
  const model = fakeModel(undefined);

  loader.initialize({ model });
  head.insertBefore(fakeStyle("later", "l"), null);
  const rendering = loader.render({ model, el: fakeElement() });
  model.receive(...bundleMessage(STYLED_BUNDLE));
  await rendering;

  assert.deepEqual(bundleStyles(head), [
    ["host", "h"],
    [BUNDLE_STYLE, ".base {}"],
    ["later", "l"],
  ]);
});

test("the stylesheet goes before the CSS that anywidget writes", async () => {
  const head = fakeDocument(fakeStyle("host", "h"), fakeStyle("anylumino-css-own", "o"));
  const loader = await importLoader();

  await loader.render({ model: fakeModel(STYLED_BUNDLE), el: fakeElement() });

  assert.deepEqual(bundleStyles(head), [
    ["host", "h"],
    [BUNDLE_STYLE, ".base {}"],
    ["anylumino-css-own", "o"],
  ]);
});

test("a copy that anywidget holds under the class name does not stand in for the stylesheet", async () => {
  // As a widget of anylumino 0.10.1 puts there; anywidget can write other CSS over it later.
  const head = fakeDocument(fakeStyle(CLASS_STYLE, ".base {}"));
  const loader = await importLoader();

  await loader.render({ model: fakeModel(STYLED_BUNDLE), el: fakeElement() });

  assert.deepEqual(bundleStyles(head), [
    [BUNDLE_STYLE, ".base {}"],
    [CLASS_STYLE, ".base {}"],
  ]);
});

test("CSS that a widget's _css gets after it renders moves above the bundle stylesheet", async () => {
  fakeDocument();
  const loader = await importLoader();
  const root = new FakeShadowRoot();
  // The host adopts an empty sheet for the widget's `_css` before it renders.
  const own = new CSSStyleSheet();
  own.replaceSync("");
  root.adoptedStyleSheets = [own];
  const model = fakeModel(STYLED_BUNDLE);
  const view = new AbortController();
  await loader.render({ model, el: fakeElement(root), signal: view.signal });
  const texts = () => root.adoptedStyleSheets.map((sheet) => sheet.text);
  const before = texts();

  // The host updates its sheet before the widget hears of the change.
  own.replaceSync(".own {}");
  model.set("_css", ".own {}");

  assert.deepEqual(before, ["", ".base {}"]);
  assert.deepEqual(texts(), [".base {}", ".own {}"]);
  assert.equal(root.adoptedStyleSheets[1], own);
  view.abort();
  assert.equal(model.changes.size, 0);
});
