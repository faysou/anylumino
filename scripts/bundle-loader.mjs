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
//
// The bundle also carries the stylesheet, so that the widget models do not: the loader puts one
// copy into the document or shadow root of a widget before the widget renders, and leaves it
// there. A widget takes it when its `_anywidget_id` names that stylesheet, as the classes that
// use it do, whatever its `_css` holds: CSS set on one widget applies on top. A widget class
// that sets its own `_css` has another name and gets only that, from anywidget.
//
// In a document, the <style> has a name anywidget never writes to, so that a widget's `_css`
// cannot replace it. It is created with the first model, ahead of every `_css` that anywidget
// writes. A copy that anywidget holds, such as one for anylumino 0.10.1, does not stand in for
// it, as anywidget can write other CSS there. Rules such as the Astryx reset apply to the whole
// page, so an event tells widgets that measured themselves to measure again.
//
// A shadow root adopts the sheet, as hosts such as marimo adopt their own and an adopted sheet
// wins over every <style>. It goes after the page styles that such a host copies into the root.
// The host adopts a widget's `_css` before the widget renders, so a sheet that holds it moves
// behind the bundle's sheet, to apply on top of it, again whenever `_css` changes and the host
// has updated its sheet. Every root shares the parsed sheet. The
// root is read before the bundle loads as well as after, as a container can detach the view
// meanwhile, and a detached element has no root of the page.
export function loaderSource(outfile, code, { stylesheet, timeoutMs = BUNDLE_TIMEOUT_MS, pushWaitMs = BUNDLE_PUSH_WAIT_MS }) {
  const hash = createHash("sha256").update(code).digest("hex").slice(0, 16);
  // As `css_id` names the stylesheet in Python.
  const styleHash = createHash("sha256").update(stylesheet).digest("hex").slice(0, 16);
  // The keys name the wire format, as a page can also hold loaders that expect the code as text.
  const key = JSON.stringify(`anylumino:${basename(outfile)}.gz:${hash}`);
  const waitingKey = JSON.stringify(`anylumino:${basename(outfile)}.gz:${hash}:waiting`);
  const sheetKey = JSON.stringify(`anylumino:${basename(outfile)}.gz:${hash}:sheet`);
  return `const key = Symbol.for(${key});
const sheetKey = Symbol.for(${sheetKey});
const classStyle = "anylumino-css-${styleHash}";
const bundleStyle = "anylumino-bundle-css-${styleHash}";
// Initializers of the widgets whose bundle has not loaded yet.
const waiting = (globalThis[Symbol.for(${waitingKey})] ??= new Set());

function stopListening(model, event, callback) {
  try {
    model.off(event, callback);
  } catch {
    model.off(event, callback, null);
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
    return await import(url);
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
  const stop = () => stopListening(model, "msg:custom", onMessage);
  shared.module.then(stop, stop);
  return shared.module;
}

function documentStyle() {
  let style = document.querySelector(\`style[id="\${bundleStyle}"]\`);
  if (!style) {
    style = document.createElement("style");
    style.id = bundleStyle;
    document.head.insertBefore(style, document.head.querySelector('style[id^="anylumino-css-"]'));
  }
  return style;
}

function ruleText(sheet) {
  return Array.from(sheet.cssRules, (rule) => rule.cssText).join("");
}

function adoptedWith(sheets, sheet, own) {
  const adopted = sheets.includes(sheet) ? [...sheets] : [...sheets, sheet];
  if (!own) {
    return adopted;
  }
  const parsed = new CSSStyleSheet();
  parsed.replaceSync(own);
  const rules = ruleText(parsed);
  const below = adopted.slice(0, adopted.indexOf(sheet)).filter((other) => ruleText(other) === rules);
  return [...adopted.filter((other) => !below.includes(other)), ...below];
}

function addStylesheet(root, css, own) {
  if (typeof ShadowRoot !== "undefined" && root instanceof ShadowRoot) {
    let sheet = globalThis[sheetKey];
    if (!sheet) {
      sheet = globalThis[sheetKey] = new CSSStyleSheet();
      sheet.replaceSync(css);
    }
    root.adoptedStyleSheets = adoptedWith(root.adoptedStyleSheets, sheet, own);
    return;
  }
  const style = documentStyle();
  if (!style.textContent) {
    style.textContent = css;
    document.dispatchEvent(new Event("anylumino-stylesheet"));
  }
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
    if (model.get("_anywidget_id") === classStyle) {
      documentStyle();
    }
    const messages = [];
    const keep = (content) => messages.push(content);
    model.on("msg:custom", keep);
    const initialize = (bundle) => {
      if (waiting.delete(initialize)) {
        stopListening(model, "msg:custom", keep);
        bundle.default.initialize?.({ model, messages });
      }
    };
    waiting.add(initialize);
    // The state the kernel sends holds what the kept messages changed, so a failed
    // load drops them instead of letting them pile up.
    load(model).then(initialize, () => {
      stopListening(model, "msg:custom", keep);
      messages.length = 0;
    });
  },
  async render(context) {
    const rootBefore = context.el.getRootNode();
    let bundle;
    try {
      bundle = await load(context.model);
    } catch (error) {
      showLoadError(context.el, error);
      return;
    }
    if (context.model.get("_anywidget_id") === classStyle) {
      const root = context.el.isConnected ? context.el.getRootNode() : rootBefore;
      const add = () => addStylesheet(root, bundle.anyluminoStylesheet, context.model.get("_css"));
      add();
      context.model.on("change:_css", add);
      context.signal?.addEventListener("abort", () => stopListening(context.model, "change:_css", add));
    }
    return bundle.default.render(context);
  },
};
`;
}
