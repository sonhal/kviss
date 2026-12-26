// The start view: the drafts in this browser, and the stored quizzes to edit or copy.

import { flushDraft } from "./autosave";
import { getJson, h, must } from "./dom";
import { draftHref, drafts, dropDrafts, newId, putDraft } from "./drafts";
import { blankForm, fromQuiz, upgradeForm } from "./form";
import { page, state, type View } from "./page";
import { fillEditor, show } from "./render";
import { count, folded, when } from "./text";
import type { Draft, StoredQuiz } from "./types";

export function showStart(): void {
  flushDraft();
  // A new draft nobody typed anything into isn't worth keeping.
  const blank = JSON.stringify(blankForm());
  const unused = (d: Draft): boolean => !d.origin && JSON.stringify(d.quiz) === blank;
  if (drafts.some(unused)) dropDrafts(unused);
  state.current = null;
  renderDrafts();
  show("start");
}

export function renderDrafts(): void {
  const list = [...drafts].sort((a, b) => (b.updated || "").localeCompare(a.updated || ""));
  must("#builder-drafts", page.root).replaceChildren(...list.map((d) => {
    const questions = d.quiz.categories.reduce((n, c) => n + c.questions.length, 0);
    const title = d.quiz.title.trim() || "Uten tittel";
    return h("li", { class: "builder-draft" },
      h("a", { class: "quiz-pick", href: draftHref(d.id) },
        h("strong", { text: title }),
        h("span", { class: "muted", text: [
          count(d.quiz.categories.length, "kategori", "kategorier"),
          count(questions, "spørsmål", "spørsmål"),
          d.quiz.finalOn ? "finale" : null,
          d.origin ? `endrer «${d.originTitle || d.origin}»` : null,
          `sist endret ${when(d.updated)}`,
        ].filter(Boolean).join(" · ") })),
      h("button", { type: "button", class: "tool bad", "data-action": "draft-delete", "data-id": d.id,
        "aria-label": `Slett utkastet «${title}»`, text: "✕" }));
  }));
  must("#builder-no-drafts", page.root).hidden = list.length > 0;
}

export function openEditor(draft: Draft, view: View = "cat", ci = 0): void {
  flushDraft();
  upgradeForm(draft.quiz);
  state.current = draft;
  state.undoStack = [];
  state.problems = [];
  state.activeCat = Math.min(ci, Math.max(0, draft.quiz.categories.length - 1));
  state.view = view;
  state.navCat = null;
  show("editor"); // first, so the row of categories can be measured and scrolled
  fillEditor();
}

// Go to a draft: on /lag by its hash, from /lag/<slug> by loading /lag again.
function goToDraft(id: string): void {
  if (location.pathname === page.urls.home) location.hash = draftHref(id);
  else location.href = page.urls.home + draftHref(id);
}

// ⧉ Kopi makes a new draft from a stored quiz, with no slug, so saving it makes a new quiz
// (named from the title) instead of replacing the original.
export function copyQuiz(button: HTMLButtonElement): void {
  button.disabled = true;
  getJson<StoredQuiz>(`${page.urls.quizzes}/${encodeURIComponent(button.dataset.slug ?? "")}`).then((quiz) => {
    const form = fromQuiz(quiz);
    form.slug = "";
    form.title = `${form.title} (kopi)`.slice(0, 100);
    const draft: Draft = { id: newId(), origin: null, originTitle: null, copyOf: quiz.title,
      updated: new Date().toISOString(), rev: 0, quiz: form };
    putDraft(draft);
    goToDraft(draft.id);
  }, () => {
    button.disabled = false;
    alert("Fikk ikke hentet kvissen. Prøv igjen.");
  });
}

export function setupStart(): void {
  const { root } = page;
  must(".builder-new", root).addEventListener("click", () => {
    const draft: Draft = { id: newId(), origin: null, originTitle: null, updated: new Date().toISOString(), rev: 0,
      quiz: blankForm() };
    putDraft(draft);
    location.hash = draftHref(draft.id);
  });

  // The stored quizzes: search by title and category.
  const search = root.querySelector<HTMLInputElement>(".builder-library-search input");
  search?.addEventListener("input", () => {
    const query = folded(search.value.trim()).text;
    let shown = 0;
    root.querySelectorAll<HTMLElement>(".builder-library > li").forEach((li) => {
      li.hidden = Boolean(query) && !folded(li.dataset.search ?? "").text.includes(query);
      if (!li.hidden) shown++;
    });
    must(".builder-library-none", root).hidden = shown > 0;
  });
}
