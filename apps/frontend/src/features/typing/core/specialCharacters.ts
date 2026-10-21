import { segmentGraphemes } from "./unicode.ts";

export interface CharacterShortcut {
  characters: string[];
  instruction: string;
}

const accentKeys = [
  { letters: "äëïöüÿÄËÏÖÜŸ", key: "U" },
  { letters: "áéíóúÁÉÍÓÚ", key: "E" },
  { letters: "àèìòùÀÈÌÒÙ", key: "` (grave accent)" },
  { letters: "âêîôûÂÊÎÔÛ", key: "I" },
  { letters: "ãñõÃÑÕ", key: "N" },
];

const directKeys: Record<string, string> = {
  "ß": "Option+S",
  "ç": "Option+C",
  "Ç": "Option+Shift+C",
  "œ": "Option+Q",
  "Œ": "Option+Shift+Q",
  "æ": "Option+' (apostrophe)",
  "Æ": "Option+Shift+' (apostrophe)",
};

/** Mac U.S./ABC shortcuts for letters actually present, independent of language labels. */
export function specialCharacterHelp(text: string): {
  shortcuts: CharacterShortcut[];
  otherLetters: string[];
} {
  const letters = [...new Set(segmentGraphemes(text))]
    .filter(char => /\p{L}/u.test(char) && !/^[A-Za-z]$/.test(char));
  const remaining = new Set(letters);
  const shortcuts: CharacterShortcut[] = [];

  for (const { letters: supported, key } of accentKeys) {
    const characters = letters.filter(char => supported.includes(char));
    if (!characters.length) continue;
    const bases = [...new Set(characters.map(char => char.normalize("NFD").replace(/\p{M}/gu, "")))];
    shortcuts.push({
      characters,
      instruction: `Option+${key}, release both, then ${bases.join(" / ")}`,
    });
    characters.forEach(char => remaining.delete(char));
  }
  for (const char of letters) {
    const instruction = directKeys[char];
    if (!instruction) continue;
    shortcuts.push({ characters: [char], instruction });
    remaining.delete(char);
  }
  return { shortcuts, otherLetters: [...remaining] };
}
