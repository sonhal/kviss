// Choosing an audio file that is on the server. (Pictures are picked by sight: pictures.ts.)
//
// The field is a combobox (WAI-ARIA 1.2 pattern, list autocomplete): typing filters the files in the media folder
// (GET /api/media/lyd), ↓/↑ and Enter or a tap picks one. The text in the field is still the value, so
// a name can be typed by hand, and the page still works if the list can't be fetched.

import { stopClipOf } from "./clip";
import { h, targetOf } from "./dom";
import { audioFiles } from "./files";
import { page } from "./page";
import { folded, megabytes } from "./text";
import type { MediaFile } from "./types";

export const MAX_OPTIONS = 50;

let typing = false; // whether the open list follows what is being typed

export const pickerId = (path: string, key: string): string => `b-${path.replaceAll(".", "-")}-${key}`;

export function audioPicker(path: string, key: string, value: string, placeholder: string): HTMLElement {
  const id = pickerId(path, key);
  return h("div", { class: "builder-combo" },
    h("input", { id, type: "text", role: "combobox", "aria-autocomplete": "list", "aria-expanded": "false",
      "aria-controls": `${id}-list`, autocomplete: "off", spellcheck: "false", "data-path": `${path}.${key}`,
      placeholder, value }),
    h("ul", { id: `${id}-list`, class: "builder-combo-list", role: "listbox", "aria-label": "Lydfiler på serveren",
      hidden: true }));
}

interface Match {
  file: MediaFile;
  rank: number;
  start: number;
  end: number;
  chars: string[];
}

export function matches(files: MediaFile[], query: string): Match[] {
  const q = folded(query.trim()).text;
  const found: Match[] = [];
  for (const file of files) {
    const name = folded(file.name);
    const at = q ? name.text.indexOf(q) : 0;
    if (at < 0) continue;
    const base = name.text.lastIndexOf("/") + 1;
    // A match at the start of the file name (or folder) first, then by name.
    const rank = !q || at === base || at === 0 ? 0 : 1;
    const start = q ? name.from[at] ?? 0 : 0;
    const end = q ? (name.from[at + q.length - 1] ?? 0) + 1 : 0;
    found.push({ file, rank, start, end, chars: name.chars });
  }
  return found.sort((a, b) => a.rank - b.rank || a.file.name.localeCompare(b.file.name, "nb"));
}

const listOf = (input: HTMLInputElement): HTMLElement | null =>
  document.getElementById(input.getAttribute("aria-controls") ?? "");

function renderOptions(input: HTMLInputElement): void {
  const list = listOf(input);
  if (!list) return;
  const note = (text: string): HTMLElement => h("li", { class: "builder-combo-note", role: "presentation", text });
  input.removeAttribute("aria-activedescendant");
  const files = audioFiles.files;
  if (!files) {
    list.replaceChildren(note(audioFiles.failed ? "Fant ikke lydfilene. Du kan fortsatt skrive filnavnet." : "Henter lydfiler …"));
    return;
  }
  // A file chosen before doesn't filter: opening the list again shows what else there is.
  const chosen = !typing && audioFiles.has(input.value.trim());
  const found = matches(files, chosen ? "" : input.value);
  const shown = found.slice(0, MAX_OPTIONS);
  list.replaceChildren(...shown.map(({ file, start, end, chars }, i) => {
    const name = h("span", { class: "builder-combo-name" }, chars.slice(0, start).join(""),
      end > start ? h("mark", { text: chars.slice(start, end).join("") }) : null, chars.slice(end).join(""));
    const meta = [file.size ? megabytes(file.size) : null,
      file.quizzes.length ? `brukes i ${file.quizzes.map((t) => `«${t}»`).join(", ")}` : null];
    return h("li", { id: `${list.id}-${i}`, role: "option", class: "builder-combo-option", "aria-selected": "false",
      "data-name": file.name },
    h("span", { class: "builder-combo-text" }, name, h("span", { class: "muted", text: meta.filter(Boolean).join(" · ") })));
  }));
  if (!found.length) {
    list.append(note(files.length ? "Ingen treff. Du kan skrive filnavnet selv, eller laste opp filen." : "Ingen lydfiler på serveren ennå. Last opp en."));
  } else if (found.length > shown.length) {
    list.append(note(`Viser ${shown.length} av ${found.length}. Skriv mer for å finne resten.`));
  }
}

