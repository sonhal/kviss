// Drawing the editor: the category shown, its questions as rows, the open question's fields,
// the list of categories beside them, the progress, and the problems from the last save.

import { isDone, missing, placeOf } from "./check";
import { stopClip } from "./clip";
import { draftHref } from "./drafts";
import { choice, h, isField, must, type Attrs, type Child } from "./dom";
import { getPath, hasPicture, MAX_CATEGORIES, MAX_QUESTIONS, questionAt } from "./form";
import { filePicker, pickerId } from "./picker";
import { pictureFields } from "./pictures";
import { editing, inEditor, page, state } from "./page";
import { count, listing, when } from "./text";
import type { FormCategory, FormQuestion, Location, MusicSource } from "./types";

export function show(name: keyof typeof page.views): void {
  stopClip();
  for (const [key, el] of Object.entries(page.views)) el.hidden = key !== name;
  window.scrollTo(0, 0);
  page.root.closest(".admin")?.scrollTo(0, 0);
}

export const setStatus = (message: string): void => {
  inEditor(".builder-status").textContent = message;
};

// Fill the editor with the open draft.
export function fillEditor(): void {
  const draft = editing();
  page.editor.querySelectorAll<HTMLElement>("[data-path]").forEach((el) => {
    if (el.closest(".builder-categories")) return;
    const value = getPath(draft.quiz, el.dataset.path ?? "");
    if (el instanceof HTMLInputElement && el.type === "checkbox") el.checked = Boolean(value);
    else if (isField(el)) el.value = typeof value === "string" ? value : "";
  });
  renderFinal();
  renderSettings();
  renderReplaces();
  renderCategories();
  announce("");
  setStatus(draft.updated ? `Utkast lagret ${when(draft.updated)}` : "");
}

export function renderFinal(): void {
  const form = editing().quiz;
  const final = inEditor<HTMLFieldSetElement>(".builder-final");
  const pictures = inEditor(".builder-final-pictures");
  pictures.replaceChildren(...pictureFields("final", form.final, "finale"));
  const details = pictures.closest("details");
  if (details) details.open = hasPicture(form.final);
  final.hidden = !form.finalOn;
  final.disabled = !form.finalOn;
}

export function renderSettings(): void {
  const players = editing().quiz.players.split("\n").filter((p) => p.trim()).length;
  inEditor(".builder-settings-what").textContent = players ? `· ${count(players, "deltaker", "deltakere")}` : "· deltakere";
}

export function renderReplaces(): void {
  const draft = editing();
  const replaces = inEditor(".builder-replaces");
  replaces.hidden = !draft.origin && !draft.copyOf;
  replaces.replaceChildren();
  if (!draft.origin && draft.copyOf) {
    replaces.append(`En kopi av «${draft.copyOf}». Den blir en ny kviss når du lagrer, og originalen blir som den er.`);
  }
  if (draft.origin) {
    replaces.append(`Endrer den lagrede kvissen «${draft.originTitle || draft.origin}». Når du lagrer, `
      + "erstattes den. Spill som allerede er startet, beholder sin egen kopi.");
    if (page.source && page.source.slug === draft.origin && state.resumedId === draft.id) {
      replaces.append(" Du fortsetter på et utkast fra ", when(draft.updated), ". ",
        h("button", { type: "button", class: "tool", "data-action": "reload-source", text: "Hent den lagrede versjonen" }));
    }
  }
}

// After a change to the categories or questions: the problems' places may have moved.
export function renderCategories(): void {
  clearProblems();
  renderEditor();
}

export function renderEditor(): void {
  stopClip();
  const cats = editing().quiz.categories;
  state.activeCat = Math.min(Math.max(0, state.activeCat), Math.max(0, cats.length - 1));
  const cat = cats[state.activeCat];
  if (!cat || (state.openQ !== null && state.openQ >= cat.questions.length)) state.openQ = null;
  renderNav();
  inEditor(".builder-categories").replaceChildren(cat ? categoryEl(cat, state.activeCat)
    : h("div", { class: "builder-empty" },
      h("p", { class: "muted", text: "Ingen kategorier ennå. Lag en ny, eller hent en fra en annen kviss." }),
      h("p", {}, h("button", { type: "button", class: "tool", "data-action": "import", text: "📥 Hent fra annen kviss" }))));
  markProblems();
  renderProgress();
}

export const categoryName = (cat: FormCategory, ci: number): string => cat.name.trim() || `Kategori ${ci + 1}`;

