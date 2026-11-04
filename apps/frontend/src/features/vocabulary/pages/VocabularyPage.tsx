import { Component, For, Show, createResource, createSignal } from "solid-js";
import { A, useSearchParams } from "@solidjs/router";
import { fetchVocabulary, fetchVocabularyWord, lookupVocabularyWord, setVocabularyLearned, rebuildTextVocabulary, type VocabularyWord } from "../api/vocabularyApi";

const VocabularyEntry: Component<{ word: VocabularyWord; language: string; scoped: boolean; onLearningChanged: (word: string, learned: boolean) => void }> = (props) => {
  const [open, setOpen] = createSignal(false);
  const [savingLearning, setSavingLearning] = createSignal(false);
  const [learningError, setLearningError] = createSignal("");
  const [lookingUp, setLookingUp] = createSignal(false);
  const [lookupError, setLookupError] = createSignal("");
  const [detail, { refetch, mutate }] = createResource(() => open() ? [props.language, props.word.word] as const : undefined,
    ([language, word]) => fetchVocabularyWord(language, word));
  const definition = () => detail()?.translation || props.word.translation;
  const lookup = async () => {
    setLookingUp(true);
    setLookupError("");
    try { mutate(await lookupVocabularyWord(props.language, props.word.word)); }
    catch (error) { setLookupError(error instanceof Error ? error.message : "Dictionary lookup failed. Try again."); }
    finally { setLookingUp(false); }
  };
  const toggleLearning = async () => {
    setSavingLearning(true);
    setLearningError("");
    try {
      const result = await setVocabularyLearned(props.language, props.word.word, !props.word.learned);
      props.onLearningChanged(props.word.word, result.learned);
    } catch (error) { setLearningError(error instanceof Error ? error.message : "Could not save learning status. Try again."); }
    finally { setSavingLearning(false); }
  };
  return <article class="border-b border-outline-variant" data-vocabulary-word={props.word.word}>
    <button class={`w-full grid grid-cols-[minmax(0,1fr)_auto] ${props.scoped ? "sm:grid-cols-[minmax(0,1fr)_7rem_7rem_5rem]" : "sm:grid-cols-[minmax(0,1fr)_7rem_5rem]"} items-center gap-x-3 gap-y-2 py-4 text-left`}
      aria-expanded={open()} onClick={() => setOpen(!open())} aria-label={`View ${props.word.word}`}>
      <span class="min-w-0">
        <span class="font-mono-label font-bold break-words [overflow-wrap:anywhere]">{props.word.word}</span>
        <span class="block text-sm text-on-surface-variant truncate mt-1">{definition()?.split("\n").filter(Boolean).slice(0, 2).join(" · ") || "Definition not saved"}</span>
      </span>
      <span class="font-mono-sm tabular-nums text-right" aria-label={`${props.word.count} occurrences ${props.scoped ? "in this text" : "in your library"}`}>
        {props.word.count.toLocaleString()}<span class="block sm:hidden text-xs text-on-surface-variant">{props.scoped ? `text · ${props.word.language_count.toLocaleString()} library` : "occurrences"}</span>
      </span>
      <Show when={props.scoped}><span class="hidden sm:block text-right font-mono-sm tabular-nums" aria-label={`${props.word.language_count} occurrences in your language library`}>{props.word.language_count.toLocaleString()}</span></Show>
      <span class="col-span-2 sm:col-span-1 text-xs sm:text-right text-on-surface-variant">{props.word.text_count.toLocaleString()} {props.word.text_count === 1 ? "text" : "texts"} · {open() ? "−" : "+"}</span>
    </button>
    <div class="flex flex-wrap items-center justify-between gap-3 pb-4">
      <span class="text-xs text-on-surface-variant">{[...(props.word.word_kinds ?? ["unclassified"]).filter(kind => kind !== "other"), ...(props.word.learned ? ["Learned"] : [])].join(" · ")}</span>
      <button class="text-xs border border-outline-variant px-3 py-2 hover:border-primary disabled:opacity-50"
        onClick={toggleLearning} disabled={savingLearning()} aria-label={`${props.word.learned ? "Learn again" : "Mark learned"}: ${props.word.word}`}>
        {savingLearning() ? "Saving…" : props.word.learned ? "Learn again" : "Mark learned"}
      </button>
    </div>
    <Show when={learningError()}><p role="alert" class="pb-4 text-sm">{learningError()}</p></Show>
    <Show when={open()}>
      <div class="pb-5 space-y-4 text-sm">
        <Show when={detail.loading}><p role="status">Loading word details…</p></Show>
        <Show when={detail.error}><p role="alert">Could not load word details. <button class="underline" onClick={() => refetch()}>Try again</button></p></Show>
        <Show when={definition()} fallback={
          <div class="space-y-2">
            <p>No dictionary definition saved.</p>
            <button class="border border-outline-variant px-4 py-2 hover:border-primary disabled:opacity-50" onClick={lookup} disabled={lookingUp() || detail.loading || Boolean(detail.error)}>
              {lookingUp() ? "Looking up…" : "Look up in Wiktionary"}
            </button>
            <p class="text-xs text-on-surface-variant">Sends this word to English Wiktionary and saves its definition for this language across your texts.</p>
          </div>
        }><p class="whitespace-pre-wrap break-words [overflow-wrap:anywhere]" data-vocabulary-definition>{definition()}</p></Show>
        <Show when={lookupError()}><p role="alert">{lookupError()}</p></Show>
        <Show when={detail()?.message}><p role="status">{detail()?.message}</p></Show>
        <Show when={detail()?.forms?.length}>
          <h2 class="text-xs uppercase tracking-wider text-on-surface-variant">Forms in your texts</h2>
          <ul class="flex flex-wrap gap-2"><For each={detail()?.forms}>{form => <li class="border border-outline-variant px-2 py-1 text-xs font-mono-sm break-words">{form.form} ×{form.count} <span class="text-on-surface-variant">{form.pos === "X" ? "Unclassified" : form.pos}</span><Show when={form.analysis_form}><span class="block text-on-surface-variant normal-case">Analyzed as {form.analysis_form}</span></Show></li>}</For></ul>
        </Show>
        <Show when={detail()?.sources.length}>
          <h2 class="text-xs uppercase tracking-wider text-on-surface-variant">Found in your texts</h2>
          <ul class="space-y-2"><For each={detail()?.sources}>{source => <li class="flex flex-wrap justify-between gap-2">
            <A class="underline break-words min-w-0" href={`/practice/${source.text_id}`}>{source.title}</A>
            <span class="font-mono-sm text-xs">{source.count.toLocaleString()} {source.count === 1 ? "occurrence" : "occurrences"}</span>
          </li>}</For></ul>
        </Show>
      </div>
    </Show>
  </article>;
};

