// Drawing the editor: the category shown, with its questions as rows of fields, the list of categories beside it,
// the final, the progress, and the problems from the last save.

import { isDone, musicMissing, placeMissing, placeOf } from "./check";
import { stopClip } from "./clip";
import { draftHref } from "./drafts";
import { h, isField, must, type Attrs } from "./dom";
import { mediaUrl } from "./files";
import { blankQuestion, getPath, hasPicture, hasPlace, isBlank, MAX_CATEGORIES, MAX_QUESTIONS } from "./form";
import { closePart, openPart, partButton, type PartKey } from "./part";
import { pictureFields } from "./pictures";
import { editing, inEditor, page, state, type View } from "./page";
import { count, when } from "./text";
import type { FormCategory, FormFinal, FormQuestion, Location, Pictures } from "./types";

export function show(name: keyof typeof page.views): void {
  stopClip();
  closePart();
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
  renderReplaces();
  renderCategories();
  announce("");
  setStatus(draft.updated ? `Utkast lagret ${when(draft.updated)}` : "");
}

export function renderFinal(): void {
  const form = editing().quiz;
  const final = inEditor<HTMLFieldSetElement>(".builder-final");
  inEditor(".builder-final-pictures").replaceChildren(
    h("div", { class: "builder-part", "data-loc": "final" }, ...pictureFields("final", form.final)));
  final.hidden = !form.finalOn;
  final.disabled = !form.finalOn;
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
    replaces.append(`Erstatter «${draft.originTitle || draft.origin}» når du lagrer. `
      + "Spill som allerede er startet, beholder sin egen kopi.");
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
  closePart();
  const cats = editing().quiz.categories;
  state.activeCat = Math.min(Math.max(0, state.activeCat), Math.max(0, cats.length - 1));
  const cat = cats[state.activeCat];
  page.editor.querySelectorAll<HTMLElement>("[data-view]").forEach((el) => { el.hidden = el.dataset.view !== state.view; });
  renderNav();
  inEditor(".builder-categories").replaceChildren(cat ? categoryEl(cat, state.activeCat)
    : h("div", { class: "builder-empty" },
      h("p", { class: "muted", text: "Ingen kategorier ennå. Lag en ny, eller hent en du har brukt før." }),
      h("p", {}, h("button", { type: "button", class: "tool", "data-action": "import", text: "📥 Hent kategori" }))));
  markProblems();
  renderProgress();
}

export const categoryName = (cat: FormCategory, ci: number): string => cat.name.trim() || `Kategori ${ci + 1}`;

export function renderNav(): void {
  const cats = editing().quiz.categories;
  const summary = (cat: FormCategory): string => {
    const done = cat.questions.filter(isDone).length;
    return [`${done}/${cat.questions.length}`, cat.questions.some((q) => q.source) ? "♪" : null,
      cat.questions.some(hasPicture) ? "🖼" : null, cat.questions.some(hasPlace) ? "📍" : null].filter(Boolean).join(" · ");
  };
  const shown = state.view === "cat" ? state.activeCat : -1;
  const flagged = new Set(state.problems.filter((p) => p.location[0] === "categories").map((p) => p.location[1]));
  const list = inEditor(".builder-cat-list");
  list.replaceChildren(...cats.map((cat, ci) => h("li", {},
    h("button", { type: "button", class: `builder-cat-pick${flagged.has(ci) ? " has-problem" : ""}`, "data-action": "cat-show",
      "data-index": ci, "aria-current": ci === shown ? "true" : null },
    h("span", { class: "builder-cat-pick-name", text: categoryName(cat, ci) }),
    h("span", { class: "muted", text: summary(cat) }),
    flagged.has(ci) ? h("span", { class: "visually-hidden", text: " (har feil)" }) : null))));
  const final = inEditor('[data-action="final-show"]');
  final.classList.toggle("has-problem", state.problems.some((p) => p.location[0] === "final"));
  if (state.view === "final") final.setAttribute("aria-current", "true"); else final.removeAttribute("aria-current");
  inEditor(".builder-final-state").textContent = editing().quiz.finalOn ? "På" : "Av";
  // On a phone the list is a row that scrolls sideways: go to what was just picked, and otherwise stay put.
  const navCat = `${editing().id}/${shown}/${cats.length}`;
  if (state.navCat !== navCat) {
    state.navCat = navCat;
    const nav = inEditor(".builder-nav");
    const chip = nav.querySelector<HTMLElement>("[aria-current]");
    if (chip && nav.scrollWidth > nav.clientWidth) {
      nav.scrollLeft += chip.getBoundingClientRect().left - nav.getBoundingClientRect().left
        - (nav.clientWidth - chip.offsetWidth) / 2;
    }
  }
  inEditor<HTMLButtonElement>('[data-action="cat-add"]').disabled = cats.length >= MAX_CATEGORIES;
}

