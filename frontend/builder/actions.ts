// Editing: typing into the fields, the buttons that change the draft, and undo.

import { stopClip, stopClipOf, testClip } from "./clip";
import { cancelSave, changed, flushDraft, saveNow } from "./autosave";
import { openBank } from "./bank";
import { h, isField, must, targetOf } from "./dom";
import { dropDraft, drafts, nextRev } from "./drafts";
import {
  blankCategory, fromQuiz, isBlank, isSource, MAX_CATEGORIES, MAX_QUESTIONS, setPath, toQuiz, youtubeId,
} from "./form";
import { openBoard } from "./board";
import { openImport } from "./importer";
import { editing, inEditor, page, state } from "./page";
import { closePart, openPart, showMusicFields, type PartKey } from "./part";
import { refreshFinalPictures } from "./pictures";
import {
  addFromGhost, announce, fillEditor, fixed, focusFirst, goToProblems, placeHref, renderCategories, renderFinal,
  refreshSummaries, showView,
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
  state.view = "cat";
  history.replaceState(null, "", placeHref());
  renderCategories();
  changed();
  announce(`Angret: ${step.label}`);
  focusFirst(`[data-action="cat-show"][data-index="${state.activeCat}"]`);
}

// --- the buttons --------------------------------------------------------------------
// Each action changes the form and says where the focus goes after the editor is drawn again,
// so a keyboard user stays on what they moved. false: nothing changed, or there is nothing to draw again.

interface Done {
  focus: string[];
  said?: string;
  menu?: number; // the question whose ⋯ menu stays open, to move it further
}
type Action = (index: number, ci: number) => Done | false;

const catName = (ci: number): string => {
  const name = editing().quiz.categories[ci]?.name.trim();
  return name || `Kategori ${ci + 1}`;
};
const qName = (q: FormQuestion): string => {
  const text = q.question.trim();
  return text ? `«${text.slice(0, 40)}${text.length > 40 ? "…" : ""}»` : "";
};
const button = (action: string, i: number): string => `[data-action="${action}"][data-index="${i}"]`;
const field = (ci: number, qi: number, key = "question"): string => `[data-path="categories.${ci}.questions.${qi}.${key}"]`;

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
  const [same, other] = step < 0 ? ["q-up", "q-down"] : ["q-down", "q-up"];
  return { menu: j, focus: [button(same, j), button(other, j)], said: `Flyttet spørsmålet til plass ${j + 1}.` };
}

function openMedia(qi: number, ci: number, key: PartKey): false {
  openPart(ci, qi, key);
  return false;
}

