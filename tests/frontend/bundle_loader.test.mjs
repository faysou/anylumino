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

function fakeModel(answer) {
  const handlers = new Set();
  const model = {
    sent: 0,
    handlers,
    on: (_event, callback) => handlers.add(callback),
    off: (_event, callback) => handlers.delete(callback),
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

function fakeElement() {
  return {
    children: [],
    replaceChildren(...children) {
      this.children = children;
    },
  };
}

// anywidget imports the loader once for every widget model; `copy` gives another of one bundle.
async function importLoader(pushWaitMs = 0, outfile = `${randomUUID()}.bundle.js`, copy = 0) {
  // A fresh outfile name gives each test its own globalThis key.
  const source = `${loaderSource(outfile, "code", { timeoutMs: 50, pushWaitMs })}// ${copy}`;
  return (await import(`data:text/javascript,${encodeURIComponent(source)}`)).default;
}

test("a bundle request with no answer shows the failure and lets the next widget retry", async () => {
  globalThis.document = { createElement: () => ({ className: "", textContent: "" }) };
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
  globalThis.document = { createElement: () => ({ className: "", textContent: "" }) };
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
  globalThis.document = { createElement: () => ({ className: "", textContent: "" }) };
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
    globalThis.document = { createElement: () => ({ className: "", textContent: "" }) };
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
