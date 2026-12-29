// Spørsmålsbanken: every question in the stored quizzes (GET /api/questions), searched as you type. Opened with 🔍 in a
// row with nothing in it, which the chosen question fills: its text, answer, pictures and music, with the row's own
// points. It is a copy, like the whole categories from "Hent kategori" (importer.ts), and can be undone.
//
// The search field is a combobox (as in picker.ts): it keeps the focus, ↓/↑ move through the list, and Enter or a tap picks.

import { remember } from "./actions";
import { choice, getJson, h, must, targetOf } from "./dom";
import { mediaUrl } from "./files";
import { fromQuestion, hasPicture, hasPlace, isBlank, MAX_QUESTIONS } from "./form";
import { finishImport, inDraft, markFresh, noteImport, sameText } from "./importer";
import { editing, page } from "./page";
import { MAX_OPTIONS } from "./picker";
import { categoryName, focusFirst } from "./render";
import { folded, listing } from "./text";
import type { BankQuestion, FormQuestion } from "./types";

interface Entry {
  q: FormQuestion;
  from: BankQuestion["quiz"];
  place: string; // "Kilde · Sport · 200 poeng"
  also: string[]; // the titles of other quizzes with the same question
  asked: string; // what is searched, folded
  answered: string;
  about: string;
}

let bank: Entry[] | null = null; // once fetched; fetched again each time the popup opens
let shown: Entry[] = []; // the options in the list
let active = -1; // the one Enter picks
// With, without, or both ("") of each. Kept while the page is open, so row after row can be filled with e.g. music.
const filters = { music: "", picture: "" };
let target = { ci: 0, qi: 0, value: "" }; // the row to fill

const el = <T extends Element = HTMLElement>(selector: string): T => must<T>(selector, page.bankDialog);
const search = (): HTMLInputElement => el<HTMLInputElement>(".builder-bank-search input");
const setNote = (text: string): void => {
  el(".builder-bank-note").textContent = text;
};

// The same question in several quizzes (a copied quiz, or one fetched from here) is listed once.
function entries(questions: BankQuestion[]): Entry[] {
  const found = new Map<string, Entry>();
  for (const { quiz, category, final, question } of questions) {
    const q = fromQuestion(question);
    const key = JSON.stringify({ ...q, value: "" });
    const same = found.get(key);
    if (same) {
      if (quiz.title !== same.from.title && !same.also.includes(quiz.title)) same.also.push(quiz.title);
      same.about += ` ${folded(`${quiz.title} ${category}`).text}`;
      continue;
    }
    found.set(key, {
      q, from: quiz, also: [],
      place: [quiz.title, category, final ? "finale" : `${q.value} poeng`].join(" · "),
      asked: folded(q.question).text, answered: folded(q.answer).text, about: folded(`${quiz.title} ${category}`).text,
    });
  }
  return [...found.values()];
}

const allowed = (filter: string, has: boolean): boolean => !filter || (filter === "with") === has;
const passes = ({ q }: Entry): boolean => allowed(filters.music, Boolean(q.source)) && allowed(filters.picture, hasPicture(q));

// Every word must be somewhere; those with all of them in the question come first, then in the answer too.
function find(words: string[]): Entry[] {
  const rank = (e: Entry): number => {
    const texts = [e.asked, `${e.asked}\n${e.answered}`, `${e.asked}\n${e.answered}\n${e.about}`];
    return texts.findIndex((text) => words.every((word) => text.includes(word)));
  };
  return (bank ?? []).filter(passes).map((e) => ({ e, rank: rank(e) })).filter((m) => m.rank >= 0)
    .sort((a, b) => a.rank - b.rank).map((m) => m.e);
}

// What is typed, as the folded words to look for.
export const wordsOf = (query: string): string[] => folded(query).text.split(/\s+/).filter(Boolean);

// The text with the words searched for marked.
export function marked(value: string, words: string[]): (Node | string)[] {
  const { text, from, chars } = folded(value);
  const hit = new Set<number>();
  for (const word of words) {
    for (let at = text.indexOf(word); at >= 0; at = text.indexOf(word, at + word.length)) {
      from.slice(at, at + word.length).forEach((i) => hit.add(i));
    }
  }
  const out: (Node | string)[] = [];
  for (let i = 0; i < chars.length;) {
    const start = i;
    const on = hit.has(i);
    while (i < chars.length && hit.has(i) === on) i++;
    const part = chars.slice(start, i).join("");
    out.push(on ? h("mark", { text: part }) : part);
  }
  return out;
}

function optionEl(entry: Entry, i: number, words: string[], have: Map<string, string>): HTMLElement {
  const { q, place, also } = entry;
  const dup = have.get(sameText(q));
  const media = [q.image || q.answer_image ? "🖼 Bilde" : "",
    q.source === "youtube" ? "♪ YouTube" : q.source === "audio" ? "♪ Lydfil" : "", hasPlace(q) ? "📍 Kart" : ""].filter(Boolean).join(" · ");
  const picture = q.image || q.answer_image;
  const img = picture ? h("img", { src: mediaUrl(page.urls.image, picture), alt: "", loading: "lazy" }) : null;
  if (img) img.onerror = () => { img.hidden = true; };
  return h("li", { id: `builder-bank-${i}`, role: "option", class: "builder-combo-option builder-bank-option",
    "aria-selected": "false", "data-i": i },
  h("div", { class: "builder-combo-text" },
    h("span", { class: "builder-combo-name builder-bank-question" }, ...marked(q.question, words)),
    h("span", { class: "builder-combo-name" }, "Svar: ", ...marked(q.answer, words)),
    h("span", { class: "muted", text: `${place}${also.length ? ` · også i ${listing(also.map((t) => `«${t}»`))}` : ""}` }),
    media ? h("span", { class: "builder-bank-media", text: media }) : null,
    dup ? h("span", { class: "builder-import-dup", text: `Finnes allerede i «${dup}»` }) : null),
  img);
}

