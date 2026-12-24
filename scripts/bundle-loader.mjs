import { createHash } from "node:crypto";
import { basename } from "node:path";

// How long a widget waits for Python to answer its bundle request.
export const BUNDLE_TIMEOUT_MS = 10_000;
// How long a widget waits for the bundle Python sends unasked before it asks.
export const BUNDLE_PUSH_WAIT_MS = 500;

// anywidget imports a widget's `_esm` as its own module for every widget model,
// so each widget would hold its own copy of the bundle and its libraries. The
// widgets load a small loader instead: a page imports the bundle once, from the
// `anylumino-bundle` message that the first widget of a kernel sends unasked
// (`SharedBundleWidget`), so it arrives while cells still run, or else from the
// answer to the first widget's request. The message carries the code as one
// gzip buffer. The module is kept on `globalThis` under a key that changes with
// the bundle content, so every later widget reuses it. A load that fails or gets
// no code in time clears the key, so the next widget asks again, and every widget
// waiting on it shows the failure. A bundle that exports `initialize` runs it
// once for every widget, after whichever load succeeds, with the messages the
// widget received before it, or before the load it started failed.
export function loaderSource(outfile, code, { timeoutMs = BUNDLE_TIMEOUT_MS, pushWaitMs = BUNDLE_PUSH_WAIT_MS } = {}) {
  const hash = createHash("sha256").update(code).digest("hex").slice(0, 16);
  // The keys name the wire format, as a page can also hold loaders that expect the code as text.
  const key = JSON.stringify(`anylumino:${basename(outfile)}.gz:${hash}`);
  const waitingKey = JSON.stringify(`anylumino:${basename(outfile)}.gz:${hash}:waiting`);
  return `const key = Symbol.for(${key});
// Initializers of the widgets whose bundle has not loaded yet.
const waiting = (globalThis[Symbol.for(${waitingKey})] ??= new Set());

function stopListening(model, callback) {
  try {
    model.off("msg:custom", callback);
  } catch {
    model.off("msg:custom", callback, null);
  }
}

async function importBundle(compressed) {
  if (typeof DecompressionStream === "undefined") {
    throw new Error("this browser has no DecompressionStream to unpack the widget code; use a current browser");
  }
  let code;
  try {
    const stream = new Response(compressed).body.pipeThrough(new DecompressionStream("gzip"));
    code = await new Response(stream).text();
  } catch {
    throw new Error("the widget code arrived missing or incomplete");
  }
  const url = URL.createObjectURL(new Blob([code], { type: "text/javascript" }));
  try {
    return (await import(url)).default;
  } finally {
    URL.revokeObjectURL(url);
  }
}

function sharedLoad(model) {
  const shared = {};
  shared.module = new Promise((resolve, reject) => {
    const request = setTimeout(() => model.send({ type: "anylumino-bundle" }), ${pushWaitMs});
    const timer = setTimeout(() => {
      clearTimeout(request);
      shared.receive = null;
      reject(new Error("the kernel did not send the widget code within ${timeoutMs / 1000} s"));
    }, ${timeoutMs});
    shared.receive = (compressed) => {
      clearTimeout(request);
      clearTimeout(timer);
      shared.receive = null;
      importBundle(compressed).then(resolve, reject);
    };
  }).catch((error) => {
    delete globalThis[key];
    throw error;
  });
  // Registered first, so a model is initialized before any of its views renders.
  shared.module.then(
    (module) => waiting.forEach((initialize) => initialize(module)),
    () => {},
  );
  return shared;
}

// Every widget listens until the module is there, as only one of them gets the
// message that Python sends unasked.
function load(model) {
  const shared = (globalThis[key] ??= sharedLoad(model));
  const onMessage = (content, buffers) => {
    if (content?.type === "anylumino-bundle") {
      shared.receive?.(buffers?.[0]);
    }
  };
  model.on("msg:custom", onMessage);
  const stop = () => stopListening(model, onMessage);
  shared.module.then(stop, stop);
  return shared.module;
}

function showLoadError(el, error) {
  const message = document.createElement("div");
  message.className = "anylumino-LoadError";
  message.textContent = \`[anylumino] The widget failed to load: \${String(error?.message ?? error)}. Rerun the cell to retry.\`;
  el.replaceChildren(message);
}

// anywidget fails a model whose initialize takes over two seconds, so initialize
// only starts the load and render waits for the bundle.
export default {
  initialize({ model }) {
    const messages = [];
    const keep = (content) => messages.push(content);
    model.on("msg:custom", keep);
    const initialize = (module) => {
      if (waiting.delete(initialize)) {
        stopListening(model, keep);
        module.initialize?.({ model, messages });
      }
    };
    waiting.add(initialize);
    // The state the kernel sends holds what the kept messages changed, so a failed
    // load drops them instead of letting them pile up.
    load(model).then(initialize, () => {
      stopListening(model, keep);
      messages.length = 0;
    });
  },
  async render(context) {
    let module;
    try {
      module = await load(context.model);
    } catch (error) {
      showLoadError(context.el, error);
      return;
    }
    return module.render(context);
  },
};
`;
}
