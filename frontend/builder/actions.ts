// Editing: typing into the fields, the buttons that change the draft, and undo.

import { stopClip, stopClipOf, testClip } from "./clip";
import { cancelSave, changed, flushDraft, saveNow } from "./autosave";
import { sameSpot } from "./check";
import { h, isField, must, targetOf } from "./dom";
import { draftHref, dropDraft, drafts, nextRev } from "./drafts";
import { blankQuestion, blankCategory, fromQuiz, isSource, MAX_CATEGORIES, MAX_QUESTIONS, setPath, toQuiz, youtubeId } from "./form";
import { openBoard } from "./board";
import { openImport } from "./importer";
import { editing, inEditor, page, state } from "./page";
import {
  announce, fillEditor, focusFirst, renderCategories, renderEditor, renderFinal, refreshSummaries,
  renderProblemList, showCategory, showMusicFields,
} from "./render";
import { copyQuiz, renderDrafts } from "./start";
import type { FormQuestion } from "./types";

// --- undo -------------------------------------------------------------------------
// Moving, copying, adding and deleting can be undone, back to 20 steps, while the draft is
// open. Typing is left to the browser's own undo in each field.

const UNDO_STEPS = 20;

export function remember(label: string): void {
  state.undoStack.push({ quiz: structuredClone(editing().quiz), cat: state.activeCat, label });
  if (state.undoStack.length > UNDO_STEPS) state.undoStack.shift();
}

function undo(): void {
  const step = state.undoStack.pop();
  if (!step) return;
  editing().quiz = step.quiz;
  state.activeCat = step.cat;
  state.openQ = null;
  renderCategories();
  changed();
  announce(`Angret: ${step.label}`);
  focusFirst(`[data-action="cat-show"][data-index="${state.activeCat}"]`);
}

// --- the buttons --------------------------------------------------------------------
// Each action changes the form and says where the focus goes after the editor is drawn again,
// so a keyboard user stays on what they moved. false: nothing changed. view: only what is shown
// changed, not the draft.

interface Done {
  focus: string[];
  said?: string;
  view?: boolean;
}
type Action = (index: number, ci: number) => Done | false;

const hasText = (q: FormQuestion): boolean =>
  [q.question, q.answer, q.youtube, q.audio, q.image, q.answer_image].some((v) => v.trim());
const catName = (ci: number): string => {
  const name = editing().quiz.categories[ci]?.name.trim();
  return name || `Kategori ${ci + 1}`;
};
const qName = (q: FormQuestion): string => {
  const text = q.question.trim();
  return text ? `«${text.slice(0, 40)}${text.length > 40 ? "…" : ""}»` : "";
};
const qButton = (action: string, qi: number): string => `[data-action="${action}"][data-index="${qi}"]`;

function swap<T>(list: T[], i: number, j: number): void {
  const a = list[i];
  const b = list[j];
  if (a === undefined || b === undefined) return;
  list[i] = b;
  list[j] = a;
}

const questionsOf = (ci: number): FormQuestion[] => editing().quiz.categories[ci]?.questions ?? [];

function moveCategory(i: number, step: number): Done | false {
  const cats = editing().quiz.categories;
  const j = i + step;
  if (j < 0 || j >= cats.length) return false;
  remember(`flyttet «${catName(i)}»`);
  swap(cats, i, j);
  state.activeCat = j;
  const [same, other] = step < 0 ? ["cat-up", "cat-down"] : ["cat-down", "cat-up"];
  return { focus: [`[data-action="${same}"]`, `[data-action="${other}"]`], said: `Flyttet «${catName(j)}» til plass ${j + 1}.` };
}

function moveQuestion(i: number, ci: number, step: number): Done | false {
  const questions = questionsOf(ci);
  const j = i + step;
  if (j < 0 || j >= questions.length) return false;
  remember("flyttet spørsmål");
  swap(questions, i, j);
  if (state.openQ === i) state.openQ = j; else if (state.openQ === j) state.openQ = i;
  const [same, other] = step < 0 ? ["q-up", "q-down"] : ["q-down", "q-up"];
  return { focus: [qButton(same, j), qButton(other, j)], said: `Flyttet spørsmålet til plass ${j + 1}.` };
}

