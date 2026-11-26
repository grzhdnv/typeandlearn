import {
  type Component,
  For,
  Show,
  createEffect,
  createMemo,
  createSignal,
  onCleanup,
  onMount,
} from "solid-js";
import {
  createInitialTypingState,
  typingReducer,
} from "../core/reducer.ts";
import { computeSessionMetrics } from "../core/statistics.ts";
import type {
  TypingAction,
  TypingMetrics,
  TypingState,
} from "../core/types.ts";

import { SpecialCharacterHelp } from "./SpecialCharacterHelp";

import { nativeInputEdit } from "../core/nativeInput.ts";
import { buildHintSpans, hintAt, presentHint } from "../core/hints.ts";

interface TypingInterfaceProps {
  targetText: string;
  specialCharacterText?: string;
  sessionKey?: string;
  disabled?: boolean;
  hints?: { words: string[]; hint: string }[];
  fullTranslation?: string;
  onContinue?: () => void;
  continueLabel?: string;
  onNavigate?: (direction: "previous" | "next") => void;
  onComplete?: (metrics: TypingMetrics) => void;
  onMetricsUpdate?: (metrics: TypingMetrics | null) => void;
}

/**
 * Keyboard-driven typing surface powered by the pure typing state reducer.
 */
export const TypingInterface: Component<TypingInterfaceProps> = (props) => {
  const [typingState, setTypingState] = createSignal<TypingState>(
    createInitialTypingState(props.targetText)
  );
  const [optionPressed, setOptionPressed] = createSignal(false);
  const [commandPressed, setCommandPressed] = createSignal(false);
  let inputRef: HTMLTextAreaElement | undefined;
  let compositionRange: { value: string; start: number; end: number } | null = null;
  // Some browsers send the final input after compositionend in the same event turn.
  let compositionCommitPending = false;
  let compositionCommitTimer: ReturnType<typeof setTimeout> | undefined;
  const resetCompositionCommit = () => {
    clearTimeout(compositionCommitTimer);
    compositionCommitPending = false;
  };
  const ownsCompositionKey = (event: KeyboardEvent) =>
    event.isComposing || event.keyCode === 229 || typingState().isComposing;

  const dispatch = (action: TypingAction) => {
    if (props.disabled) return;
    const previous = typingState();
    const next = typingReducer(previous, action);
    if (next === previous) return;
    setTypingState(next);
    const metrics = computeSessionMetrics(next);
    props.onMetricsUpdate?.(action.type === "RESTART" ? null : metrics);
    if (next.status === "completed" && previous.status !== "completed") {
      props.onComplete?.(metrics);
    }
  };

  const restoreNativeBuffer = () => {
    if (inputRef) {
      inputRef.value = typingState().typedGraphemes.join("");
      inputRef.setSelectionRange(inputRef.value.length, inputRef.value.length);
    }
  };

  const applyNativeValue = (value: string) => {
    const previous = typingState().typedGraphemes.join("");
    const edit = nativeInputEdit(previous, value);
    if (!edit.deleteCount && !edit.text) return;
    if (edit.start === typingState().cursorIndex && !edit.deleteCount) {
      dispatch({ type: "KEY_DOWN", char: edit.text, timestampMs: Date.now() });
    } else {
      dispatch({ type: "NATIVE_REPLACE", ...edit, timestampMs: Date.now() });
    }
    // Preserve the browser's selection and text during ordinary native editing.
    if (inputRef && inputRef.value !== typingState().typedGraphemes.join("")) restoreNativeBuffer();
  };

  let lastTargetText = props.targetText;
  let lastSessionKey = props.sessionKey;
  createEffect(() => {
    const targetText = props.targetText;
    const sessionKey = props.sessionKey;
    if (targetText === lastTargetText && sessionKey === lastSessionKey) return;
    lastTargetText = targetText;
    lastSessionKey = sessionKey;
    setTypingState(createInitialTypingState(targetText));
    props.onMetricsUpdate?.(null);
    if (inputRef) {
      inputRef.value = "";
      inputRef.focus();
    }
  });

  createEffect(() => {
    if (!props.disabled) inputRef?.focus();
  });

  const hintSpans = createMemo(() => buildHintSpans(props.targetText, props.hints ?? []));
  const currentSpan = () => hintAt(hintSpans(), typingState().cursorIndex);
  const currentWord = () => currentSpan()?.word ?? "";
  const currentHintGroup = () => currentSpan()?.group ?? null;

  const hintPresentation = createMemo(() => {
    const span = currentSpan();
    return span ? presentHint(hintSpans(), span) : null;
  });

  const hintVisible = () => optionPressed();
  const fullTranslationVisible = () => optionPressed() && commandPressed();

  const isHighlighted = (index: number) => {
    if (!hintVisible()) return false;
    const group = currentHintGroup();
    if (!group) return false;

    const span = hintAt(hintSpans(), index);
    return !!span && index < span.end && span.group === group;
  };

  /**
   * Track modifier keys and global shortcuts
   */
  const handleKeyDown = (event: KeyboardEvent) => {
    if (props.disabled || event.defaultPrevented || ownsCompositionKey(event)) return;
    const target = event.target;
    if (target instanceof HTMLElement && target !== inputRef &&
        target.closest("input, textarea, select, button, a, summary, [contenteditable=true], [role=dialog]")) return;
    if (event.key === "Alt") setOptionPressed(true);
    if (event.key === "Meta") setCommandPressed(true);

    // Intercept restart shortcuts (Ctrl+R, Cmd+R, Esc) so the browser page does not reload
    if (
      (event.key.toLowerCase() === "r" && (event.ctrlKey || event.metaKey)) ||
      event.key === "Escape"
    ) {
      event.preventDefault();
      dispatch({ type: "RESTART", timestampMs: Date.now() });
      if (inputRef) {
        inputRef.value = "";
        inputRef.focus();
      }
      return;
    }

    // Auto-focus the input if typing starts and focus is lost
    if (
      event.target instanceof HTMLElement &&
      event.target.tagName !== "INPUT" &&
      event.target.tagName !== "TEXTAREA"
    ) {
      const isButton = event.target.tagName === "BUTTON" || event.target.tagName === "A";
      const isActionKey = event.key === "Enter" || event.key === " ";

      if (isButton && isActionKey) {
        return;
      }

      if (event.key.length === 1 || event.key === "Backspace") {
        inputRef?.focus();
      }
    }
  };

  const handleKeyUp = (event: KeyboardEvent) => {
    if (event.key === "Alt") setOptionPressed(false);
    if (event.key === "Meta") setCommandPressed(false);
  };

  const resetModifierState = () => {
    setOptionPressed(false);
    setCommandPressed(false);
  };

  onMount(() => {
    globalThis.addEventListener("keydown", handleKeyDown);
    globalThis.addEventListener("keyup", handleKeyUp);
    globalThis.addEventListener("blur", resetModifierState);
    if (inputRef) {
      inputRef.focus();
    }
  });

  onCleanup(() => {
    resetCompositionCommit();
    globalThis.removeEventListener("keydown", handleKeyDown);
    globalThis.removeEventListener("keyup", handleKeyUp);
    globalThis.removeEventListener("blur", resetModifierState);
  });

  const handleCanvasClick = () => {
    if (inputRef) inputRef.focus();
  };

  return (
    <>
      <div class="relative group" onClick={handleCanvasClick}>
        <div class="absolute -inset-4 border-2 border-primary opacity-0 group-focus-within:opacity-10 transition-opacity pointer-events-none"></div>
        {/* The Typing Canvas */}
        <div
          class="bg-surface-container-lowest border border-outline-variant p-4 sm:p-10 min-h-[240px] sm:min-h-[320px] shadow-sm relative focus-within:border-primary transition-colors cursor-text"
          id="typing-canvas"
        >
          <div class="mb-4 pb-2 min-h-10 border-b border-outline-variant/30 text-on-surface-variant font-mono-sm text-mono-sm grid grid-cols-[1fr_auto_1fr] gap-2 items-center">
            <span class="opacity-60">Type the text as it appears.</span>
            <div class="text-center">
              <Show when={typingState().status === "completed" && !props.disabled && props.onContinue}>
                <button
                  id="sentence-review"
                  onClick={() => props.onContinue?.()}
                  class="relative z-20 whitespace-nowrap text-primary border-b border-primary cursor-pointer"
                >
                  {props.continueLabel ?? "Enter to continue"}
                </button>
              </Show>
            </div>
            <span class="uppercase tracking-tighter text-right opacity-60">CTRL+R or ESC to restart</span>
          </div>

          {/* Target Text Container */}
          <div class="font-mono-input text-[24px] leading-[1.8] tracking-normal select-none relative z-10 whitespace-pre-wrap">
            <For each={typingState().targetGraphemes}>
              {(char, index) => {
                const isTyped = () => index() < typingState().cursorIndex;
                const typedChar = () => typingState().typedGraphemes[index()];
                const isMistake = () => isTyped() && typedChar() !== char;
                const isCurrent = () => index() === typingState().cursorIndex;

                return (
                  <span
                    class={
                      "relative " +
                      (isMistake()
                        ? "text-error bg-error-container"
                        : isTyped()
                          ? "text-completed"
                          : "text-light")
                    }
                    style={{
                      "background-color":
                        isHighlighted(index()) && char !== " " && !isMistake()
                          ? "rgba(59, 130, 246, 0.2)"
                          : undefined,
                    }}
                  >
                    <Show when={isCurrent()}>
                      <span class="caret-blink"></span>
                    </Show>
                    {char}
                  </span>
                );
              }}
            </For>
            <Show when={typingState().cursorIndex >= typingState().targetGraphemes.length}>
              <span class="relative">
                <span class="caret-blink"></span>&nbsp;
              </span>
            </Show>
          </div>

          {/* Hidden Input to capture keystrokes and IME composition */}
          <textarea
            ref={inputRef}
            aria-label="Type the displayed text"
            disabled={props.disabled}
            onPaste={(e) => e.preventDefault()}
            onDrop={(e) => e.preventDefault()}
            onBeforeInput={(e) => {
              if (e.inputType === "insertFromPaste" || e.inputType === "insertFromDrop") e.preventDefault();
            }}
            onInput={(e) => {
              if (e.isComposing || typingState().isComposing) return;
              if (compositionCommitPending || e.inputType === "insertFromComposition" || e.inputType === "insertCompositionText") {
                restoreNativeBuffer();
                return;
              }
              applyNativeValue(e.currentTarget.value);
            }}
            onKeyDown={(e) => {
              if (ownsCompositionKey(e)) return;
              resetCompositionCommit();
              if ((e.key === "[" || e.key === "]") && props.onNavigate &&
                  !e.isComposing && !e.ctrlKey && !e.metaKey && !e.altKey &&
                  typingState().targetGraphemes[typingState().cursorIndex] !== e.key) {
                e.preventDefault();
                e.stopPropagation();
                if (!e.repeat) props.onNavigate(e.key === "[" ? "previous" : "next");
                return;
              }
              if (e.key === "Enter" && !e.isComposing) {
                e.preventDefault();
                if (typingState().status === "completed" && props.onContinue) {
                  e.stopPropagation();
                  if (!e.repeat) props.onContinue();
                  return;
                }
                if (typingState().cursorIndex >= typingState().targetGraphemes.length) {
                  dispatch({ type: "FINISH", timestampMs: Date.now() });
                } else {
                  dispatch({ type: "KEY_DOWN", char: "\n", timestampMs: Date.now() });
                }
                restoreNativeBuffer();
              }
              if (e.key === "Backspace") {
                e.preventDefault();
                dispatch({
                  type: "BACKSPACE",
                  mode: e.ctrlKey || e.altKey ? "word" : "char",
                  timestampMs: Date.now(),
                });
                restoreNativeBuffer();
              }
            }}
            onCompositionStart={() => {
              resetCompositionCommit();
              const value = typingState().typedGraphemes.join("");
              compositionRange = { value, start: Math.min(inputRef?.selectionStart ?? value.length, value.length),
                end: Math.min(inputRef?.selectionEnd ?? value.length, value.length) };
              dispatch({ type: "COMPOSITION_START", timestampMs: Date.now() });
            }}
            onCompositionUpdate={(e) => {
              dispatch({
                type: "COMPOSITION_UPDATE",
                data: e.data,
                timestampMs: Date.now(),
              });
            }}
            onCompositionEnd={(e) => {
              resetCompositionCommit();
              const range = compositionRange;
              compositionRange = null;
              const current = e.currentTarget.value;
              const fallback = range ? range.value.slice(0, range.start) + e.data + range.value.slice(range.end) : e.data;
              const committed = !e.data ? (range?.value ?? typingState().typedGraphemes.join(""))
                : current !== range?.value && current.normalize("NFC").includes(e.data.normalize("NFC")) ? current : fallback;
              dispatch({ type: "COMPOSITION_END", data: "", timestampMs: Date.now() });
              if (e.data) applyNativeValue(committed);
              restoreNativeBuffer();
              compositionCommitPending = true;
              compositionCommitTimer = setTimeout(resetCompositionCommit, 0);
            }}
            autocapitalize="off"
            autocorrect="off"
            autocomplete="off"
            autofocus
            class="absolute inset-0 opacity-0 cursor-default"
            spellcheck={false}
            id="typing-hidden-input"
          />
        </div>
      </div>

      {/* Contextual Hints */}
      <div class="mt-6 flex flex-col md:flex-row justify-between items-center gap-4">
        <div class="text-on-surface-variant font-mono-sm text-mono-sm italic opacity-70">
          Hold <span class="not-italic font-bold px-1.5 py-0.5 bg-surface-container border border-outline-variant rounded">⌥ Option</span> for word hint, <span class="not-italic font-bold px-1.5 py-0.5 bg-surface-container border border-outline-variant rounded">⌥+⌘</span> for full translation
        </div>
        <div class="text-on-surface font-mono-label text-mono-label">
          <Show when={hintVisible()} fallback={<span class="opacity-0">Placeholder to maintain height</span>}>
            <Show when={fullTranslationVisible()} fallback={
              <span id="word-hint" class="break-words" aria-live="polite">
                <Show when={hintPresentation()} fallback={<span><strong>{currentWord()}</strong> (no reliable hint)</span>}>
                  {presentation => <>
                    <span data-hint-source><For each={presentation().source}>{part =>
                      <Show when={part.highlighted} fallback={part.text}><mark class="bg-primary/15 text-on-surface font-bold rounded px-0.5">{part.text}</mark></Show>
                    }</For></span>
                    {" = "}
                    <span data-hint-translation><For each={presentation().translation}>{part =>
                      <Show when={part.highlighted} fallback={part.text}><mark class="bg-primary/15 text-on-surface font-bold rounded px-0.5">{part.text}</mark></Show>
                    }</For></span>
                    <Show when={currentHintGroup()?.grammar_note}>
                      <span data-grammar-note class="block text-xs font-normal text-on-surface-variant mt-1 normal-case">{currentHintGroup()?.grammar_note}</span>
                    </Show>
                    <Show when={presentation().gap}><span data-hint-gap role="status" class="block text-xs font-normal mt-1">
                      {presentation().gap === "source" ? "No word-level link for this word; the phrase meaning is shown."
                        : presentation().gap === "target" ? "Some English words have no source link."
                        : "Word links are unavailable; the phrase meaning is shown."}
                    </span></Show>
                  </>}
                </Show>
              </span>
            }>
              <span><strong>Translation</strong>{props.fullTranslation ? ` → ${props.fullTranslation}` : " (not available)"}</span>
            </Show>
          </Show>
        </div>
      </div>
      <SpecialCharacterHelp text={props.specialCharacterText ?? props.targetText} />
    </>
  );
};
