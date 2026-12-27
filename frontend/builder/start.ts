// The start view: the drafts in this browser, and the stored quizzes to edit or copy. The list of stored quizzes
// comes from the server, and static/quizzes.js searches, filters and sorts it.

import { flushDraft } from "./autosave";
import { getJson, h, must, targetOf } from "./dom";
import { draftHref, drafts, dropDrafts, newId, putDraft } from "./drafts";
import { blankForm, fromQuiz, hasMusic, hasPicture, upgradeForm } from "./form";
import { page, state, type View } from "./page";
import { fillEditor, show } from "./render";
import { clock, day } from "./text";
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

// One line per draft, in the same columns as the stored quizzes under them.
function draftRow(d: Draft): HTMLTableRowElement {
  const { categories, finalOn } = d.quiz;
  const questions = categories.flatMap((c) => c.questions);
  const title = d.quiz.title.trim() || "Uten tittel";
  const names = categories.map((c) => c.name.trim()).filter(Boolean).join(" · ");
  const from = d.origin ? `Endrer «${d.originTitle || d.origin}»` : d.copyOf ? `Kopi av «${d.copyOf}»` : null;
  const number = (n: number): HTMLElement => h("td", { class: "wide number", text: n || "–" });
  return h("tr", {},
    h("th", { scope: "row" },
      h("a", { href: draftHref(d.id), title },
        h("span", { text: title }),
        from && h("small", { text: from }),
        h("small", { class: "narrow", text: `${questions.length} spørsmål · ${day(d.updated)}` }))),
    h("td", { class: "wide col-categories", title: names, text: names || "–" }),
    number(questions.length),
    number(questions.filter(hasMusic).length),
    number(questions.filter(hasPicture).length),
    h("td", { class: "wide", text: finalOn ? "Ja" : "–" }),
    h("td", { class: "wide date" }, day(d.updated), h("small", { text: `kl. ${clock(d.updated)}` })),
    h("td", { class: "col-action" },
      h("button", { type: "button", class: "tool bad", "data-action": "draft-delete", "data-id": d.id,
        "aria-label": `Slett utkastet «${title}»`, text: "✕" })));
}

export function renderDrafts(): void {
  const list = [...drafts].sort((a, b) => (b.updated || "").localeCompare(a.updated || ""));
  must("#builder-drafts tbody", page.root).replaceChildren(...list.map(draftRow));
  must("#builder-drafts", page.root).hidden = list.length === 0;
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

// Go to a draft: on /kviss by its hash, from /kviss/rediger/<slug> by loading /kviss again.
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
  if (root.hasAttribute("data-new")) {
    const draft: Draft = { id: newId(), origin: null, originTitle: null, updated: new Date().toISOString(), rev: 0,
      quiz: blankForm() };
    putDraft(draft);
    history.replaceState(null, "", page.urls.home + draftHref(draft.id));
  }

  // The whole line opens the draft, not just its title, as in the list of stored quizzes (static/quizzes.js).
  must("#builder-drafts tbody", root).addEventListener("click", (e) => {
    const target = targetOf(e);
    if (!target || target.closest("a, button") || String(getSelection())) return;
    target.closest("tr")?.querySelector("a")?.click();
  });
}