const actions: Record<string, Action> = {
  "cat-show": (i) => {
    showCategory(i);
    return { focus: [qButton("cat-show", i)], view: true };
  },
  "cat-add": () => {
    const cats = editing().quiz.categories;
    if (cats.length >= MAX_CATEGORIES) return false;
    remember("ny kategori");
    cats.push(blankCategory());
    state.activeCat = cats.length - 1;
    state.openQ = null;
    return { focus: [`[data-path="categories.${state.activeCat}.name"]`], said: "La til en kategori." };
  },
  "cat-up": (i) => moveCategory(i, -1),
  "cat-down": (i) => moveCategory(i, 1),
  "cat-dup": (i) => {
    const cats = editing().quiz.categories;
    const cat = cats[i];
    if (!cat || cats.length >= MAX_CATEGORIES) return false;
    remember(`kopi av «${catName(i)}»`);
    const copy = structuredClone(cat);
    copy.name = copy.name.trim() ? `${copy.name.trim()} (kopi)` : "";
    cats.splice(i + 1, 0, copy);
    state.activeCat = i + 1;
    state.openQ = null;
    return { focus: [`[data-path="categories.${i + 1}.name"]`], said: `Laget en kopi av «${catName(i)}».` };
  },
  "cat-delete": (i) => {
    const cats = editing().quiz.categories;
    const cat = cats[i];
    if (!cat) return false;
    const name = catName(i);
    if ((cat.name.trim() || cat.questions.some(hasText))
        && !confirm(`Slette kategorien «${name}» med alle spørsmålene?`)) return false;
    remember(`slettet «${name}»`);
    cats.splice(i, 1);
    state.activeCat = Math.min(i, cats.length - 1);
    state.openQ = null;
    return { focus: [`[data-action="cat-show"][data-index="${state.activeCat}"]`, '[data-action="cat-add"]'],
      said: `Slettet kategorien «${name}».` };
  },
  "q-open": (i) => {
    state.openQ = state.openQ === i ? null : i;
    return { focus: [`${qButton("q-open", i)}.builder-q-row`], view: true };
  },
  "q-add": (_, ci) => {
    const questions = questionsOf(ci);
    if (questions.length >= MAX_QUESTIONS) return false;
    remember("nytt spørsmål");
    const last = Number(questions.at(-1)?.value);
    questions.push(blankQuestion(Number.isInteger(last) && last > 0 ? last + 100 : 100));
    state.openQ = questions.length - 1;
    return { focus: [`[data-path="categories.${ci}.questions.${state.openQ}.question"]`] };
  },
  "q-up": (i, ci) => moveQuestion(i, ci, -1),
  "q-down": (i, ci) => moveQuestion(i, ci, 1),
  "q-dup": (i, ci) => {
    const questions = questionsOf(ci);
    const q = questions[i];
    if (!q || questions.length >= MAX_QUESTIONS) return false;
    remember("kopi av spørsmål");
    questions.splice(i + 1, 0, structuredClone(q));
    state.openQ = i + 1;
    return { focus: [`${qButton("q-open", i + 1)}.builder-q-row`], said: "Laget en kopi av spørsmålet under det." };
  },
  "q-delete": (i, ci) => {
    const questions = questionsOf(ci);
    const q = questions[i];
    if (!q || (hasText(q) && !confirm("Slette spørsmålet?"))) return false;
    const name = qName(q);
    remember(`slettet spørsmål ${name}`.trim());
    questions.splice(i, 1);
    state.openQ = null;
    const next = Math.min(i, questions.length - 1);
    return { focus: [`${qButton("q-open", next)}.builder-q-row`, '[data-action="q-add"]'],
      said: `${`Slettet spørsmålet ${name}`.trim()}.` };
  },
  undo: () => {
    undo();
    return false;
  },
  import: () => {
    openImport();
    return false;
  },
  preview: () => {
    openBoard();
    return false;
  },
};

// The buttons outside the actions: on the list of drafts, and in a question.
function otherButton(action: string | undefined, button: HTMLElement): boolean {
  if (action === "draft-delete") {
    const draft = drafts.find((d) => d.id === button.dataset.id);
    if (draft && confirm(`Slette utkastet «${draft.quiz.title.trim() || "Uten tittel"}»?`)) {
      dropDraft(draft.id);
      renderDrafts();
    }
  } else if (action === "quiz-copy" && button instanceof HTMLButtonElement) {
    copyQuiz(button);
  } else if (action === "test") {
    const question = button.closest<HTMLElement>(".builder-question");
    if (question) testClip(question);
  } else if (action === "upload") {
    button.parentElement?.querySelector<HTMLElement>(".builder-upload-input")?.click();
  } else if (action === "reload-source") {
    const draft = state.current;
    if (draft && page.source && confirm("Forkaste endringene i utkastet og hente kvissen slik den er lagret?")) {
      draft.quiz = fromQuiz(page.source);
      draft.rev = nextRev(draft);
      state.resumedId = null;
      state.undoStack = [];
      saveNow();
      fillEditor();
    }
  } else {
    return false;
  }
  return true;
}

