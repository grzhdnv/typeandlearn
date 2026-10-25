import { Component, For, Show, createEffect, createResource, createSignal, onCleanup } from "solid-js";
import { A } from "@solidjs/router";
import { createStore, reconcile } from "solid-js/store";
import { requestMessages, responseText } from "../utils/messageFormatting";
import { fetchLogs, fetchLogDetail, fetchUsage, type RequestLog } from "../api/logsApi";

const number = (value: number | null | undefined) => value == null ? "Unknown" : value.toLocaleString();
const pretty = (body: string | null | undefined) => {
  if (body == null) return "No response received.";
  try { return JSON.stringify(JSON.parse(body), null, 2); } catch { return body; }
};

const LogEntry: Component<{ log: RequestLog }> = (props) => {
  const [open, setOpen] = createSignal(false);
  const [detail, { refetch }] = createResource(() => open() ? { id: props.log.id, status: props.log.status, duration: props.log.duration_ms } : undefined, query => fetchLogDetail(query.id));
  return <article class="border border-outline-variant bg-surface-container min-w-0">
    <button class="w-full text-left p-4 sm:p-5 focus-visible:outline-2 focus-visible:outline-primary" aria-expanded={open()}
      aria-controls={`log-${props.log.id}`} onClick={() => setOpen(!open())}>
      <div class="flex flex-wrap items-center justify-between gap-2 mb-2">
        <span class="font-bold break-words min-w-0">{props.log.text_title || "Unassociated request"}</span>
        <span class={`text-xs uppercase font-mono-label ${["failed", "blocked", "unknown"].includes(props.log.status) ? "text-red-700" : "text-on-surface-variant"}`}>{props.log.status.replaceAll("_", " ")}{props.log.status_code ? ` · HTTP ${props.log.status_code}` : ""}</span>
      </div>
      <p class="text-sm break-words">{props.log.task} · {props.log.provider} / {props.log.response_model || props.log.model}</p>
      <p class="text-xs text-on-surface-variant mt-2 flex flex-wrap gap-x-4 gap-y-1">
        <span>{new Date(props.log.created_at * 1000).toLocaleString()}</span>
        <span>{props.log.duration_ms == null ? "Duration pending" : `${(props.log.duration_ms / 1000).toFixed(2)}s`}</span>
        <span>Tokens: {number(props.log.total_tokens)} · in {number(props.log.prompt_tokens)} / out {number(props.log.completion_tokens)}</span>
        <span>{open() ? "Hide details −" : "View prompt & response +"}</span>
      </p>
    </button>
    <Show when={open()}>
      <div id={`log-${props.log.id}`} class="border-t border-outline-variant p-4 sm:p-5 space-y-4 min-w-0">
        <Show when={props.log.text_id}><A href={`/practice/${props.log.text_id}`} class="underline text-sm">Open text #{props.log.text_id}</A></Show>
        <p class="text-xs text-on-surface-variant break-all">Request {props.log.id}<br/>Run {props.log.run_id || "Unavailable"}</p>
        <p class="text-sm break-words">Requested model: {props.log.model} · Returned model: {props.log.response_model || "Unknown"}</p>
        <p class="text-sm">Cached input tokens: {number(props.log.cached_tokens)} · Estimated cost: {props.log.estimated_cost_usd == null ? "Unknown" : `$${props.log.estimated_cost_usd.toFixed(6)}`}</p>
        <Show when={props.log.error_type}><p class="text-sm">Connection error: {props.log.error_type}</p></Show>
        <Show when={detail.loading}><p role="status">Loading request details…</p></Show>
        <Show when={detail.error}><p role="alert">Could not load this request. <button class="underline" onClick={() => refetch()}>Try again</button></p></Show>
        <Show when={!detail.error && detail()}>
          <h2 class="font-bold">Messages</h2>
          <div class="space-y-3" data-log-prompt>
            <For each={requestMessages(detail()?.request_body)}>{message => <div>
              <h3 class="text-xs uppercase font-bold mb-1">{message.role}</h3>
              <pre class="text-xs whitespace-pre-wrap break-words [overflow-wrap:anywhere] max-h-96 overflow-auto p-3 bg-surface border border-outline-variant">{message.text}</pre>
            </div>}</For>
          </div>
          <details><summary class="text-sm cursor-pointer">Raw request JSON (including output schema)</summary>
            <pre class="text-xs whitespace-pre-wrap break-words [overflow-wrap:anywhere] max-h-96 overflow-auto p-3 bg-surface border border-outline-variant" data-log-raw-request>{pretty(detail()?.request_body)}</pre>
          </details>
          <h2 class="font-bold">Response</h2>
          <pre class="text-xs whitespace-pre-wrap break-words [overflow-wrap:anywhere] max-h-96 overflow-auto p-3 bg-surface border border-outline-variant" data-log-response>{responseText(detail()?.response_body)}</pre>
          <details><summary class="text-sm cursor-pointer">Raw response JSON</summary>
            <pre class="text-xs whitespace-pre-wrap break-words [overflow-wrap:anywhere] max-h-96 overflow-auto p-3 bg-surface border border-outline-variant" data-log-raw-response>{pretty(detail()?.response_body)}</pre>
          </details>
        </Show>
      </div>
    </Show>
  </article>;
};