export function renderNav(): void {
  const cats = editing().quiz.categories;
  const summary = (cat: FormCategory): string => {
    const done = cat.questions.filter(isDone).length;
    return [`${done}/${cat.questions.length}`, cat.questions.some((q) => q.source) ? "♪" : null,
      cat.questions.some(hasPicture) ? "🖼" : null].filter(Boolean).join(" · ");
  };
  const flagged = new Set(state.problems.filter((p) => p.location[0] === "categories").map((p) => p.location[1]));
  const list = inEditor(".builder-cat-list");
  const scrolled = list.scrollLeft;
  list.replaceChildren(...cats.map((cat, ci) => h("li", {},
    h("button", { type: "button", class: `builder-cat-pick${flagged.has(ci) ? " has-problem" : ""}`, "data-action": "cat-show",
      "data-index": ci, "aria-current": ci === state.activeCat ? "true" : null },
    h("span", { class: "builder-cat-pick-name", text: categoryName(cat, ci) }),
    h("span", { class: "muted", text: summary(cat) }),
    flagged.has(ci) ? h("span", { class: "visually-hidden", text: " (har feil)" }) : null))));
  // On a phone the list is a row that scrolls sideways: stay where it was, or go to the category just picked.
  list.scrollLeft = scrolled;
  const navCat = `${editing().id}/${state.activeCat}/${cats.length}`;
  if (state.navCat !== navCat) {
    state.navCat = navCat;
    const chip = list.children[state.activeCat];
    if (chip instanceof HTMLElement && list.scrollWidth > list.clientWidth) {
      list.scrollLeft += chip.getBoundingClientRect().left - list.getBoundingClientRect().left
        - (list.clientWidth - chip.offsetWidth) / 2;
    }
  }
  inEditor<HTMLButtonElement>('[data-action="cat-add"]').disabled = cats.length >= MAX_CATEGORIES;
}

export function renderProgress(): void {
  const questions = editing().quiz.categories.flatMap((c) => c.questions);
  const done = questions.filter(isDone).length;
  inEditor(".builder-progress").textContent = `${done} av ${count(questions.length, "spørsmål", "spørsmål")} utfylt`;
  const link = inEditor(".builder-problems-link");
  const n = state.problems.length;
  link.hidden = !n;
  link.textContent = n === 1 ? "1 ting å rette" : `${n} ting å rette`;
}

function toolButton(action: string, index: number, text: string, label: string, attrs: Attrs = {}): HTMLButtonElement {
  return h("button", { type: "button", class: "tool", "data-action": action, "data-index": index,
    "aria-label": label, title: label, text, ...attrs });
}

function categoryEl(cat: FormCategory, ci: number): HTMLElement {
  const path = `categories.${ci}`;
  const id = `b-cat-${ci}`;
  const n = editing().quiz.categories.length;
  return h("fieldset", { class: "builder-category", "data-loc": path, "data-ci": ci },
    h("div", { class: "builder-row" },
      h("label", { for: id, class: "builder-cat-label", text: `Kategori ${ci + 1} av ${n}` }),
      h("span", { class: "builder-tools" },
        toolButton("cat-up", ci, "↑", "Flytt kategorien opp", { disabled: ci === 0 }),
        toolButton("cat-down", ci, "↓", "Flytt kategorien ned", { disabled: ci === n - 1 }),
        toolButton("cat-dup", ci, "⧉ Kopi", "Lag en kopi av kategorien", { disabled: n >= MAX_CATEGORIES }))),
    h("input", { id, type: "text", maxlength: 100, autocomplete: "off", placeholder: "Geografi",
      "data-path": `${path}.name`, value: cat.name }),
    h("ol", { class: "builder-questions" }, ...cat.questions.map((q, qi) => questionEl(q, ci, qi, cat.questions.length))),
    h("div", { class: "builder-row builder-cat-actions" },
      h("button", { type: "button", class: "tool", "data-action": "q-add", "data-ci": ci,
        disabled: cat.questions.length >= MAX_QUESTIONS, text: "＋ Spørsmål" }),
      h("button", { type: "button", class: "tool bad builder-cat-delete", "data-action": "cat-delete", "data-index": ci,
        text: "Slett kategorien" })));
}

function rowContent(q: FormQuestion): Child[] {
  const lack = missing(q);
  const excerpt = q.question.trim().replace(/\s+/g, " ");
  return [
    h("span", { class: "builder-q-points", text: q.value.trim() || "–" }),
    h("span", { class: `builder-q-text${excerpt ? "" : " muted"}`, text: excerpt || "Uten spørsmål" }),
    q.source ? h("span", { class: "builder-q-music", title: "Musikk", text: "♪" }) : null,
    hasPicture(q) ? h("span", { class: "builder-q-music", title: "Bilde", text: "🖼" }) : null,
    h("span", { class: `builder-q-state${lack.length ? "" : " done"}`, text: lack.length ? `mangler ${listing(lack)}` : "✓ utfylt" }),
  ];
}

