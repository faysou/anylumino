import assert from "node:assert/strict";
import test from "node:test";
import { setTimeout as sleep } from "node:timers/promises";

import { TABLE_DELTA, TABLE_SNAPSHOT, followTableRows } from "../../src/anylumino/static/astryx/table_rows.mjs";

function fakeModel(rows, revision) {
  const handlers = { "msg:custom": [], "change:props": [] };
  const state = { props: { idKey: "id", rows, revision } };
  return {
    sent: [],
    get: (name) => state[name],
    on: (event, callback) => handlers[event].push(callback),
    send(content) {
      this.sent.push(content);
    },
    message: (content) => handlers["msg:custom"].forEach((callback) => callback(content)),
    // The kernel's whole state replaces the model's `props`
    state(nextRows, nextRevision) {
      state.props = { idKey: "id", rows: nextRows, revision: nextRevision };
      handlers["change:props"].forEach((callback) => callback());
    },
    rows: () => state.props.rows.map((row) => [row.id, row.v]),
  };
}

const update = (revision, v) => ({ type: TABLE_DELTA, revision, op: "update", rows: [{ id: "a", v }] });

test("row changes reach the model's rows without a message to the kernel", () => {
  const model = fakeModel([{ id: "a", v: 0 }], 0);
  followTableRows(model, [update(1, 1)]);

  model.message({ type: TABLE_DELTA, revision: 2, op: "add", top: true, rows: [{ id: "b", v: 2 }] });
  model.message({ type: TABLE_DELTA, revision: 3, op: "delete", ids: ["a"] });

  assert.deepEqual(model.rows(), [["b", 2]]);
  assert.deepEqual(model.sent, []);
});

for (const [name, events] of [
  ["a change that overtakes the state before it", [["message", update(3, 3)], ["state", [{ id: "a", v: 2 }], 2]]],
  ["a state that arrives after the changes it lacks", [["message", update(1, 1)], ["message", update(2, 3)], ["state", [{ id: "a", v: 1 }], 1]]],
]) {
  test(`${name} keeps the newest rows`, async () => {
    const model = fakeModel([{ id: "a", v: 0 }], 0);
    followTableRows(model, [], { gapDelayMs: 0 });

    for (const [kind, ...args] of events) {
      model[kind](...args);
    }
    await sleep(5);

    assert.deepEqual(model.rows(), [["a", 3]]);
    assert.deepEqual(model.sent, []);
  });
}

test("a lost change asks for the state once, and again after a state that did not answer it", async () => {
  const model = fakeModel([{ id: "a", v: 0 }], 0);
  followTableRows(model, [], { gapDelayMs: 0 });

  model.message(update(2, 2));
  model.message(update(3, 3));
  await sleep(5);

  assert.deepEqual(model.sent, [{ type: TABLE_SNAPSHOT }]);
  assert.deepEqual(model.rows(), [["a", 0]]);

  model.state([{ id: "a", v: 4 }], 4);
  model.message(update(6, 6));
  await sleep(5);

  assert.deepEqual(model.sent, [{ type: TABLE_SNAPSHOT }, { type: TABLE_SNAPSHOT }]);
  assert.deepEqual(model.rows(), [["a", 4]]);
});