const actions: Record<string, Action> = {
  "cat-show": (i) => {
    showView("cat", i);
    focusFirst(button("cat-show", i));
    return false;
  },
  "final-show": () => {
    showView("final");
    focusFirst('[data-action="final-show"]');
    return false;
  },
  "q-music": (i, ci) => openMedia(i, ci, "music"),
  "q-place": (i, ci) => openMedia(i, ci, "place"),
  "q-image": (i, ci) => openMedia(i, ci, "image"),
  "q-answer-image": (i, ci) => openMedia(i, ci, "answer_image"),
  "q-bank": (i, ci) => {
    openBank(ci, i);
    return false;
  },
  "part-close": () => {
    closePart();
    return false;
  },
  problems: () => {
    goToProblems();
    return false;
  },
  "cat-add": () => {
    const cats = editing().quiz.categories;
    if (cats.length >= MAX_CATEGORIES) return false;
    remember("ny kategori");
    cats.push(blankCategory());
    state.view = "cat";
    state.activeCat = cats.length - 1;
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
    return { focus: [`[data-path="categories.${i + 1}.name"]`], said: `Laget en kopi av «${catName(i)}».` };
  },
  "cat-delete": (i) => {
    const cats = editing().quiz.categories;
    const cat = cats[i];
    if (!cat) return false;
    const name = catName(i);
    if ((cat.name.trim() || !cat.questions.every(isBlank))
        && !confirm(`Slette kategorien «${name}» med alle spørsmålene?`)) return false;
    remember(`slettet «${name}»`);
    cats.splice(i, 1);
    state.activeCat = Math.min(i, cats.length - 1);
    return { focus: [`[data-action="cat-show"][data-index="${state.activeCat}"]`, '[data-action="cat-add"]'],
      said: `Slettet kategorien «${name}».` };
  },
  "q-up": (i, ci) => moveQuestion(i, ci, -1),
  "q-down": (i, ci) => moveQuestion(i, ci, 1),
  "q-dup": (i, ci) => {
    const questions = questionsOf(ci);
    const q = questions[i];
    if (!q || questions.length >= MAX_QUESTIONS) return false;
    remember("kopi av spørsmål");
    questions.splice(i + 1, 0, structuredClone(q));
    return { focus: [field(ci, i + 1)], said: "Laget en kopi av spørsmålet under det." };
  },
  "q-delete": (i, ci) => {
    const questions = questionsOf(ci);
    const q = questions[i];
    if (!q || (!isBlank(q) && !confirm("Slette spørsmålet?"))) return false;
    const name = qName(q);
    remember(`slettet spørsmål ${name}`.trim());
    questions.splice(i, 1);
    return { focus: [field(ci, i)], // the next question, or the empty row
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
    inEditor<HTMLDetailsElement>(".builder-head .builder-more").open = false;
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
    const question = button.closest<HTMLElement>(".builder-part");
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
  inEditor<HTMLDetailsElement>(".builder-head .builder-more").open = false;
}

export function setupActions(): void {
  const { root, editor } = page;

  editor.addEventListener("input", (e) => {
    const el = targetOf(e)?.closest("[data-path]");
    const draft = state.current;
    if (!isField(el) || !draft) return;
    const path = el.dataset.path ?? "";
    const value = el instanceof HTMLInputElement && el.type === "checkbox" ? el.checked : el.value;
    const ghost = el.closest<HTMLElement>(".builder-question.ghost");
    if (ghost) {
      remember("nytt spørsmål");
      announce(""); // its Angre would now undo this instead
      addFromGhost(ghost);
    }
    setPath(draft.quiz, path, value);
    fixed(path);
    if (path === "finalOn") renderFinal();
    if (path.startsWith("final.")) refreshFinalPictures();
    if (path.endsWith(".source") && typeof value === "string" && isSource(value)) {
      stopClipOf(el.closest(".builder-part"));
      fixed(...["youtube", "audio", "start", "end"].map((key) => path.replace(/source$/, key)));
      const music = el.closest<HTMLElement>(".builder-music");
      if (music) showMusicFields(music, value);
    }
    refreshSummaries(path);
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

  // Enter goes on to the next question or answer, and never saves the quiz: that is a button of its own.
  editor.addEventListener("keydown", (e) => {
    const el = e.target;
    if (e.key !== "Enter" || e.isComposing || e.defaultPrevented || !isField(el)) return;
    const inRows = el.closest(".builder-category");
    if (el instanceof HTMLTextAreaElement && (!inRows || (e.shiftKey && el.matches(".builder-q-question")))) return;
    e.preventDefault();
    if (!inRows) return;
    const fields = [...inRows.querySelectorAll<HTMLElement>("input, textarea")];
    const next = fields.slice(fields.indexOf(el) + 1).find((f) => f.matches("textarea"));
    next?.focus({ preventScroll: true });
    next?.scrollIntoView({ block: "nearest" });
  });

  document.addEventListener("keydown", (e) => {
    if (page.views.editor.hidden || page.importDialog.open || page.bankDialog.open || page.boardDialog.open
      || page.partDialog.open) return;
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
    if (!action || !state.current) return;
    const category = button.closest<HTMLElement>("[data-ci]");
    const ci = category ? Number(category.dataset.ci) : state.activeCat;
    const result = action(Number(button.dataset.index), ci);
    if (!result) return;
    history.replaceState(null, "", placeHref());
    renderCategories();
    changed();
    if (result.menu !== undefined) {
      page.editor.querySelector<HTMLDetailsElement>(`.builder-question[data-qi="${result.menu}"] .builder-more`)
        ?.setAttribute("open", "");
    }
    if (result.said !== undefined) announce(result.said);
    focusFirst(...result.focus);
  });

  // The ⋯ menus close like menus: on a tap outside, on Escape, or on moving on with Tab.
  const menus = (): HTMLDetailsElement[] => [...editor.querySelectorAll<HTMLDetailsElement>(".builder-more[open]")];
  document.addEventListener("click", (e) => {
    if (!(e.target instanceof Element) || !e.target.isConnected) return; // drawn again: the action has seen to it
    for (const menu of menus()) if (!menu.contains(e.target)) menu.open = false;
  });
  editor.addEventListener("focusout", (e) => {
    const menu = targetOf(e)?.closest<HTMLDetailsElement>(".builder-more");
    if (menu && e.relatedTarget && !menu.contains(e.relatedTarget as Node)) menu.open = false;
  });
  editor.addEventListener("keydown", (e) => {
    const menu = targetOf(e)?.closest<HTMLDetailsElement>(".builder-more[open]");
    if (e.key !== "Escape" || !menu) return;
    menu.open = false;
    must("summary", menu).focus();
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
