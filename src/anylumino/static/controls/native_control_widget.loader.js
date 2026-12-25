const key = Symbol.for("anylumino:native_control_widget.bundle.js.gz:1dfa17b8a72b9063");
const sheetKey = Symbol.for("anylumino:native_control_widget.bundle.js.gz:1dfa17b8a72b9063:sheet");
const classStyle = "anylumino-css-200e6ceeb6583b69";
const bundleStyle = "anylumino-bundle-css-200e6ceeb6583b69";
// Initializers of the widgets whose bundle has not loaded yet.
const waiting = (globalThis[Symbol.for("anylumino:native_control_widget.bundle.js.gz:1dfa17b8a72b9063:waiting")] ??= new Set());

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
    const request = setTimeout(() => model.send({ type: "anylumino-bundle" }), 500);
    const timer = setTimeout(() => {
      clearTimeout(request);
      shared.receive = null;
      reject(new Error("the kernel did not send the widget code within 10 s"));
    }, 10000);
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
  let style = document.querySelector(`style[id="${bundleStyle}"]`);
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
  message.textContent = `[anylumino] The widget failed to load: ${String(error?.message ?? error)}. Rerun the cell to retry.`;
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
