// Copying from another quiz. "Hent fra annen kviss" lists the stored quizzes (GET /api/quizzes);
// picking one loads it (GET /api/quizzes/<slug>) and shows its categories and questions. A whole
// category, or the questions ticked, are copied into the draft: copies, so later edits in either
// quiz don't touch the other. Audio is copied as the file name and clip, not the file. The limits
// are checked first, and the copy can be undone like any other change.

import { remember } from "./actions";
import { changed } from "./autosave";
import { choice, getJson, h, must, targetOf } from "./dom";
import { fromQuiz, MAX_CATEGORIES, MAX_QUESTIONS, positive } from "./form";
import { editing, page, state } from "./page";
import { announce, categoryName, focusFirst, placeHref, renderCategories } from "./render";
import { count, folded } from "./text";
import type { Form, FormCategory, FormQuestion, QuizSummary, StoredQuiz } from "./types";

let library: QuizSummary[] | null = null; // the stored quizzes
let importFrom: { slug: string; title: string; form: Form } | null = null; // the quiz being looked at
let picked = new Map<string, string>(); // "ci.qi" -> the points to give the copy (text, as typed)

const el = <T extends Element = HTMLElement>(selector: string): T => must<T>(selector, page.importDialog);
const setNote = (text: string): void => {
  el(".builder-import-note").textContent = text;
};
export const sameText = (q: FormQuestion): string => `${q.question.trim().toLowerCase()}\n${q.answer.trim().toLowerCase()}`;

function looking(): { slug: string; title: string; form: Form } {
  if (!importFrom) throw new Error("kviss: no quiz is being imported from");
  return importFrom;
}

// "ci.qi" -> the question it names in the quiz being looked at
function pickedQuestion(key: string): FormQuestion | undefined {
  const [ci, qi] = key.split(".").map(Number);
  return looking().form.categories[ci ?? -1]?.questions[qi ?? -1];
}

export function openImport(): void {
  importFrom = null;
  picked = new Map();
  el<HTMLInputElement>(".builder-import-search").value = "";
  showImportPick();
  page.importDialog.showModal();
  el(".builder-import-search").focus();
  setNote("Henter lagrede kviss …");
  getJson<QuizSummary[]>(page.urls.quizzes).then((list) => {
    library = list;
    renderLibrary();
  }, () => setNote("Fikk ikke hentet de lagrede kvissene. Prøv igjen."));
}

function showImportPick(): void {
  el(".builder-import-pick").hidden = false;
  el(".builder-import-browse").hidden = true;
  el(".builder-import-foot").hidden = true;
}

function renderLibrary(): void {
  const query = folded(el<HTMLInputElement>(".builder-import-search").value.trim()).text;
  const shown = (library ?? []).filter((q) => !query || folded(q.title).text.includes(query));
  setNote(!library ? "" : !library.length ? "Ingen kviss er lagret ennå." : !shown.length ? "Ingen treff." : "");
  el(".builder-import-quizzes").replaceChildren(...shown.map((q) => h("li", {},
    h("button", { type: "button", class: "quiz-pick", "data-import": "quiz", "data-slug": q.slug },
      h("strong", { text: q.title }),
      h("span", { class: "muted", text: [count(q.categories, "kategori", "kategorier"), count(q.questions, "spørsmål", "spørsmål"),
        q.music ? `${q.music} med musikk` : null, state.current?.origin === q.slug ? "denne kvissen, slik den er lagret" : null]
        .filter(Boolean).join(" · ") })))));
}

function loadImport(slug: string): void {
  setNote("Henter kvissen …");
  getJson<StoredQuiz>(`${page.urls.quizzes}/${encodeURIComponent(slug)}`).then((quiz) => {
    importFrom = { slug, title: quiz.title, form: fromQuiz(quiz) };
    picked = new Map();
    setNote("");
    el(".builder-import-pick").hidden = true;
    el(".builder-import-browse").hidden = false;
    el(".builder-import-foot").hidden = false;
    el(".builder-import-title").textContent = quiz.title;
    el<HTMLInputElement>(".builder-import-filter").value = "";
    renderTargets(); // before renderImport, which checks what fits there
    renderImport();
    el('[data-import="back"]').focus();
  }, () => setNote("Fikk ikke hentet kvissen. Prøv igjen."));
}