function downloadQuiz(): void {
  const quiz = toQuiz(editing().quiz);
  const name = (quiz.slug || quiz.title.toLowerCase().replace(/[^a-z0-9æøå]+/g, "-").replace(/^-|-$/g, "")) || "kviss";
  const href = URL.createObjectURL(new Blob([JSON.stringify(quiz, null, 2)], { type: "application/json" }));
  h("a", { href, download: `${name}.json` }).click();
  setTimeout(() => URL.revokeObjectURL(href), 1000);
  inEditor<HTMLDetailsElement>(".builder-more").open = false;
}

export function setupActions(): void {
  const { root, editor } = page;

  editor.addEventListener("input", (e) => {
    const el = targetOf(e)?.closest("[data-path]");
    const draft = state.current;
    if (!isField(el) || !draft) return;
    const path = el.dataset.path ?? "";
    const value = el instanceof HTMLInputElement && el.type === "checkbox" ? el.checked : el.value;
    setPath(draft.quiz, path, value);
    if (el.classList.contains("invalid")) {
      el.classList.remove("invalid");
      el.removeAttribute("aria-invalid");
      state.problems = state.problems.filter((p) => !sameSpot(p.location, path));
      el.closest(".builder-question.invalid")?.classList.remove("invalid");
      renderProblemList();
    }
    if (path === "finalOn") renderFinal();
    if (path.endsWith(".source") && typeof value === "string" && isSource(value)) {
      stopClipOf(el.closest(".builder-question"));
      const music = el.closest<HTMLElement>(".builder-music");
      if (music) showMusicFields(music, value);
    }
    refreshSummaries(el);
    changed();
  });

  editor.addEventListener("change", (e) => {
    const el = targetOf(e);
    // Show the ID as soon as a whole link has been pasted, so the host sees what is saved.
    if (!(el instanceof HTMLInputElement) || !el.dataset.path?.endsWith(".youtube") || !state.current) return;
    const id = youtubeId(el.value);
    if (id !== el.value) {
      el.value = id;
      setPath(state.current.quiz, el.dataset.path, id);
      changed();
    }
  });

  document.addEventListener("keydown", (e) => {
    if (page.views.editor.hidden || page.importDialog.open || page.boardDialog.open) return;
    if (!(e.ctrlKey || e.metaKey) || e.shiftKey || e.key.toLowerCase() !== "z") return;
    if (targetOf(e)?.closest("input, textarea, [contenteditable]")) return; // the field's own undo
    if (!state.undoStack.length) return;
    e.preventDefault();
    undo();
  });

  root.addEventListener("click", (e) => {
    const button = targetOf(e)?.closest<HTMLElement>("button[data-action]");
    if (!button) return;
    const name = button.dataset.action;
    if (otherButton(name, button)) return;
    const action = name && Object.hasOwn(actions, name) ? actions[name] : undefined;
    const draft = state.current;
    if (!action || !draft) return;
    const category = button.closest<HTMLElement>("[data-ci]");
    const ci = category ? Number(category.dataset.ci) : state.activeCat;
    const result = action(Number(button.dataset.index), ci);
    if (!result) return;
    if (result.view) {
      renderEditor();
    } else {
      history.replaceState(null, "", draftHref(draft.id, state.activeCat));
      renderCategories();
      changed();
    }
    if (result.said !== undefined) announce(result.said);
    focusFirst(...result.focus);
  });

  // ⋯ Mer closes like a menu: a tap outside it, Escape, or moving on with Tab.
  const more = must<HTMLDetailsElement>(".builder-more", editor);
  document.addEventListener("click", (e) => {
    if (!more.contains(e.target as Node | null)) more.open = false;
  });
  more.addEventListener("focusout", (e) => {
    if (e.relatedTarget && !more.contains(e.relatedTarget as Node)) more.open = false;
  });
  more.addEventListener("keydown", (e) => {
    if (e.key !== "Escape" || !more.open) return;
    more.open = false;
    must("summary", more).focus();
  });

  must(".builder-back", editor).addEventListener("click", () => {
    flushDraft();
    if (location.pathname === page.urls.home) location.hash = "";
    else location.href = page.urls.home;
  });

  must(".builder-delete", editor).addEventListener("click", () => {
    if (!confirm("Slette utkastet? Det kan ikke angres.")) return;
    cancelSave();
    dropDraft(editing().id);
    location.href = page.urls.home;
  });

  must(".builder-download", editor).addEventListener("click", downloadQuiz);

  addEventListener("pagehide", () => {
    stopClip();
    flushDraft();
  });
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") flushDraft();
  });
}