function openOptions(input: HTMLInputElement): void {
  audioFiles.fetch();
  renderOptions(input);
  const list = listOf(input);
  if (list) list.hidden = false;
  input.setAttribute("aria-expanded", "true");
}

function closeOptions(input: HTMLInputElement): void {
  const list = listOf(input);
  if (!list) return;
  list.hidden = true;
  input.setAttribute("aria-expanded", "false");
  input.removeAttribute("aria-activedescendant");
}

function activeOption(input: HTMLInputElement): HTMLElement | null {
  const id = input.getAttribute("aria-activedescendant");
  return id ? document.getElementById(id) : null;
}

function moveActive(input: HTMLInputElement, step: number): void {
  const options = [...(listOf(input)?.querySelectorAll<HTMLElement>('[role="option"]') ?? [])];
  if (!options.length) return;
  const at = options.indexOf(activeOption(input) as HTMLElement);
  const next = options[at < 0 ? (step > 0 ? 0 : options.length - 1) : (at + step + options.length) % options.length];
  if (!next) return;
  options.forEach((o) => o.setAttribute("aria-selected", String(o === next)));
  input.setAttribute("aria-activedescendant", next.id);
  next.scrollIntoView({ block: "nearest" });
}

function chooseFile(input: HTMLInputElement, name: string): void {
  closeOptions(input);
  if (input.value === name) return;
  stopClipOf(input.closest(".builder-part"));
  input.value = name;
  input.dispatchEvent(new Event("input", { bubbles: true })); // saved like typing
}

const asCombo = (el: EventTarget | null): HTMLInputElement | null =>
  el instanceof HTMLInputElement && el.getAttribute("role") === "combobox" ? el : null;

export function setupPicker(): void {
  const editor = page.editor;
  // Show the list again when it arrives, if a field's list is still open.
  audioFiles.settled = () => {
    const input = asCombo(document.activeElement);
    if (input?.getAttribute("aria-expanded") === "true") renderOptions(input);
  };

  editor.addEventListener("focusin", (e) => {
    const input = asCombo(e.target);
    if (!input) return;
    typing = false;
    openOptions(input);
  });
  editor.addEventListener("focusout", (e) => {
    const input = asCombo(e.target);
    if (input && !input.parentElement?.contains(e.relatedTarget as Node | null)) closeOptions(input);
  });
  // Only typing filters: chooseFile's own input event (isTrusted false) leaves the list closed.
  editor.addEventListener("input", (e) => {
    const input = asCombo(e.target);
    if (!input || !e.isTrusted) return;
    typing = true;
    openOptions(input);
  });
  editor.addEventListener("keydown", (e) => {
    const input = asCombo(e.target);
    if (!input) return;
    const open = input.getAttribute("aria-expanded") === "true";
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (!open) openOptions(input);
      moveActive(input, e.key === "ArrowDown" ? 1 : -1);
    } else if (e.key === "Enter" && open) {
      e.preventDefault(); // never submits the quiz from here
      const option = activeOption(input);
      if (option) chooseFile(input, option.dataset.name ?? ""); else closeOptions(input);
    } else if (e.key === "Escape" && open) {
      e.preventDefault();
      closeOptions(input);
    }
  });
  // mousedown would take the focus from the field and close the list before the click.
  editor.addEventListener("mousedown", (e) => {
    if (targetOf(e)?.closest(".builder-combo-list")) e.preventDefault();
  });
  editor.addEventListener("click", (e) => {
    const option = targetOf(e)?.closest<HTMLElement>(".builder-combo-option");
    const input = option?.closest(".builder-combo")?.querySelector("input");
    if (option && input) chooseFile(input, option.dataset.name ?? "");
  });
}
