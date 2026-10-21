import test from "node:test";
import assert from "node:assert/strict";
import { specialCharacterHelp } from "../../../apps/frontend/src/features/typing/core/specialCharacters.ts";

test("character help groups real mixed-language letters without assuming a language", () => {
  const { shortcuts, otherLetters } = specialCharacterHelp("Äpfel, süß; perché, città, niño, cœur.");
  assert.deepEqual(shortcuts.find(row => row.instruction.startsWith("Option+U"))?.characters, ["Ä", "ü"]);
  assert.match(shortcuts.find(row => row.characters.includes("Ä"))!.instruction, /then A \/ u$/);
  assert.deepEqual(shortcuts.find(row => row.instruction === "Option+S")?.characters, ["ß"]);
  assert.ok(shortcuts.some(row => row.characters.includes("é")));
  assert.ok(shortcuts.some(row => row.characters.includes("à")));
  assert.ok(shortcuts.some(row => row.characters.includes("ñ")));
  assert.ok(shortcuts.some(row => row.characters.includes("œ")));
  assert.deepEqual(otherLetters, []);
  assert.ok(!shortcuts.some(row => row.characters.includes("ö")));
});

test("character help normalizes decomposed accents and preserves uppercase direct shortcuts", () => {
  const { shortcuts } = specialCharacterHelp("e\u0301 é Çç Œœ Ææ");
  assert.deepEqual(shortcuts.find(row => row.instruction.startsWith("Option+E"))?.characters, ["é"]);
  assert.equal(shortcuts.find(row => row.characters.includes("Ç"))?.instruction, "Option+Shift+C");
  assert.equal(shortcuts.find(row => row.characters.includes("Œ"))?.instruction, "Option+Shift+Q");
});

test("unsupported letters get layout guidance while ordinary text needs no guide", () => {
  assert.deepEqual(specialCharacterHelp("Hello, world! 123 😊"), { shortcuts: [], otherLetters: [] });
  const help = specialCharacterHelp("Łódź Ł ẞ");
  assert.deepEqual(help.otherLetters, ["Ł", "ź", "ẞ"]);
  assert.deepEqual(help.shortcuts.flatMap(row => row.characters), ["ó"]);
});
