import { Component, For, Show, createSignal } from "solid-js";
import type { WorkItem } from "../../../shared/types/contracts";
import { controlWorkflow } from "../api/textsApi";

const operations: Record<string, string> = {
  practice_translation: "Current sentence translation", metadata_lookup: "Text details",
  prepare_text: "Prepare text", translate_original: "Original translation",
  draft_exercises: "Draft exercises", translate_exercise: "Exercise translation",
  publish_exercises: "Save exercises", dictionary_lookup: "Dictionary",
  practice_hints: "Phrase hints", background_hints: "Phrase hints",
};
const states: Record<string, string> = {
  retry_at: "Waiting to retry", waiting_for_budget: "Waiting for allowance",
  blocked_configuration: "Configuration needed", needs_review: "Review needed",
  unknown_outcome: "Provider outcome uncertain", dead_letter: "Retries exhausted", paused: "Paused",
};
const WorkPanel: Component<{ textId: string; work: WorkItem[]; paused: boolean; onChange: () => void }> = props => {
  const [busy, setBusy] = createSignal(false);
  const [error, setError] = createSignal("");
  const problems = () => props.work.filter(w => states[w.state] && w.state !== "paused");
  const unfinished = () => props.work.some(w => w.state !== "completed");
  const act = async (action: "pause" | "resume" | "retry", work?: WorkItem) => {
    const uncertain = work?.state === "unknown_outcome";
    if (uncertain && !confirm("The earlier request may already have been billed. Authorize another provider request, accepting possible duplicate billing?")) return;
    setBusy(true); setError("");
    try { await controlWorkflow(props.textId, action, work?.id, uncertain); props.onChange(); }
    catch (e) { setError(e instanceof Error ? e.message : "Could not update processing."); }
    finally { setBusy(false); }
  };
  return <Show when={props.work.length > 0 && unfinished()}>
    <section aria-label="Processing work" class="border border-outline-variant p-4 mb-6 text-sm break-words">
      <p>{props.paused ? "Processing paused. Saved practice remains available." : "Progress is saved after each completed step."}</p>
      <button type="button" class="underline mt-2" disabled={busy()} onClick={() => void act(props.paused ? "resume" : "pause")}>
        {props.paused ? "Resume processing" : "Pause processing"}
      </button>
      <Show when={props.paused}><p>Any request already in progress can finish; further work stays paused.</p></Show>
      <For each={problems()}>{work => <div class="mt-3" role="status">
        <p>{operations[work.operation] ?? "Processing"}: {states[work.state]}</p>
        <Show when={work.message}><p>{work.message}</p></Show>
        <Show when={work.state === "unknown_outcome"}><a class="underline" href="/logs">Open request history</a></Show>
        <Show when={work.retry_at}><p>Next attempt: {new Date(work.retry_at!).toLocaleString()}</p></Show>
        <Show when={!work.retry_at && work.state !== "retry_at"}>
          <button type="button" class="underline" disabled={busy() || props.paused} onClick={() => void act("retry", work)}>
            {work.state === "unknown_outcome" ? "Review and authorize replay" : "Resume this step"}
          </button>
        </Show>
      </div>}</For>
      <Show when={error()}><p role="alert">{error()}</p></Show>
    </section>
  </Show>;
};
export default WorkPanel;