// Questions already in the draft, by their text, so copies of them can be pointed out.
export function inDraft(): Map<string, string> {
  const found = new Map<string, string>();
  editing().quiz.categories.forEach((cat, ci) => cat.questions.forEach((q) => {
    if (q.question.trim()) found.set(sameText(q), categoryName(cat, ci));
  }));
  return found;
}

function renderImport(): void {
  const query = folded(el<HTMLInputElement>(".builder-import-filter").value.trim()).text;
  const have = inDraft();
  const full = editing().quiz.categories.length >= MAX_CATEGORIES;
  let shown = 0;
  const sections = looking().form.categories.map((cat, ci) => {
    const items = cat.questions.map((q, qi) => {
      const text = folded(`${q.question} ${q.answer}`).text;
      if (query && !text.includes(query) && !folded(cat.name).text.includes(query)) return null;
      shown++;
      const key = `${ci}.${qi}`;
      const id = `b-import-${ci}-${qi}`;
      const dup = have.get(sameText(q));
      const chosen = picked.has(key);
      return h("li", { class: `builder-import-q${chosen ? " chosen" : ""}` },
        h("input", { type: "checkbox", id, "data-key": key, checked: chosen }),
        h("label", { for: id, class: "builder-import-text" },
          h("span", { class: "builder-q-points", text: q.value }),
          h("span", {}, q.question, q.source ? h("span", { class: "builder-q-music", text: " ♪" }) : null),
          h("span", { class: "muted builder-import-answer", text: `Svar: ${q.answer}` }),
          dup ? h("span", { class: "builder-import-dup", text: `Finnes allerede i «${dup}»` }) : null),
        chosen ? h("label", { class: "builder-import-points" }, h("span", { class: "muted", text: "Poeng" }),
          h("input", { type: "number", min: 1, step: 1, inputmode: "numeric", "data-points": key,
            value: picked.get(key), "aria-label": `Poeng for kopien av «${q.question}»` })) : null);
    }).filter((item) => item !== null);
    if (!items.length) return null;
    return h("section", { class: "builder-import-cat" },
      h("div", { class: "builder-row" },
        h("h4", { text: cat.name || `Kategori ${ci + 1}` }),
        h("button", { type: "button", class: "tool", "data-import": "add-category", "data-ci": ci, disabled: full,
          title: full ? `Kvissen har allerede ${MAX_CATEGORIES} kategorier.` : null,
          text: `Legg til hele kategorien (${count(cat.questions.length, "spørsmål", "spørsmål")})` })),
      h("ul", { class: "builder-import-list" }, ...items));
  }).filter((section) => section !== null);
  el(".builder-import-cats").replaceChildren(...sections);
  el(".builder-import-count").textContent = query ? count(shown, "treff", "treff") : "";
  renderImportLimit();
}

function renderTargets(): void {
  const cats = editing().quiz.categories;
  el(".builder-import-target").replaceChildren(...choice("builder-import-target", [
    ...cats.map((cat, ci) => ({ value: ci, text: `${categoryName(cat, ci)} (${cat.questions.length}/${MAX_QUESTIONS})` })),
    { value: "new", text: "＋ Ny kategori", disabled: cats.length >= MAX_CATEGORIES },
  ], cats.length ? state.activeCat : "new"));
  el(".builder-import-target :checked").parentElement?.scrollIntoView({ block: "nearest", inline: "center" });
}

const importTarget = (): string => el<HTMLInputElement>(".builder-import-target :checked").value;

