// The popup with the music, the pictures or the map of one question, opened from the question's row. Everything else is
// edited in the row itself. The dialog is inside the form, so its fields have a data-path and are saved while
// typing like the rest; closing it only closes it.

import { stopClip } from "./clip";
import { choice, h, must, type Attrs } from "./dom";
import { picturesAt, questionAt } from "./form";
import { editing, page } from "./page";
import { audioPicker, pickerId } from "./picker";
import { pictureFields, showSide } from "./pictures";
import { closePlace, openPlace, placeFields } from "./place";
import { categoryName, focusFirst } from "./render";
import type { FormFinal, FormQuestion, MusicSource, Pictures } from "./types";

export type PartKey = "music" | "place" | keyof Pictures;

let opener = ""; // the button in the row that opened it: gets the focus back

// The element that shows this question's music or pictures (or the final's), if it is on the page now.
export const partOf = (part: FormQuestion | FormFinal): HTMLElement | null =>
  [...page.editor.querySelectorAll<HTMLElement>(".builder-part")]
    .find((el) => picturesAt(editing().quiz, el.dataset.loc ?? "") === part) ?? null;

export const partButton = (path: string, key: PartKey): string => `[data-part="${path}.${key}"]`;

export function openPart(ci: number, qi: number, key: PartKey): void {
  const path = `categories.${ci}.questions.${qi}`;
  const q = questionAt(editing().quiz, path);
  const cat = editing().quiz.categories[ci];
  if (!q || !cat) return;
  closePart();
  const dialog = page.partDialog;
  const music = key === "music";
  must("h2", dialog).textContent = music ? "Musikk" : key === "place" ? "Hvor er dette?" : "Bilder";
  must(".builder-part-about", dialog).textContent =
    `${categoryName(cat, ci)} · ${q.value.trim() || "uten poeng"}${q.question.trim() ? `: ${q.question.trim()}` : ""}`;
  dialog.classList.toggle("builder-part-music", music);
  must(".builder-dialog-body", dialog).replaceChildren(
    h("div", { class: "builder-part", "data-loc": path }, ...(key === "music" ? [musicFields(q, path)]
      : key === "place" ? [placeFields(q, path)] : pictureFields(path, q, key))));
  opener = partButton(path, key);
  dialog.showModal();
  if (key === "place") {
    openPlace(dialog);
    must(".builder-place-map", dialog).focus();
    return;
  }
  must(music ? ":checked" : `[data-key="${key}"] [data-action="picture-upload"]`, dialog).focus();
}

export function closePart(): void {
  if (page.partDialog.open) page.partDialog.close();
}

type TextKey = "youtube" | "start" | "end";

function musicFields(q: FormQuestion, path: string): HTMLElement {
  const field = (label: string, key: TextKey, attrs: Attrs = {}): HTMLElement =>
    h("label", { class: `builder-field builder-field-${key}` }, h("span", { text: label }),
      h("input", { type: "text", autocomplete: "off", "data-path": `${path}.${key}`, value: q[key], ...attrs }));
  const music = h("fieldset", { class: "builder-music" },
    h("legend", { text: "Hvor kommer musikken fra?" }),
    h("div", { class: "choices" }, ...choice(pickerId(path, "source"), [
      { value: "", text: "Ingen" }, { value: "youtube", text: "YouTube" }, { value: "audio", text: "Lydfil" },
    ], q.source, { "data-path": `${path}.source` })),
    h("div", { class: "builder-clip" },
      field("YouTube-lenke eller video-ID", "youtube", { placeholder: "https://www.youtube.com/watch?v=…" }),
      h("div", { class: "builder-field builder-field-audio" },
        h("label", { for: pickerId(path, "audio") }, h("span", { text: "Lydfil" })),
        audioPicker(path, "audio", q.audio, "Søk, f.eks. take on me")),
      field("Start", "start", { placeholder: "0:00" }),
      field("Slutt", "end", { placeholder: "slutten" }),
      h("button", { type: "button", class: "tool builder-test", "data-action": "test", text: "▶ Test" })),
    h("p", { class: "muted builder-preview", "aria-live": "polite", hidden: true }),
    h("div", { class: "builder-upload" },
      h("button", { type: "button", class: "tool", "data-action": "upload", text: "📁 Last opp lydfil" }),
      h("input", { type: "file", class: "builder-upload-input", hidden: true, accept: "audio/*,.mp3,.m4a,.mp4,.aac,.wav" }),
      h("p", { class: "muted builder-upload-status", "aria-live": "polite", hidden: true }),
      h("p", { class: "muted builder-audio-help",
        text: `Velg en fil på serveren, eller last opp en ny: MP3, M4A/MP4 (AAC), AAC eller WAV, maks ${page.maxAudioMb} MB.` })));
  showMusicFields(music, q.source);
  return music;
}

export function showMusicFields(music: HTMLElement, kind: MusicSource): void {
  must(".builder-field-youtube", music).hidden = kind !== "youtube";
  must(".builder-field-audio", music).hidden = kind !== "audio";
  must(".builder-upload", music).hidden = kind !== "audio";
  must(".builder-clip", music).hidden = !kind;
}

export function setupPart(): void {
  const dialog = page.partDialog;
  // A press that starts and ends on the backdrop closes it. Marking text and letting go outside doesn't.
  let onBackdrop = false;
  dialog.addEventListener("pointerdown", (e) => { onBackdrop = e.target === dialog; });
  dialog.addEventListener("click", (e) => {
    if (e.target === dialog && onBackdrop) dialog.close();
  });
  dialog.addEventListener("change", (e) => {
    const input = e.target;
    if (input instanceof HTMLInputElement && input.name === "builder-side") showSide(dialog, input.value);
  });
  dialog.addEventListener("close", () => {
    stopClip();
    closePlace();
    must(".builder-dialog-body", dialog).replaceChildren();
    focusFirst(opener);
  });
}