export function renderProgress(): void {
  const questions = editing().quiz.categories.flatMap((c) => c.questions);
  const done = questions.filter(isDone).length;
  inEditor(".builder-progress").textContent = questions.length
    ? `${done} av ${count(questions.length, "spørsmål", "spørsmål")} utfylt` : "Ingen spørsmål ennå";
  const link = inEditor(".builder-problems-link");
  const n = state.problems.length;
  link.hidden = !n;
  link.textContent = n === 1 ? "1 ting å rette" : `${n} ting å rette`;
}

function toolButton(action: string, index: number, text: string, label: string, attrs: Attrs = {}): HTMLButtonElement {
  return h("button", { type: "button", class: "tool", "data-action": action, "data-index": index,
    "aria-label": label, title: label, text, ...attrs });
}

const moreMenu = (label: string, cls: string, ...items: HTMLElement[]): HTMLElement =>
  h("details", { class: `builder-more ${cls}` },
    h("summary", { class: "tool", "aria-label": label, title: label, text: "⋯" }),
    h("div", { class: "builder-more-menu" }, ...items));

function categoryEl(cat: FormCategory, ci: number): HTMLElement {
  const path = `categories.${ci}`;
  const n = editing().quiz.categories.length;
  const item = (action: string, text: string, attrs: Attrs = {}): HTMLButtonElement =>
    h("button", { type: "button", class: "tool", "data-action": action, "data-index": ci, text, ...attrs });
  const up = { disabled: ci === 0 };
  const down = { disabled: ci === n - 1 };
  const full = { disabled: n >= MAX_CATEGORIES };
  const rows = cat.questions.map((q, qi) => questionEl(q, ci, qi, cat.questions.length));
  return h("fieldset", { class: "builder-category", "data-loc": path, "data-ci": ci, "aria-label": `Kategori ${ci + 1} av ${n}` },
    h("div", { class: "builder-cat-head" },
      h("input", { type: "text", class: "builder-cat-name", maxlength: 100, autocomplete: "off", placeholder: "Navn på kategorien",
        "aria-label": "Navn på kategorien", "data-path": `${path}.name`, value: cat.name }),
      // The same choices twice: as buttons where there is room, and in a menu on a phone.
      h("div", { class: "builder-cat-tools builder-wide" },
        toolButton("cat-up", ci, "↑", "Flytt kategorien opp", up),
        toolButton("cat-down", ci, "↓", "Flytt kategorien ned", down),
        item("cat-dup", "Lag en kopi", full),
        item("cat-delete", "Slett kategorien", { class: "tool bad" })),
      moreMenu("Flytt, kopier eller slett kategorien", "builder-narrow",
        item("cat-up", "↑ Flytt opp", up), item("cat-down", "↓ Flytt ned", down), item("cat-dup", "Lag en kopi", full),
        item("cat-delete", "Slett kategorien", { class: "tool bad" }))),
    h("div", { class: "builder-q-labels", "aria-hidden": "true" },
      h("span", { text: "Poeng" }), h("span", { text: "Spørsmål (hintet) og bilde" }), h("span", { text: "Svar og bilde" }),
      h("span", { text: "Musikk og kart" })),
    h("ol", { class: "builder-questions" }, ...rows, ghostEl(cat, ci)),
    h("p", { class: "muted builder-hint" },
      cat.questions.length >= MAX_QUESTIONS ? `Kategorien er full (maks ${MAX_QUESTIONS} spørsmål).`
        : "Enter går til neste felt. Shift + Enter gir ny linje i spørsmålet. 🔍 henter et spørsmål du har brukt før."));
}

