// Remember navigation per browser tab; library membership is checked on return.
const storageKey = "typeandlearn:last-practice-text";
let lastTextId: string | null = null;

export function rememberPracticeText(id: number): void {
  lastTextId = String(id);
  try { sessionStorage.setItem(storageKey, lastTextId); } catch { /* Storage may be disabled. */ }
}

export function lastPracticeText(): string | null {
  try { return sessionStorage.getItem(storageKey) ?? lastTextId; }
  catch { return lastTextId; }
}