function questionEl(q: FormQuestion, ci: number, qi: number, length: number): HTMLElement {
  const path = `categories.${ci}.questions.${qi}`;
  const open = state.openQ === qi;
  const bodyId = `b-q-${ci}-${qi}`;
  return h("li", { class: `builder-question${open ? " open" : ""}`, "data-loc": path, "data-qi": qi },
    h("div", { class: "builder-q-head" },
      h("button", { type: "button", class: "builder-q-row", "data-action": "q-open", "data-index": qi,
        "aria-expanded": String(open), "aria-controls": open ? bodyId : null }, ...rowContent(q)),
      h("span", { class: "builder-tools" },
        toolButton("q-up", qi, "↑", "Flytt spørsmålet opp", { disabled: qi === 0 }),
        toolButton("q-down", qi, "↓", "Flytt spørsmålet ned", { disabled: qi === length - 1 }))),
    open ? questionBody(q, path, bodyId, qi, length) : null);
}

type TextKey = "value" | "question" | "answer" | "youtube" | "start" | "end";

function questionBody(q: FormQuestion, path: string, id: string, qi: number, length: number): HTMLElement {
  const field = (label: string, key: TextKey, attrs: Attrs = {}, tag: "input" | "textarea" = "input"): HTMLElement =>
    h("label", { class: `builder-field builder-field-${key}` },
      h("span", { text: label }),
      h(tag, { type: tag === "input" ? "text" : null, autocomplete: tag === "input" ? "off" : null,
        "data-path": `${path}.${key}`, value: q[key], ...attrs }));
  const maxMb = page.maxAudioMb;
  const music = h("fieldset", { class: "builder-music" },
    h("legend", { text: "♪ Musikk" }),
    h("div", { class: "choices" }, ...choice(pickerId(path, "source"), [
      { value: "", text: "Ingen" }, { value: "youtube", text: "YouTube" }, { value: "audio", text: "Lydfil" },
    ], q.source, { "data-path": `${path}.source` })),
    field("YouTube-lenke eller video-ID", "youtube", { placeholder: "https://www.youtube.com/watch?v=…" }),
    h("div", { class: "builder-field builder-field-audio" },
      h("label", { for: pickerId(path, "audio") }, h("span", { text: "Lydfil" })),
      filePicker("audio", path, "audio", q.audio, "Søk, f.eks. take on me")),
    h("div", { class: "builder-row builder-upload" },
      h("button", { type: "button", class: "tool", "data-action": "upload", text: "📁 Last opp lydfil" }),
      h("input", { type: "file", class: "builder-upload-input", hidden: true, accept: "audio/*,.mp3,.m4a,.mp4,.aac,.wav" })),
    h("p", { class: "muted builder-upload-status", "aria-live": "polite", hidden: true }),
    h("p", { class: "muted builder-audio-help",
      text: `Velg en fil på serveren, eller last opp en ny: MP3, M4A/MP4 (AAC), AAC eller WAV, maks ${maxMb} MB.` }),
    h("div", { class: "builder-row builder-clip" },
      field("Start", "start", { placeholder: "0:00" }),
      field("Slutt", "end", { placeholder: "slutten" }),
      h("button", { type: "button", class: "tool builder-test", "data-action": "test", text: "▶ Test" })),
    h("p", { class: "muted builder-preview", "aria-live": "polite", hidden: true }));
  showMusicFields(music, q.source);
  return h("div", { class: "builder-q-body", id },
    h("div", { class: "builder-q-main" },
      field("Poeng", "value", { type: "number", min: 1, step: 1, inputmode: "numeric", class: "builder-value" }),
      field("Spørsmål (hintet som vises)", "question", { rows: 2, maxlength: 1000 }, "textarea"),
      field("Svar", "answer", { maxlength: 1000 })),
    h("details", { class: "builder-pictures disclosure", open: hasPicture(q) },
      h("summary", { text: "🖼️ Bilder" }), ...pictureFields(path, q)),
    music,
    h("div", { class: "builder-row builder-q-actions" },
      h("button", { type: "button", class: "tool", "data-action": "q-dup", "data-index": qi,
        disabled: length >= MAX_QUESTIONS, text: "⧉ Lag en kopi" }),
      h("button", { type: "button", class: "tool", "data-action": "q-open", "data-index": qi, text: "Lukk" }),
      h("button", { type: "button", class: "tool bad builder-q-delete", "data-action": "q-delete", "data-index": qi,
        text: "Slett spørsmålet" })));
}

// Keep the row, the list of categories and the progress in step with what is typed.
export function refreshSummaries(el: HTMLElement): void {
  const question = el.closest<HTMLElement>(".builder-question");
  const row = question?.querySelector(".builder-q-row");
  const q = question && questionAt(editing().quiz, question.dataset.loc ?? "");
  if (row && q) row.replaceChildren(...rowContent(q).filter((c): c is Node => c instanceof Node));
  const path = el.dataset.path ?? "";
  if (path.startsWith("categories.")) renderNav();
  if (path === "players") renderSettings();
  renderProgress();
}