// The empty row at the end: a question from the moment something is written in it (see addFromGhost).
function ghostEl(cat: FormCategory, ci: number): HTMLElement | null {
  const n = cat.questions.length;
  if (n >= MAX_QUESTIONS) return null;
  const last = Number(cat.questions.at(-1)?.value);
  const q = blankQuestion(Number.isInteger(last) && last > 0 ? last + 100 : 100);
  const el = questionEl(q, ci, n, n + 1);
  el.classList.add("ghost");
  must<HTMLTextAreaElement>(".builder-q-question", el).placeholder = "Skriv et nytt spørsmål her";
  must<HTMLTextAreaElement>(".builder-q-answer", el).placeholder = "Svar";
  return el;
}

// Something was written in the empty row: make it a question, without drawing it again (the author is typing in it),
// and put a new empty row under it.
export function addFromGhost(row: HTMLElement): void {
  const ci = state.activeCat;
  const cat = editing().quiz.categories[ci];
  if (!cat) return;
  cat.questions.push(blankQuestion(Number(must<HTMLInputElement>(".builder-q-value", row).value) || undefined));
  row.classList.remove("ghost");
  must<HTMLTextAreaElement>(".builder-q-question", row).placeholder = "Mangler spørsmål";
  must<HTMLTextAreaElement>(".builder-q-answer", row).placeholder = "Mangler svar";
  const above = row.previousElementSibling?.querySelector<HTMLButtonElement>('[data-action="q-down"]');
  if (above) above.disabled = false;
  const next = ghostEl(cat, ci);
  if (next) row.after(next);
  else {
    inEditor(".builder-hint").textContent = `Kategorien er full (maks ${MAX_QUESTIONS} spørsmål).`;
    page.editor.querySelectorAll<HTMLButtonElement>('[data-action="q-dup"]').forEach((b) => { b.disabled = true; });
  }
}

function questionEl(q: FormQuestion, ci: number, qi: number, length: number): HTMLElement {
  const path = `categories.${ci}.questions.${qi}`;
  const item = (action: string, text: string, attrs: Attrs = {}): HTMLButtonElement =>
    h("button", { type: "button", class: "tool", "data-action": action, "data-index": qi, text, ...attrs });
  const el = h("li", { class: "builder-question", "data-loc": path, "data-qi": qi },
    h("input", { type: "number", class: "builder-q-value", min: 1, step: 1, inputmode: "numeric", placeholder: "–",
      "aria-label": `Poeng, rad ${qi + 1}`, "data-path": `${path}.value`, value: q.value }),
    h("div", { class: "builder-q-ask" },
      h("textarea", { class: "builder-q-question", rows: 2, maxlength: 1000, placeholder: "Mangler spørsmål",
        "aria-label": `Spørsmål, rad ${qi + 1}`, "data-path": `${path}.question`, value: q.question }),
      toolButton("q-bank", qi, "🔍", `Hent fra spørsmålsbanken til rad ${qi + 1}`, { class: "tool builder-q-bank" })),
    h("button", { type: "button", class: "builder-q-picture", "data-action": "q-image", "data-index": qi, "data-part": `${path}.image` }),
    h("textarea", { class: "builder-q-answer", rows: 1, maxlength: 1000, placeholder: "Mangler svar",
      "aria-label": `Svar, rad ${qi + 1}`, "data-path": `${path}.answer`, value: q.answer }),
    h("button", { type: "button", class: "builder-q-picture builder-q-picture-answer", "data-action": "q-answer-image",
      "data-index": qi, "data-part": `${path}.answer_image` }),
    h("div", { class: "builder-q-extras" },
      item("q-music", "", { class: "tool builder-q-music", "data-part": `${path}.music` }),
      item("q-place", "", { class: "tool builder-q-music builder-q-place", "data-part": `${path}.place` })),
    moreMenu(`Flytt eller kopier spørsmålet i rad ${qi + 1}`, "builder-q-more",
      item("q-up", "↑ Flytt opp", { disabled: qi === 0 }),
      item("q-down", "↓ Flytt ned", { disabled: qi === length - 1 }),
      item("q-dup", "Lag en kopi", { disabled: length >= MAX_QUESTIONS })),
    item("q-delete", "Slett", { class: "tool bad builder-q-delete", "aria-label": `Slett spørsmålet i rad ${qi + 1}` }));
  showBlank(el, q);
  showMedia(el, q);
  return el;
}

