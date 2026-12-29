// "Hent kategori" copies a whole category from a stored quiz into the draft; single questions come from Spørsmålsbanken
// (bank.ts), and both are fetched from GET /api/questions. They are copies, so later edits in either quiz don't touch
// the other. Audio and pictures are copied as the file name, not the file. The copy can be undone like any other change.
//
// Also here: what the two have in common when something is copied into the draft.

import { remember } from "./actions";
import { changed } from "./autosave";
import { marked, wordsOf } from "./bank";
import { getJson, h, must, targetOf } from "./dom";
import { fromQuestion, hasPicture, hasPlace, MAX_CATEGORIES } from "./form";
import { editing, page, state } from "./page";
import { announce, categoryName, focusFirst, placeHref, renderCategories } from "./render";
import { count, folded, listing } from "./text";
import type { BankQuestion, FormCategory, FormQuestion } from "./types";

const MAX_SHOWN = 30;

interface Entry {
  cat: FormCategory;
  from: BankQuestion["quiz"];
  also: string[]; // the titles of other quizzes with the same category
}

let library: Entry[] | null = null; // the stored quizzes' categories; fetched again each time the popup opens
let shown: Entry[] = [];

const el = <T extends Element = HTMLElement>(selector: string): T => must<T>(selector, page.importDialog);
const setNote = (text: string): void => {
  el(".builder-import-note").textContent = text;
};
export const sameText = (q: FormQuestion): string => `${q.question.trim().toLowerCase()}\n${q.answer.trim().toLowerCase()}`;

// The questions put back together as categories. The same category in several quizzes (a copied quiz) is listed once.
function entries(questions: BankQuestion[]): Entry[] {
  const cats = new Map<string, Entry>();
  for (const { quiz, category, category_index: index, question } of questions) {
    if (index === null) continue; // the final
    const key = `${quiz.slug}/${index}`;
    const entry = cats.get(key) ?? { cat: { name: category, questions: [] }, from: quiz, also: [] };
    entry.cat.questions.push(fromQuestion(question));
    cats.set(key, entry);
  }
  const found = new Map<string, Entry>();
  for (const entry of cats.values()) {
    const key = JSON.stringify(entry.cat);
    const same = found.get(key);
    if (!same) found.set(key, entry);
    else if (entry.from.title !== same.from.title && !same.also.includes(entry.from.title)) same.also.push(entry.from.title);
  }
  return [...found.values()];
}

// Every word must be somewhere; categories with all of them in the name come first.
function find(words: string[]): Entry[] {
  const rank = ({ cat, from, also }: Entry): number => {
    const name = folded(cat.name).text;
    const all = folded([cat.name, from.title, ...also, ...cat.questions.flatMap((q) => [q.question, q.answer])].join("\n")).text;
    return [name, all].findIndex((text) => words.every((word) => text.includes(word)));
  };
  return (library ?? []).map((e) => ({ e, rank: rank(e) })).filter((m) => m.rank >= 0)
    .sort((a, b) => a.rank - b.rank).map((m) => m.e);
}

export function openImport(): void {
  library = null;
  shown = [];
  el<HTMLInputElement>(".builder-import-search").value = "";
  el(".builder-import-cats").replaceChildren();
  const limit = el(".builder-import-limit");
  limit.hidden = editing().quiz.categories.length < MAX_CATEGORIES;
  limit.textContent = `Kvissen har allerede ${MAX_CATEGORIES} kategorier, som er det meste. Slett en for å hente en ny.`;
  setNote("Henter kategorier …");
  page.importDialog.showModal();
  el(".builder-import-search").focus();
  getJson<BankQuestion[]>(page.urls.questions).then((questions) => {
    if (!page.importDialog.open) return;
    library = entries(questions);
    renderImport();
  }, () => setNote("Fikk ikke hentet kategoriene. Lukk og prøv igjen."));
}

export function closeImport(): void {
  if (page.importDialog.open) page.importDialog.close();
}

// Questions already in the draft, by their text, so copies of them can be pointed out.
export function inDraft(): Map<string, string> {
  const found = new Map<string, string>();
  editing().quiz.categories.forEach((cat, ci) => cat.questions.forEach((q) => {
    if (q.question.trim()) found.set(sameText(q), categoryName(cat, ci));
  }));
  return found;
}