export function showMusicFields(music: HTMLElement, kind: MusicSource): void {
  must(".builder-field-youtube", music).hidden = kind !== "youtube";
  must(".builder-field-audio", music).hidden = kind !== "audio";
  must(".builder-audio-help", music).hidden = kind !== "audio";
  must(".builder-upload", music).hidden = kind !== "audio";
  if (kind !== "audio") must(".builder-upload-status", music).hidden = true;
  must(".builder-clip", music).hidden = !kind;
}

export function showCategory(ci: number, q: number | null = null): void {
  state.activeCat = ci;
  state.openQ = q;
  history.replaceState(null, "", draftHref(editing().id, ci));
  renderEditor();
}

// Say what was just done, with a way to undo it.
export function announce(message: string): void {
  const el = inEditor(".builder-announce");
  el.replaceChildren();
  if (!message) return;
  el.append(message);
  if (state.undoStack.length && !message.startsWith("Angret")) {
    el.append(" ", h("button", { type: "button", class: "tool", "data-action": "undo", text: "Angre" }));
  }
}

// The first of these that is in the editor and can take the focus.
export function focusFirst(...selectors: string[]): HTMLElement | null {
  for (const selector of selectors) {
    const el = selector ? page.editor.querySelector<HTMLElement>(selector) : null;
    if (el && !el.matches(":disabled") && el.offsetParent !== null) {
      el.focus({ preventScroll: true });
      el.scrollIntoView({ block: "nearest" });
      return el;
    }
  }
  return null;
}

// --- problems ------------------------------------------------------------------------
// From the check before saving, or from the server. Each is listed with where it is; the
// field (or, for a closed question, its row, and for another category, its place in the list)
// is outlined, and a tap on the problem opens and focuses the field.

export function clearProblems(): void {
  state.problems = [];
  renderProblemList();
  unmark();
}

function unmark(): void {
  page.editor.querySelectorAll(".invalid").forEach((el) => {
    el.classList.remove("invalid");
    el.removeAttribute("aria-invalid");
  });
}

// ["categories", 0, "questions", 1, "answer"] -> the answer input; for a problem with a
// whole question or category (e.g. "'end' must be after 'start'"), its box.
function fieldFor(where: Location): HTMLElement | null {
  for (let n = where.length; n > 0; n--) {
    const key = where.slice(0, n).join(".");
    const el = page.editor.querySelector<HTMLElement>(`[data-path="${key}"], [data-loc="${key}"]`);
    if (el) return el;
  }
  return null;
}

function markProblems(): void {
  unmark();
  for (const { location } of state.problems) {
    if (location[0] === "categories" && location[1] !== state.activeCat && location.length > 1) continue;
    const el = fieldFor(location);
    if (!el) continue;
    el.classList.add("invalid");
    el.setAttribute("aria-invalid", "true");
    el.closest("details")?.setAttribute("open", "");
  }
  renderProblemList();
}

export function renderProblemList(): void {
  const box = inEditor(".builder-problems");
  must("ul", box).replaceChildren(...state.problems.map((problem) => {
    const place = problem.local && state.current ? placeOf(state.current.quiz, problem.location) : "";
    const link = h("a", { href: "#", class: "gold", text: place ? `${place}: ${problem.message}` : problem.message });
    link.addEventListener("click", (e) => {
      e.preventDefault();
      reveal(problem.location);
    });
    return h("li", {}, link);
  }));
  box.hidden = !state.problems.length;
  if (state.current) renderProgress();
}

// Open what holds the field (its category, its question, the settings), then focus it.
export function reveal(location: Location): void {
  const [kind, ci, , qi] = location;
  if (kind === "categories" && typeof ci === "number") {
    state.activeCat = ci;
    state.openQ = typeof qi === "number" ? qi : null;
    history.replaceState(null, "", draftHref(editing().id, ci));
    renderEditor();
  }
  if (kind === "players") inEditor<HTMLDetailsElement>(".builder-settings").open = true;
  const el = fieldFor(location);
  if (!el) return;
  el.closest("details")?.setAttribute("open", "");
  el.scrollIntoView({ block: "center" });
  (el.matches("input, textarea") ? el : el.querySelector<HTMLElement>("input, textarea, button"))
    ?.focus({ preventScroll: true });
}

export function showProblems(list: { message: string; location?: Location; local?: boolean }[]): void {
  state.problems = list.map((p) => ({ message: p.message, location: p.location ?? [], local: Boolean(p.local) }));
  renderNav();
  markProblems();
  const box = inEditor(".builder-problems");
  box.scrollIntoView({ block: "nearest" });
  box.focus({ preventScroll: true });
}