// Only a row with nothing in it offers the question bank: a fetched question never replaces a written one.
const showBlank = (row: HTMLElement, q: FormQuestion): void => { row.classList.toggle("unfilled", isBlank(q)); };

// The row's buttons for the pictures and the music, which say what is there.
function showMedia(row: HTMLElement, q: FormQuestion): void {
  const picture = (key: keyof Pictures, of: string): void => {
    const button = must(partButton(row.dataset.loc ?? "", key), row);
    const name = q[key].trim();
    button.classList.toggle("has-picture", Boolean(name));
    button.setAttribute("aria-label", name ? `Endre bildet med ${of}` : `＋ Bilde med ${of}`);
    if (!name) button.replaceChildren(h("span", { text: "＋" }), "Bilde");
    else {
      const img = h("img", { src: mediaUrl(page.urls.image, name), alt: "" });
      img.onerror = () => button.replaceChildren(h("span", { text: "⚠️" }), "Mangler");
      button.replaceChildren(img);
    }
  };
  picture("image", "spørsmålet");
  picture("answer_image", "svaret");
  const music = must(".builder-q-music", row);
  const lack = musicMissing(q);
  music.classList.toggle("has-music", Boolean(q.source));
  music.classList.toggle("lacks", Boolean(lack));
  music.textContent = !q.source ? "＋ Musikk" : lack ? `♪ Mangler ${lack}` : q.source === "youtube" ? "♪ YouTube" : "♪ Lydfil";
  const place = must(".builder-q-place", row);
  const lost = placeMissing(q);
  place.classList.toggle("has-music", hasPlace(q));
  place.classList.toggle("lacks", Boolean(lost));
  place.textContent = !hasPlace(q) ? "＋ Kart" : lost ? `📍 Mangler ${lost}` : "📍 Kart";
}

const MEDIA = ["image", "answer_image", "source", "youtube", "audio", "start", "end", "place", "radius", "area"];
// The button in the row that opens the popup with this field.
const partKey = (key: Location[number] | undefined): PartKey | null =>
  key === "image" || key === "answer_image" ? key
    : key === "place" || key === "radius" || key === "area" || key === "location" ? "place" // "location": as the server names it
    : MEDIA.includes(String(key)) ? "music" : null;

// The question's picture or music changed: its row, the list of categories, the progress, and the problems that were
// about it. keys: what changed.
export function refreshQuestion(part: FormQuestion | FormFinal, ...keys: string[]): void {
  const { categories, final } = editing().quiz;
  let path = part === final ? "final" : "";
  categories.forEach((cat, ci) => cat.questions.forEach((q, qi) => {
    if (q !== part) return;
    path = `categories.${ci}.questions.${qi}`;
    const row = page.editor.querySelector<HTMLElement>(`.builder-question[data-loc="${path}"]`);
    if (!row) return;
    showBlank(row, q);
    showMedia(row, q);
  }));
  fixed(...keys.map((key) => `${path}.${key}`));
  renderNav();
  renderProgress();
}

// Keep the row, the list of categories and the progress in step with what is typed.
export function refreshSummaries(path: string): void {
  const [kind, ci, , qi, key] = path.split(".");
  const q = kind === "categories" ? editing().quiz.categories[Number(ci)]?.questions[Number(qi)] : undefined;
  const row = q && page.editor.querySelector<HTMLElement>(`.builder-question[data-qi="${qi}"]`);
  if (row) {
    showBlank(row, q);
    if (MEDIA.includes(key ?? "")) showMedia(row, q);
  }
  if (kind === "categories" || kind === "finalOn") renderNav();
  renderProgress();
}