const VocabularyPage: Component = () => {
  const [search, setSearch] = useSearchParams();
  const [learningMessage, setLearningMessage] = createSignal("");
  const [refreshing, setRefreshing] = createSignal(false);
  const [refreshMessage, setRefreshMessage] = createSignal("");
  const query = () => {
    const value = new URLSearchParams();
    for (const key of ["language", "text_id", "q", "sort", "offset", "kind", "status"] as const) {
      const selected = search[key];
      if (typeof selected === "string" && selected) value.set(key, key === "kind" && selected === "other" ? "all" : selected);
    }
    value.set("limit", "50");
    return value.toString();
  };
  const [data, { refetch }] = createResource(query, value => fetchVocabulary(new URLSearchParams(value)));
  const learningChanged = (word: string, learned: boolean) => {
    setLearningMessage(learned ? `${word} marked as learned. Find it with the Learned or All status filter.` : `${word} is back in your learning list.`);
    void refetch();
  };
  const refreshVocabulary = async () => {
    if (!data()?.text_id) return;
    setRefreshing(true);
    setRefreshMessage("");
    try {
      await rebuildTextVocabulary(data()!.text_id!);
      await refetch();
      setRefreshMessage("Vocabulary refreshed. Translations, exercises and progress are unchanged.");
    } catch (error) { setRefreshMessage(error instanceof Error ? error.message : "Could not refresh vocabulary. Try again."); }
    finally { setRefreshing(false); }
  };
  const change = (values: Record<string, string | undefined>) => setSearch({ ...values, offset: undefined }, { replace: true });
  return <section class="w-full max-w-max-width-content mx-auto px-margin-mobile md:px-margin-desktop py-10 sm:py-16 min-w-0">
    <div class="flex flex-wrap items-end justify-between gap-4 mb-8">
      <div><p class="font-mono-sm text-xs uppercase tracking-widest text-on-surface-variant mb-3">Your words, across your texts</p>
        <h1 class="font-headline-lg text-3xl sm:text-4xl font-bold">Vocabulary</h1></div>
      <A href="/" class="text-sm underline">Back to library</A>
    </div>
    <p class="text-sm text-on-surface-variant max-w-2xl mb-8">Browse the vocabulary extracted from your saved texts. Counts reflect occurrences in those texts and stay the same when you practise again. Saved definitions remain when you delete a text. Mark learned words to hide them from frequency previews and future exercise targets; learn them again at any time.</p>
    <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4 mb-8">
      <label class="text-xs uppercase tracking-wider">Language
        <select aria-label="Vocabulary language" class="mt-2 block w-full min-w-0 bg-surface border border-outline-variant p-3 text-sm normal-case"
          onChange={event => change({ language: event.currentTarget.value, text_id: undefined, q: undefined })}>
          <For each={Array.from(new Set([...(data()?.languages ?? []), typeof search.language === "string" ? search.language : data()?.language || "German"]))}>{language => <option value={language} selected={language === (search.language || data()?.language || "German")}>{language}</option>}</For>
        </select>
      </label>
      <label class="text-xs uppercase tracking-wider">Source
        <select aria-label="Vocabulary source" class="mt-2 block w-full min-w-0 bg-surface border border-outline-variant p-3 text-sm normal-case"
          onChange={event => change({ text_id: event.currentTarget.value || undefined })}>
          <option value="" selected={!search.text_id}>All texts in this language</option>
          <For each={data()?.texts}>{text => <option value={text.id} selected={String(text.id) === search.text_id}>{text.title}</option>}</For>
        </select>
      </label>
      <label class="text-xs uppercase tracking-wider">Search words
        <input aria-label="Search vocabulary" type="search" maxlength="200" value={search.q || ""}
          onInput={event => change({ q: event.currentTarget.value || undefined })}
          class="mt-2 block w-full min-w-0 bg-surface border border-outline-variant p-3 text-sm normal-case" placeholder="Find a word…" />
      </label>
      <label class="text-xs uppercase tracking-wider">Sort
        <select aria-label="Vocabulary sort" value={search.sort || "frequency"} onChange={event => change({ sort: event.currentTarget.value })}
          class="mt-2 block w-full min-w-0 bg-surface border border-outline-variant p-3 text-sm normal-case">
          <option value="frequency">Most frequent</option><option value="alphabetical">Alphabetical</option>
        </select>
      </label>
      <label class="text-xs uppercase tracking-wider">Word type
        <select aria-label="Vocabulary word type" value={search.kind === "other" ? "all" : search.kind || "all"} onChange={event => change({ kind: event.currentTarget.value })}
          class="mt-2 block w-full min-w-0 bg-surface border border-outline-variant p-3 text-sm normal-case">
          <option value="all">All words</option><option value="content">Content words</option><option value="function">Function words</option><option value="unclassified">Unclassified</option>
        </select>
      </label>
      <label class="text-xs uppercase tracking-wider">Learning status
        <select aria-label="Vocabulary learning status" value={search.status || "learning"} onChange={event => change({ status: event.currentTarget.value })}
          class="mt-2 block w-full min-w-0 bg-surface border border-outline-variant p-3 text-sm normal-case">
          <option value="learning">Learning</option><option value="learned">Learned</option><option value="all">All</option>
        </select>
      </label>
    </div>
    <p role="status" class="text-sm mb-4">{learningMessage()}</p>
    <Show when={data()?.incomplete_texts}>
      <p class="text-sm text-on-surface-variant mb-4">Some texts have older, partial vocabulary. Select a text and refresh its vocabulary to include all word types.</p>
    </Show>
    <Show when={data()?.text_id}>
      <button class="text-sm underline mb-4 disabled:opacity-50" disabled={refreshing()} onClick={refreshVocabulary}>{refreshing() ? "Refreshing vocabulary…" : "Refresh text vocabulary"}</button>
    </Show>
    <p role="status" class="text-sm mb-4">{refreshMessage()}</p>
    <Show when={data.loading}><p role="status" class="py-8">Loading vocabulary…</p></Show>
    <Show when={data.error}><div role="alert" class="border border-outline-variant p-6 space-y-3">
      <p>{data.error instanceof Error ? data.error.message : "Could not load vocabulary."}</p>
      <button class="underline" onClick={() => refetch()}>Try again</button>
      <A class="underline ml-4" href="/vocabulary">Reset filters</A>
    </div></Show>
    <Show when={data() && !data.loading && !data.error}>
      <div class="flex flex-wrap justify-between gap-3 border-b border-outline-variant pb-5 mb-2">
        <p class="font-mono-sm text-sm" role="status">{data()?.total.toLocaleString()} {data()?.total === 1 ? "word" : "words"} · {data()?.occurrences.toLocaleString()} {data()?.occurrences === 1 ? "occurrence" : "occurrences"}</p>
        <Show when={data()?.text_id}><A class="underline text-sm" href={`/vocabulary?language=${encodeURIComponent(data()!.language)}`}>View all {data()?.language} vocabulary</A></Show>
      </div>
      <Show when={data()?.words.length} fallback={<div class="py-12 space-y-3">
        <p class="font-bold">{search.q ? "No matching words." : "No words in this view."}</p>
        <p class="text-sm text-on-surface-variant">{search.q ? "Try another spelling or clear your search." : "Try another word type or learning status, or add a text."}</p>
      </div>}>
        <div class={`hidden sm:grid ${data()?.text_id ? "grid-cols-[minmax(0,1fr)_7rem_7rem_5rem]" : "grid-cols-[minmax(0,1fr)_7rem_5rem]"} gap-3 py-3 text-xs uppercase text-on-surface-variant`}>
          <span>Word / dictionary entry</span><span class="text-right">{data()?.text_id ? "This text" : "Occurrences"}</span><Show when={data()?.text_id}><span class="text-right">Library total</span></Show><span class="text-right">Sources</span>
        </div>
        <For each={data()?.words}>{word => <VocabularyEntry word={word} language={data()!.language} scoped={Boolean(data()?.text_id)} onLearningChanged={learningChanged} />}</For>
      </Show>
      <Show when={(data()?.total ?? 0) > 50 || (data()?.offset ?? 0) > 0}>
        <div class="flex flex-wrap items-center justify-between gap-3 mt-6">
          <button class="border border-outline-variant px-4 py-2 disabled:opacity-40" disabled={!data()?.offset}
            onClick={() => setSearch({ offset: String(Math.max(0, data()!.offset - 50)) })}>Previous words</button>
          <span class="text-sm">{Math.min(data()!.offset + 1, data()!.total)}–{Math.min(data()!.offset + 50, data()!.total)} of {data()!.total}</span>
          <button class="border border-outline-variant px-4 py-2 disabled:opacity-40" disabled={data()!.offset + 50 >= data()!.total}
            onClick={() => setSearch({ offset: String(data()!.offset + 50) })}>Next words</button>
        </div>
      </Show>
    </Show>
  </section>;
};
export default VocabularyPage;