function categoryEl({ cat, from, also }: Entry, i: number, words: string[], have: Map<string, string>): HTMLElement {
  const about = [from.title, count(cat.questions.length, "spørsmål", "spørsmål"),
    cat.questions.some((q) => q.source) ? "♪" : "", cat.questions.some(hasPicture) ? "🖼" : "",
    cat.questions.some(hasPlace) ? "📍" : "",
    also.length ? `også i ${listing(also.map((t) => `«${t}»`))}` : ""].filter(Boolean).join(" · ");
  return h("section", { class: "builder-import-cat" },
    h("div", { class: "builder-import-head" },
      h("div", {}, h("h3", {}, ...marked(cat.name, words)), h("p", { class: "muted", text: about })),
      h("button", { type: "button", class: "tool", "data-import": "add", "data-i": i,
        disabled: editing().quiz.categories.length >= MAX_CATEGORIES,
        "aria-label": `Legg til kategorien «${cat.name}» fra «${from.title}»`, text: "Legg til" })),
    h("ul", { class: "builder-import-list" }, ...cat.questions.map((q) => {
      const dup = have.get(sameText(q));
      return h("li", {}, h("span", { class: "builder-q-points", text: q.value }),
        h("span", {}, ...marked(q.question, words), q.source ? " ♪" : null, hasPicture(q) ? " 🖼" : null, hasPlace(q) ? " 📍" : null,
          dup ? h("span", { class: "builder-import-dup", text: `Finnes allerede i «${dup}»` }) : null));
    })));
}

function renderImport(): void {
  if (!library) return;
  const words = wordsOf(el<HTMLInputElement>(".builder-import-search").value);
  const found = find(words);
  shown = found.slice(0, MAX_SHOWN);
  const have = inDraft();
  const list = el(".builder-import-cats");
  list.replaceChildren(...shown.map((e, i) => categoryEl(e, i, words, have)));
  list.scrollTop = 0;
  setNote(!library.length ? "Ingen kviss er lagret ennå. Når du lagrer en, finner du kategoriene igjen her."
    : !found.length ? "Ingen treff. Prøv færre eller andre ord."
      : found.length > shown.length ? `Viser ${shown.length} av ${found.length}. Skriv mer for å finne resten.`
        : words.length ? `${found.length} treff` : "");
}

// The copied questions are marked for a moment, so it's clear where they went.
export function markFresh(from: number, to: number): void {
  for (let qi = from; qi < to; qi++) page.editor.querySelector(`.builder-question[data-qi="${qi}"]`)?.classList.add("fresh");
}

export function noteImport({ slug, title }: { slug: string; title: string }, what: string): void {
  const draft = editing();
  draft.imports = [...(draft.imports ?? []), { slug, title, what, at: new Date().toISOString() }].slice(-50);
}

// After a copy into the draft, also from the question bank (bank.ts).
export function finishImport(dialog: HTMLDialogElement, said: string, focus: string[]): void {
  dialog.close();
  history.replaceState(null, "", placeHref());
  renderCategories();
  changed();
  announce(said);
  focusFirst(...focus);
}

function addCategory(entry: Entry | undefined): void {
  const cats = editing().quiz.categories;
  if (!entry || cats.length >= MAX_CATEGORIES) return;
  const { from } = entry;
  const cat = structuredClone(entry.cat);
  remember(`kategori fra «${from.title}»`);
  cats.push(cat);
  state.activeCat = cats.length - 1;
  state.view = "cat";
  noteImport(from, cat.name);
  finishImport(page.importDialog, `La til kategorien «${cat.name || "uten navn"}» fra «${from.title}».`,
    [`[data-action="cat-show"][data-index="${state.activeCat}"]`]);
  markFresh(0, cat.questions.length);
}

export function setupImport(): void {
  const dialog = page.importDialog;
  dialog.addEventListener("click", (e) => {
    const button = targetOf(e)?.closest<HTMLElement>("[data-import]");
    if (e.target === dialog || button?.dataset.import === "close") dialog.close(); // the backdrop, or ✕
    else if (button?.dataset.import === "add") addCategory(shown[Number(button.dataset.i)]);
  });
  el(".builder-import-search").addEventListener("input", renderImport);

  dialog.addEventListener("close", () => {
    // Back to the button that opened it, unless the import moved the focus to the copies.
    if (!page.editor.contains(document.activeElement) || document.activeElement === document.body) {
      focusFirst('[data-action="import"]');
    }
  });
}
