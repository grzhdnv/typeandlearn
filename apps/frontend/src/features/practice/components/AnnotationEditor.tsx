import { type Component, For, Show, createEffect, createMemo, createSignal } from "solid-js";
import { updateAnnotations } from "../../texts/api/textsApi";
import type { HintGroup } from "../../../shared/types/contracts";

type Props = {
  textId: string;
  targetType: "original" | "generated";
  sentenceIndex: number;
  source: string;
  translation: string;
  hints: HintGroup[];
  onSaved: () => void;
};

export const AnnotationEditor: Component<Props> = (props) => {
  const [editing, setEditing] = createSignal(false);
  const [translation, setTranslation] = createSignal("");
  const [hints, setHints] = createSignal<string[]>([]);
  const [saving, setSaving] = createSignal(false);
  const [error, setError] = createSignal("");
  const [saved, setSaved] = createSignal(false);
  let expected = { translation: "", hints: [] as string[], source: "" };
  let revision = 0;

  const identity = createMemo(() => `${props.textId}:${props.targetType}:${props.sentenceIndex}:${props.source}`);
  createEffect(() => {
    // Navigation closes the editor; background data refreshes do not erase a draft.
    identity();
    revision += 1;
    setEditing(false);
    setError("");
    setSaved(false);
  });

  const begin = () => {
    expected = { source: props.source, translation: props.translation, hints: props.hints.map(h => h.hint) };
    setTranslation(expected.translation);
    setHints([...expected.hints]);
    setError("");
    setSaved(false);
    setEditing(true);
    queueMicrotask(() => document.getElementById("edit-sentence-translation")?.focus());
  };

  const save = async (event: SubmitEvent) => {
    event.preventDefault();
    const startedRevision = revision;
    setSaving(true);
    setError("");
    try {
      await updateAnnotations(props.textId, {
        target_type: props.targetType, sentence_index: props.sentenceIndex,
        source: expected.source, expected_translation: expected.translation, expected_hints: expected.hints,
        translation: translation(), hints: hints().map((text, i) => !text.trim() && props.hints[i].available === false ? null : text),
      });
      props.onSaved();
      if (revision === startedRevision) {
        setEditing(false);
        setSaved(true);
      }
    } catch (error) {
      if (revision === startedRevision) setError(error instanceof Error ? error.message : "Could not save corrections");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div class="mt-6 text-mono-sm font-mono-sm">
      <Show when={editing()} fallback={
        <div class="flex gap-4 items-center">
          <button type="button" onClick={begin} class="text-primary underline">Edit translation &amp; hints</button>
          <Show when={saved()}><span role="status">Corrections saved</span></Show>
        </div>
      }>
        <form onSubmit={save} aria-label="Edit translation and hints" class="space-y-4 p-4 border border-outline-variant bg-surface-container">
          <label class="block" for="edit-sentence-translation">Sentence translation</label>
          <textarea id="edit-sentence-translation" required maxLength={10000} value={translation()}
            onInput={event => setTranslation(event.currentTarget.value)} disabled={saving()}
            class="block w-full p-2 border border-outline-variant bg-surface text-on-surface" />
          <p class="text-on-surface-variant">For contextual hints, use “source phrase = translation”. To match words, mark translation spans with their source-word numbers: Sie ist es = [1:She] [2:is] [3:the one]. Use [1,2:meaning] for words that translate together.</p>
          <For each={props.hints}>{(hint, index) => (
            <div>
              <label for={`edit-hint-${index()}`}>{hint.words.join(" … ")}</label>
              <input id={`edit-hint-${index()}`} aria-label={`Hint ${index() + 1}: ${hint.words.join(" ")}`}
                required={hint.available !== false} placeholder={hint.available === false ? "No automatic hint; add a meaning if you know it" : undefined} maxLength={2000} value={hints()[index()] ?? ""} disabled={saving()}
                onInput={event => { const value = event.currentTarget.value; setHints(values => values.map((v, i) => i === index() ? value : v)); }}
                class="block w-full p-2 border border-outline-variant bg-surface text-on-surface" />
            </div>
          )}</For>
          <Show when={error()}><p role="alert" class="text-error">{error()}</p></Show>
          <div class="flex gap-4">
            <button type="submit" disabled={saving() || !translation().trim() || hints().some((h, i) => !h.trim() && props.hints[i].available !== false)}
              class="px-4 py-2 bg-primary text-on-primary disabled:opacity-50">{saving() ? "Saving…" : "Save corrections"}</button>
            <button type="button" disabled={saving()} onClick={() => setEditing(false)}>Cancel</button>
          </div>
        </form>
      </Show>
    </div>
  );
};
