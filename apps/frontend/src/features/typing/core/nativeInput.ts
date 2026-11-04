import { segmentGraphemes } from "./unicode.ts";

/** Diff the browser's native buffer in graphemes, not UTF-16 code units. */
export function nativeInputEdit(previous: string, next: string) {
  const before = segmentGraphemes(previous);
  const after = segmentGraphemes(next);
  let start = 0;
  while (start < before.length && start < after.length && before[start] === after[start]) start++;
  let suffix = 0;
  while (suffix < before.length - start && suffix < after.length - start &&
    before[before.length - 1 - suffix] === after[after.length - 1 - suffix]) suffix++;
  return { start, deleteCount: before.length - start - suffix,
    text: after.slice(start, after.length - suffix).join("") };
}

/** A final base letter must remain replaceable while the native accent menu is open. */
export function isAccentBaseOf(base: string | undefined, target: string | undefined) {
  return Boolean(base && target && base !== target && /^\p{L}$/u.test(base) &&
    target.normalize("NFD").replace(/\p{M}/gu, "") === base);
}
