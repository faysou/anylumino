// The rows of an `ax.Table` on the page. The kernel sends each row change as a
// message and the whole state, rows included, from time to time. The page's
// model applies both, so every view and the saved widget state hold the same
// rows and no view waits for the kernel.

export const TABLE_SNAPSHOT = "table-snapshot";
export const TABLE_DELTA = "table-delta";

// A state the kernel sent before a change can still be on its way into the
// model when the change arrives, so a gap this short is not a lost change.
const GAP_DELAY_MS = 250;

export function changedTableRows(rows, content, idKey) {
  if (content.op === "delete") {
    const ids = new Set(content.ids.map(String));
    return rows.filter((row) => !ids.has(String(row[idKey])));
  }
  if (content.op === "add") {
    return content.top ? [...content.rows, ...rows] : [...rows, ...content.rows];
  }
  const changes = new Map();
  for (const row of content.rows) {
    const id = String(row[idKey]);
    changes.set(id, { ...changes.get(id), ...row });
  }
  return rows.map((row) => (changes.has(String(row[idKey])) ? { ...row, ...changes.get(String(row[idKey])) } : row));
}

export function followTableRows(model, messages = [], { gapDelayMs = GAP_DELAY_MS } = {}) {
  let current = null;
  let pending = [];
  let asked = false;
  let timer = null;

  const apply = () => {
    const props = model.get("props");
    if (props?.revision === undefined) {
      return;
    }
    if (current === null || props.revision >= current.revision) {
      current = { rows: props.rows, revision: props.revision };
    }
    pending = pending.filter((change) => change.revision > current.revision).sort((a, b) => a.revision - b.revision);
    while (pending[0]?.revision === current.revision + 1) {
      const change = pending.shift();
      current = { rows: changedTableRows(current.rows, change, String(props.idKey ?? "id")), revision: change.revision };
    }
    // Written in place: `model.set` would send the rows back to the kernel with the next `save_changes`.
    props.rows = current.rows;
    props.revision = current.revision;
  };

  const askWhenBehind = () => {
    if (pending.length === 0 || asked || timer !== null) {
      return;
    }
    timer = setTimeout(() => {
      timer = null;
      if (pending.length > 0) {
        asked = true;
        model.send({ type: TABLE_SNAPSHOT });
      }
    }, gapDelayMs);
  };

  const onMessage = (content) => {
    if (content?.type === TABLE_DELTA) {
      pending.push(content);
      apply();
      askWhenBehind();
    }
  };

  model.on("msg:custom", onMessage);
  model.on("change:props", () => {
    // A state answered the request, or replaces it
    asked = false;
    apply();
    askWhenBehind();
  });
  messages.forEach(onMessage);
  apply();
}
