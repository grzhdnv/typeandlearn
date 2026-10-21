import { type Component, For, Show, createMemo } from "solid-js";
import { specialCharacterHelp } from "../core/specialCharacters.ts";

export const SpecialCharacterHelp: Component<{ text: string }> = (props) => {
  const help = createMemo(() => specialCharacterHelp(props.text));
  return (
    <Show when={help().shortcuts.length || help().otherLetters.length}>
      <details id="special-character-help" class="mt-4 text-on-surface-variant font-mono-sm text-mono-sm">
        <summary class="cursor-pointer w-fit max-w-full text-primary focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary focus-visible:outline-offset-4">
          How to type special characters
        </summary>
        <div class="mt-3 p-4 border border-outline-variant bg-surface-container-lowest space-y-3">
          <Show when={help().shortcuts.length}>
            <p class="font-bold">Mac · U.S./ABC keyboard</p>
            <dl class="space-y-2">
              <For each={help().shortcuts}>{(row) => (
                <div class="grid gap-1 sm:grid-cols-[8rem_1fr] sm:gap-4">
                  <dt class="font-bold break-words">{row.characters.join(" ")}</dt>
                  <dd class="min-w-0 break-words">{row.instruction}</dd>
                </div>
              )}</For>
            </dl>
            <p>For an uppercase final letter, hold Shift when typing that letter.</p>
          </Show>
          <Show when={help().otherLetters.length}>
            <p>Other letters in this text: <strong>{help().otherLetters.join(" ")}</strong>. Use a keyboard layout that includes them.</p>
          </Show>
          <p>
            Using Windows, Linux, or another keyboard layout? Add the text’s language in your system keyboard settings, then switch to that layout.
            On a Mac, open System Settings → Keyboard → Text Input → Edit to add a layout.
          </p>
          <a class="inline-block text-primary underline" href="https://support.apple.com/guide/mac-help/use-the-keyboard-viewer-mchlp1015/mac" target="_blank" rel="noopener noreferrer">
            Find keys with the Mac Keyboard Viewer
          </a>
        </div>
      </details>
    </Show>
  );
};