const LogsPage: Component = () => {
  const [offset, setOffset] = createSignal(0);
  const [text, setText] = createSignal("");
  const [status, setStatus] = createSignal("");
  const [usage, { refetch: refreshUsage }] = createResource(fetchUsage);
  const [logs, { refetch: refreshLogs }] = createResource(() => ({ offset: offset(), text: text(), status: status() }), fetchLogs);
  // Reconcile by request ID so polling updates rows without closing their details.
  const [rows, setRows] = createStore<{ items: RequestLog[] }>({ items: [] });
  createEffect(() => {
    if (logs.error) return;
    const result = logs();
    if (result) setRows("items", reconcile(result.items, { key: "id" }));
  });
  const refresh = () => {
    if (!usage.loading) void refreshUsage();
    if (!logs.loading) void refreshLogs();
  };
  const logsTimer = setInterval(() => { if (!document.hidden && !logs.loading) void refreshLogs(); }, 2000);
  const usageTimer = setInterval(() => { if (!document.hidden && !usage.loading) void refreshUsage(); }, 15000);
  const resume = () => { if (!document.hidden) refresh(); };
  document.addEventListener("visibilitychange", resume);
  window.addEventListener("focus", resume);
  onCleanup(() => {
    clearInterval(logsTimer);
    clearInterval(usageTimer);
    document.removeEventListener("visibilitychange", resume);
    window.removeEventListener("focus", resume);
  });
  const percent = (value: number) => Math.max(0, Math.min(100, value / Math.max(1, usage()?.limit || 1) * 100));

  return <section class="pt-12 pb-16 px-margin-mobile md:px-margin-desktop max-w-max-width-content mx-auto w-full min-w-0 space-y-6">
    <div class="flex justify-between items-start gap-4">
      <div><h1 class="font-headline-md text-headline-md font-bold">LLM request logs</h1><p class="text-sm text-on-surface-variant mt-2">Prompts, responses and usage for your texts. Requests refresh automatically every 2 seconds while this page is visible.</p></div>
      <button onClick={refresh} class="border border-outline-variant px-4 py-2 hover:border-primary">Refresh</button>
    </div>
    <Show when={usage.error}><p role="alert">Could not load token usage. <button class="underline" onClick={() => refreshUsage()}>Try again</button></p></Show>
    <Show when={!usage.error && usage()}>{(current) => <div class="border border-outline-variant p-4 space-y-3">
      <div class="flex flex-wrap justify-between gap-2 text-sm"><h2 class="font-bold">Daily AI tokens</h2><span>{number(current().used)}{current().limit == null ? " used · no app token cap" : ` / ${number(current().limit)} used`}</span></div>
      <Show when={current().limit != null}><div role="progressbar" aria-label="Daily AI token usage" aria-valuemin={0} aria-valuemax={current().limit ?? 0} aria-valuenow={Math.min(current().used, current().limit ?? 0)}
        aria-valuetext={`${number(current().used)} used, ${number(current().pending)} reserved, limit ${number(current().limit)}`}
        class="h-3 bg-surface-container border border-outline-variant flex overflow-hidden">
        <div class="h-full bg-primary" style={{ width: `${percent(current().used)}%` }} />
        <div class="h-full bg-on-surface-variant opacity-40" style={{ width: `${Math.min(percent(current().pending), 100 - percent(current().used))}%` }} />
      </div></Show>
      <p class="text-xs text-on-surface-variant">{number(current().pending)} reserved or unconfirmed{current().limit == null ? ". App token cap disabled for testing. Provider and spending limits still apply." : ` · ${number(current().remaining)} available. Resets ${new Date(current().resets_at).toLocaleString()} (00:00 UTC).`}</p>
      <p class="text-xs text-on-surface-variant">All AI tasks count, including retries and fallback providers. Usage and reservations remain recorded when the app token cap is disabled.</p>
    </div>}</Show>
    <p class="text-xs text-on-surface-variant">Full prompts and responses are captured for new requests only. Cache hits make no LLM request. Each retry/fallback has its own entry; matching run IDs group them. “Succeeded” means the provider returned HTTP success; output validation can still require a retry.</p>
    <div class="flex flex-wrap items-end gap-4">
      <label class="text-sm flex flex-col gap-1">Text ID<input type="number" min="1" placeholder="All texts" value={text()} onInput={e => { setOffset(0); setText(e.currentTarget.value); }} class="bg-surface border border-outline-variant px-3 py-2 w-36" /></label>
      <label class="text-sm flex flex-col gap-1">Status<select aria-label="Status" value={status()} onChange={e => { setOffset(0); setStatus(e.currentTarget.value); }} class="bg-surface border border-outline-variant px-3 py-2">
        <option value="">All statuses</option><option value="succeeded">Succeeded</option><option value="failed">Failed</option><option value="blocked">Blocked locally</option><option value="unknown">Unknown</option><option value="in_progress">In progress</option>
      </select></label>
    </div>
    <Show when={logs.loading && !logs()}><p role="status">Loading requests…</p></Show>
    <Show when={logs.error}><p role="alert">Could not load request logs. <button class="underline" onClick={() => refreshLogs()}>Try again</button></p></Show>
    <Show when={!logs.error && logs()}>{(result) => <>
      <Show when={result().items.length} fallback={<p class="border border-outline-variant p-6">No requests found. New AI requests will appear here.</p>}>
        <div class="space-y-3"><For each={rows.items}>{log => <LogEntry log={log} />}</For></div>
      </Show>
      <div class="flex flex-wrap items-center justify-between gap-3 text-sm">
        <button class="border border-outline-variant px-4 py-2 disabled:opacity-40" disabled={offset() === 0 || logs.loading} onClick={() => setOffset(Math.max(0, offset() - 25))}>Previous</button>
        <span>{result().total ? `${offset() + 1}–${Math.min(offset() + 25, result().total)} of ${result().total}` : "0 requests"}</span>
        <button class="border border-outline-variant px-4 py-2 disabled:opacity-40" disabled={offset() + 25 >= result().total || logs.loading} onClick={() => setOffset(offset() + 25)}>Next</button>
      </div>
    </>}</Show>
  </section>;
};
export default LogsPage;