// Whether the ticked questions fit where they are going; the button says why not.
function renderImportLimit(): void {
  const cats = editing().quiz.categories;
  const button = el<HTMLButtonElement>('[data-import="add-selected"]');
  const target = importTarget();
  const n = picked.size;
  const room = target === "new" ? MAX_QUESTIONS : MAX_QUESTIONS - (cats[Number(target)]?.questions.length ?? 0);
  const badPoints = [...picked.values()].some((v) => !positive(v));
  let why = "";
  if (target === "new" && cats.length >= MAX_CATEGORIES) why = `Kvissen har allerede ${MAX_CATEGORIES} kategorier.`;
  else if (n > room) {
    why = room ? `Kategorien har plass til ${count(room, "spørsmål", "spørsmål")} til (maks ${MAX_QUESTIONS}).`
      : `Kategorien er full (maks ${MAX_QUESTIONS} spørsmål).`;
  } else if (badPoints) why = "Poeng må være et helt tall over 0.";
  button.textContent = n ? `Legg til ${count(n, "spørsmål", "spørsmål")}` : "Velg spørsmål å legge til";
  button.disabled = !n || Boolean(why);
  el(".builder-import-limit").textContent = why;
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

function addCategory(ci: number): void {
  const cats = editing().quiz.categories;
  const from = looking();
  const source = from.form.categories[ci];
  if (!source || cats.length >= MAX_CATEGORIES) return;
  const cat = structuredClone(source);
  remember(`kategori fra «${from.title}»`);
  cats.push(cat);
  state.activeCat = cats.length - 1;
  state.view = "cat";
  noteImport(from, cat.name);
  finishImport(page.importDialog, `La til kategorien «${cat.name || "uten navn"}» fra «${from.title}».`,
    [`[data-action="cat-show"][data-index="${state.activeCat}"]`]);
  markFresh(0, cat.questions.length);
}

function addSelected(): void {
  const cats = editing().quiz.categories;
  const from = looking();
  const target = importTarget();
  const order = (key: string): number[] => key.split(".").map(Number);
  const keys = [...picked.keys()].sort((a, b) => {
    const [ac = 0, aq = 0] = order(a);
    const [bc = 0, bq = 0] = order(b);
    return ac - bc || aq - bq;
  });
  const copies: FormQuestion[] = [];
  for (const key of keys) {
    const q = pickedQuestion(key);
    if (q) copies.push({ ...structuredClone(q), value: (picked.get(key) ?? "").trim() });
  }
  const sources = new Set(keys.map((k) => k.split(".")[0]));
  remember(`${count(copies.length, "spørsmål", "spørsmål")} fra «${from.title}»`);
  let cat: FormCategory | undefined;
  if (target === "new") {
    // Named after where they came from, when that was one category.
    const only = sources.size === 1 ? from.form.categories[Number([...sources][0])] : undefined;
    cat = { name: only?.name ?? "", questions: [] };
    cats.push(cat);
    state.activeCat = cats.length - 1;
  } else {
    state.activeCat = Number(target);
    cat = cats[state.activeCat];
  }
  if (!cat) return;
  const start = cat.questions.length;
  cat.questions.push(...copies);
  state.view = "cat";
  noteImport(from, `${copies.length} spørsmål`);
  finishImport(page.importDialog, `La til ${count(copies.length, "spørsmål", "spørsmål")} fra «${from.title}» i `
    + `«${categoryName(cat, state.activeCat)}».`, [`[data-path="categories.${state.activeCat}.questions.${start}.question"]`]);
  markFresh(start, cat.questions.length);
}

export function setupImport(): void {
  const dialog = page.importDialog;
  dialog.addEventListener("click", (e) => {
    if (e.target === dialog) { // the backdrop
      dialog.close();
      return;
    }
    const button = targetOf(e)?.closest<HTMLElement>("[data-import]");
    if (!button) return;
    const what = button.dataset.import;
    if (what === "close") dialog.close();
    else if (what === "back") {
      showImportPick();
      renderLibrary();
      el(".builder-import-search").focus();
    } else if (what === "quiz") loadImport(button.dataset.slug ?? "");
    else if (what === "add-category") addCategory(Number(button.dataset.ci));
    else if (what === "add-selected") addSelected();
  });

  dialog.addEventListener("input", (e) => {
    const input = e.target;
    if (!(input instanceof HTMLInputElement)) return;
    if (input.matches(".builder-import-search")) renderLibrary();
    else if (input.matches(".builder-import-filter")) renderImport();
    else if (input.dataset.points) {
      picked.set(input.dataset.points, input.value);
      renderImportLimit();
    }
  });

  dialog.addEventListener("change", (e) => {
    const input = e.target;
    if (!(input instanceof HTMLInputElement)) return;
    if (input.name === "builder-import-target") renderImportLimit();
    else if (input.dataset.key) {
      const key = input.dataset.key;
      const q = pickedQuestion(key);
      if (input.checked && q) picked.set(key, q.value);
      else picked.delete(key);
      renderImport();
      dialog.querySelector<HTMLElement>(`[data-key="${key}"]`)?.focus();
    }
  });

  dialog.addEventListener("close", () => {
    // Back to the button that opened it, unless the import moved the focus to the copies.
    if (!page.editor.contains(document.activeElement) || document.activeElement === document.body) {
      focusFirst('[data-action="import"]');
    }
  });
}
