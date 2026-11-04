import test from "node:test";
import assert from "node:assert/strict";
import { nativeInputEdit } from "../../../apps/frontend/src/features/typing/core/nativeInput.ts";
import { createInitialTypingState, typingReducer } from "../../../apps/frontend/src/features/typing/core/reducer.ts";
import { computeSessionMetrics } from "../../../apps/frontend/src/features/typing/core/statistics.ts";

test("native buffers retain prefix and replace one grapheme, including emoji and combining accents", () => {
  assert.deepEqual(nativeInputEdit("😀u", "😀ü"), { start: 1, deleteCount: 1, text: "ü" });
  assert.deepEqual(nativeInputEdit("cafe", "cafe\u0301"), { start: 3, deleteCount: 1, text: "é" });
  assert.deepEqual(nativeInputEdit("ü", "üa"), { start: 1, deleteCount: 0, text: "a" });
  assert.deepEqual(nativeInputEdit("é", "e\u0301"), { start: 1, deleteCount: 0, text: "" });
});

test("accent choice refines the base letter once without counting its number or provisional mistake", () => {
  const base = typingReducer(createInitialTypingState("üa"), { type: "KEY_DOWN", char: "u", timestampMs: 1 });
  const accented = typingReducer(base, { type: "NATIVE_REPLACE", start: 0, deleteCount: 1, text: "ü", timestampMs: 2 });
  assert.deepEqual(accented.typedGraphemes, ["ü"]);
  assert.equal(accented.cursorIndex, 1);
  assert.equal(accented.totalKeystrokes, 1);
  assert.equal(accented.correctKeystrokes, 1);
  assert.equal(accented.mistakeCount, 0);
  assert.equal(computeSessionMetrics(accented).accuracy, 100);
});

test("last-character accent keeps the drill open until native replacement finishes", () => {
  const base = typingReducer(createInitialTypingState("ü"), { type: "KEY_DOWN", char: "u", timestampMs: 1 });
  assert.equal(base.status, "active");
  assert.equal(base.completedTimeMs, null);
  const accented = typingReducer(base, { type: "NATIVE_REPLACE", start: 0, deleteCount: 1, text: "u\u0308", timestampMs: 2 });
  assert.equal(accented.status, "completed");
  assert.equal(accented.completedTimeMs, 2);
  assert.equal(computeSessionMetrics(accented).accuracy, 100);
});

test("an intentionally unaccented last letter can still finish with Enter", () => {
  const base = typingReducer(createInitialTypingState("ü"), { type: "KEY_DOWN", char: "u", timestampMs: 1 });
  const finished = typingReducer(base, { type: "FINISH", timestampMs: 2 });
  assert.equal(finished.status, "completed");
  assert.equal(finished.mistakeCount, 1);
  assert.equal(finished.totalKeystrokes, 1);
});

test("accent replacement does not erase a genuine earlier mistake", () => {
  let state = typingReducer(createInitialTypingState("üa"), { type: "KEY_DOWN", char: "x", timestampMs: 1 });
  state = typingReducer(state, { type: "BACKSPACE", timestampMs: 2 });
  state = typingReducer(state, { type: "KEY_DOWN", char: "u", timestampMs: 3 });
  state = typingReducer(state, { type: "NATIVE_REPLACE", start: 0, deleteCount: 1, text: "ü", timestampMs: 4 });
  assert.equal(state.totalKeystrokes, 2);
  assert.equal(state.mistakeCount, 1);
  assert.equal(computeSessionMetrics(state).accuracy, 50);
});
