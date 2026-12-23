const key = Symbol.for("anylumino:native_control_widget.bundle.js:d105bd061957284b");
// Initializers of the widgets whose bundle has not loaded yet.
const waiting = (globalThis[Symbol.for("anylumino:native_control_widget.bundle.js:d105bd061957284b:waiting")] ??= new Set());

function stopListening(model, callback) {
  try {
    model.off("msg:custom", callback);
  } catch {
    model.off("msg:custom", callback, null);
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
    shared.receive = (code) => {
      clearTimeout(request);
      clearTimeout(timer);
      shared.receive = null;
      const url = URL.createObjectURL(new Blob([code], { type: "text/javascript" }));
      import(url).then((module) => resolve(module.default), reject).finally(() => URL.revokeObjectURL(url));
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
  const onMessage = (content) => {
    if (content?.type === "anylumino-bundle") {
      shared.receive?.(content.code);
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
  message.textContent = `[anylumino] The widget failed to load: ${String(error?.message ?? error)}. Rerun the cell to retry.`;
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