function setActive(i: number): void {
  active = i;
  const options = el(".builder-bank-list").querySelectorAll<HTMLElement>('[role="option"]');
  options.forEach((o, at) => o.setAttribute("aria-selected", String(at === i)));
  const option = options[i];
  if (option) {
    search().setAttribute("aria-activedescendant", option.id);
    option.scrollIntoView({ block: "nearest" });
  } else search().removeAttribute("aria-activedescendant");
}

function renderBank(): void {
  if (!bank) return;
  const words = wordsOf(search().value);
  const found = find(words);
  const filtered = Boolean(filters.music || filters.picture);
  shown = found.slice(0, MAX_OPTIONS);
  const have = inDraft();
  el(".builder-bank-list").replaceChildren(...shown.map((e, i) => optionEl(e, i, words, have)));
  el(".builder-dialog-body").scrollTop = 0;
  setNote(!bank.length ? "Ingen spørsmål er lagret ennå. Når du lagrer en kviss, finner du spørsmålene igjen her."
    : !found.length ? filtered ? "Ingen treff. Prøv andre ord, eller velg Alle for musikk og bilde."
      : "Ingen treff. Prøv færre eller andre ord."
      : found.length > shown.length ? `Viser ${shown.length} av ${found.length}. Skriv mer for å finne resten.`
        : words.length || filtered ? `${found.length} treff` : "");
  setActive(words.length && shown.length ? 0 : -1); // Enter takes the best match, but nothing before a search
}

export function openBank(ci: number, qi: number): void {
  const cat = editing().quiz.categories[ci];
  const row = page.editor.querySelector<HTMLElement>(`.builder-question[data-qi="${qi}"]`);
  if (!cat || !row) return;
  target = { ci, qi, value: must<HTMLInputElement>(".builder-q-value", row).value.trim() };
  el(".builder-bank-about").textContent = `Til ${categoryName(cat, ci)}${target.value ? ` · ${target.value} poeng` : ""}`;
  search().value = "";
  bank = null;
  shown = [];
  el(".builder-bank-list").replaceChildren();
  setActive(-1);
  setNote("Henter spørsmål …");
  page.bankDialog.showModal();
  search().focus();
  getJson<BankQuestion[]>(page.urls.questions).then((questions) => {
    if (!page.bankDialog.open) return;
    bank = entries(questions);
    renderBank();
  }, () => setNote("Fikk ikke hentet spørsmålene. Lukk og prøv igjen."));
}

export function closeBank(): void {
  if (page.bankDialog.open) page.bankDialog.close();
}

function choose(entry: Entry | undefined): void {
  const { ci, qi, value } = target;
  const questions = editing().quiz.categories[ci]?.questions;
  const there = questions?.[qi];
  // qi is the row's question, or one past the last for the empty row at the end.
  if (!entry || !questions || qi > questions.length || qi >= MAX_QUESTIONS || (there && !isBlank(there))) return;
  const name = entry.q.question.trim();
  const said = `«${name.slice(0, 40)}${name.length > 40 ? "…" : ""}»`;
  remember(`hentet ${said}`);
  questions[qi] = { ...entry.q, value: value || entry.q.value };
  noteImport(entry.from, "1 spørsmål");
  finishImport(page.bankDialog, `Hentet ${said} fra «${entry.from.title}».`,
    [`[data-path="categories.${ci}.questions.${qi}.question"]`]);
  markFresh(qi, qi + 1);
}

export function setupBank(): void {
  const dialog = page.bankDialog;
  dialog.addEventListener("click", (e) => {
    const at = targetOf(e);
    if (at === dialog || at?.closest('[data-bank="close"]')) { // the backdrop, or ✕
      dialog.close();
      return;
    }
    const option = at?.closest<HTMLElement>(".builder-bank-option");
    if (option) choose(shown[Number(option.dataset.i)]);
  });
  for (const key of ["music", "picture"] as const) {
    const group = el(`[data-filter="${key}"]`);
    group.append(...choice(`builder-bank-${key}`, [
      { value: "", text: "Alle" }, { value: "with", text: "Med" }, { value: "without", text: "Uten" },
    ], ""));
    group.addEventListener("change", (e) => {
      if (!(e.target instanceof HTMLInputElement)) return;
      filters[key] = e.target.value;
      renderBank();
    });
  }
  search().addEventListener("input", renderBank);
  search().addEventListener("keydown", (e) => {
    if (e.isComposing) return;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (!shown.length) return;
      const step = e.key === "ArrowDown" ? 1 : -1;
      setActive(active < 0 ? (step > 0 ? 0 : shown.length - 1) : (active + step + shown.length) % shown.length);
    } else if (e.key === "Enter") {
      e.preventDefault();
      choose(shown[active]);
    }
  });
  dialog.addEventListener("close", () => {
    // Back to the row that opened it, unless a question was chosen, which moved the focus there.
    if (!page.editor.contains(document.activeElement)) focusFirst(`[data-action="q-bank"][data-index="${target.qi}"]`);
  });
}