export function showView(view: View, ci = state.activeCat): void {
  state.view = view;
  state.activeCat = ci;
  history.replaceState(null, "", placeHref());
  renderEditor();
}

export const placeHref = (): string => draftHref(editing().id, state.view === "final" ? "finale" : state.activeCat);

// Say what was just done, with a way to undo it.
export function announce(message: string): void {
  const el = inEditor(".builder-announce");
  el.replaceChildren(); // empty, it takes no room
  if (!message) return;
  el.append(message);
  if (state.undoStack.length && !message.startsWith("Angret")) {
    el.append(" ", h("button", { type: "button", class: "tool", "data-action": "undo", text: "Angre" }));
  }
}

// The first of these that is in the editor and can take the focus.
export function focusFirst(...selectors: string[]): HTMLElement | null {
  for (const selector of selectors) {
    if (!selector) continue;
    for (const el of page.editor.querySelectorAll<HTMLElement>(selector)) {
      if (el.matches(":disabled") || !el.getClientRects().length) continue;
      el.focus({ preventScroll: true });
      el.scrollIntoView({ block: "nearest" });
      return el;
    }
  }
  return null;
}

// --- problems ------------------------------------------------------------------------
// From the check before saving, or from the server. Each is listed with where it is; the
// field (or, for a picture or music, the button in the row, and for another category, its place in
// the list) is outlined, and a tap on the problem goes to the field.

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
// whole question or category (e.g. "'end' must be after 'start'"), its box. A field in the popup is
// only there while it is open; otherwise the button that opens it stands for it.
function fieldFor(where: Location): HTMLElement | null {
  for (let n = where.length; n > 0; n--) {
    const key = where.slice(0, n).join(".");
    const el = page.editor.querySelector<HTMLElement>(`[data-path="${key}"], [data-loc="${key}"]`);
    if (el) return el;
    const part = partKey(where[n - 1]);
    if (part && where[0] === "categories") return page.editor.querySelector<HTMLElement>(partButton(where.slice(0, n - 1).join("."), part));
  }
  return null;
}

// These fields were changed: forget what the last save said about them, and about the question they are in as a whole.
export function fixed(...paths: string[]): void {
  const about = new Set(paths.flatMap((path) => [path, path.replace(/^(categories\.\d+\.questions\.\d+)\..*/, "$1")]));
  const left = state.problems.filter((p) => !about.has(p.location.join(".")));
  if (left.length === state.problems.length) return;
  state.problems = left;
  markProblems();
}

export function markProblems(): void {
  unmark();
  for (const { location } of state.problems) {
    if (location[0] === "categories" && location[1] !== state.activeCat && location.length > 1) continue; // in the list
    const el = fieldFor(location);
    if (!el) continue;
    el.classList.add("invalid");
    el.setAttribute("aria-invalid", "true");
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

// Show what holds the field (its category or the final, and the popup for music or a picture), then focus it.
export function reveal(location: Location): void {
  const [kind, ci, , qi, key] = location;
  if (kind === "categories" && typeof ci === "number") showView("cat", ci);
  if (kind === "final") showView("final");
  const part = partKey(key);
  if (part && kind === "categories" && typeof ci === "number" && typeof qi === "number") {
    openPart(ci, qi, part);
    markProblems();
  }
  const el = fieldFor(location);
  if (!el) return;
  el.scrollIntoView({ block: "center" });
  (el.matches("input, textarea") ? el : el.querySelector<HTMLElement>("input, textarea, button"))
    ?.focus({ preventScroll: true });
}

export function showProblems(list: { message: string; location?: Location; local?: boolean }[]): void {
  state.problems = list.map((p) => ({ message: p.message, location: p.location ?? [], local: Boolean(p.local) }));
  renderNav();
  markProblems();
  goToProblems();
}

export function goToProblems(): void {
  const box = inEditor(".builder-problems");
  box.scrollIntoView({ block: "center" });
  box.focus({ preventScroll: true });
}
