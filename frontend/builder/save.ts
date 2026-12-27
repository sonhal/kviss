// Saving to the server (POST /api/quizzes?mode=editor). The server checks the finished quiz exactly like an uploaded
// file (schemas.py), and its problems are shown next to the fields.
//
// A save sends a snapshot of the draft. The page stays editable while it is on its way, so when
// the server answers, the draft may have changed (rev is higher), or the author may have gone to
// another draft. Only a draft still as it was sent is done; one with later edits is kept, now
// pointing at the quiz it was saved as.

import { cancelSave, flushDraft, saveNow } from "./autosave";
import { check } from "./check";
import { must } from "./dom";
import { drafts, dropDraft, putDraft, reloadDrafts } from "./drafts";
import { toQuiz } from "./form";
import { editing, page, state } from "./page";
import { clearProblems, renderReplaces, setStatus, show, showProblems } from "./render";
import { renderDrafts } from "./start";
import { count, when } from "./text";
import type { Draft, Form, Location, Quiz, SaveRefusal, SaveReply } from "./types";

interface Snapshot {
  id: string;
  rev: number;
  origin: string | null;
  quiz: Quiz;
  form: Form;
}

type Problems = { message: string; location?: Location }[];

let saving: Snapshot | null = null; // the snapshot being saved

const isOpen = (snapshot: Snapshot): boolean => state.current?.id === snapshot.id;

function storedDraft(id: string): Draft | null {
  if (state.current?.id === id) return state.current;
  reloadDrafts();
  return drafts.find((d) => d.id === id) ?? null;
}

async function upload(snapshot: Snapshot, overwrite: boolean): Promise<void> {
  if (isOpen(snapshot)) {
    clearProblems();
    setStatus("Lagrer …");
  }
  let resp: Response;
  let body: unknown = null;
  try {
    resp = await fetch(page.urls.save, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      body: JSON.stringify({ quiz: snapshot.quiz, replaces: snapshot.origin, overwrite }),
    });
    body = await resp.json().catch(() => null);
  } catch {
    failed(snapshot, [{ message: "Fikk ikke kontakt med serveren. Utkastet er tatt vare på, så prøv igjen." }]);
    return;
  }
  const refusal = (body ?? {}) as SaveRefusal;
  if (resp.status === 409 && refusal.conflict) {
    if (confirm(`Det finnes allerede en kviss med samme navn: «${refusal.conflict.title}». Vil du erstatte den?`)) {
      await upload(snapshot, true);
    } else {
      failed(snapshot, [{ message: "Ikke lagret. Gi kvissen en annen tittel for å beholde begge.", location: ["title"] }]);
    }
    return;
  }
  if (resp.status === 413) {
    failed(snapshot, [{ message: "Kvissen er for stor (maks 1 MB)." }]);
    return;
  }
  if (!resp.ok || !body) {
    failed(snapshot, refusal.problems ?? [{ message: `Noe gikk galt (HTTP ${resp.status}). Utkastet er tatt vare på.` }]);
    return;
  }
  saved(snapshot, body as SaveReply);
}

function failed(snapshot: Snapshot, problems: Problems): void {
  if (!isOpen(snapshot)) return; // the draft is kept; its problems show when it is saved again
  const updated = editing().updated;
  setStatus(updated ? `Utkast lagret ${when(updated)}` : "");
  showProblems(problems);
}

function saved(snapshot: Snapshot, reply: SaveReply): void {
  const draft = storedDraft(snapshot.id);
  if (draft && (draft.rev ?? 0) !== snapshot.rev) {
    // Edited while saving: keep those edits as a draft of the quiz that was just saved.
    draft.origin = reply.slug;
    draft.originTitle = reply.title;
    draft.quiz.slug = reply.slug;
    if (isOpen(snapshot)) {
      saveNow();
      renderReplaces();
      setStatus("Lagret. Du har endringer etter lagringen, som ikke er lagret ennå.");
    } else {
      putDraft(draft);
      if (!page.views.start.hidden) renderDrafts();
    }
    return;
  }
  dropDraft(snapshot.id);
  if (!isOpen(snapshot)) {
    if (!page.views.start.hidden) renderDrafts();
    return;
  }
  cancelSave();
  state.current = null;
  const form = snapshot.form;
  const questions = form.categories.reduce((n, c) => n + c.questions.length, 0);
  const { root } = page;
  must(".builder-saved-title", root).textContent = reply.title;
  must(".builder-saved-what", root).textContent = [
    reply.created ? "lagt til" : "erstattet kvissen med samme navn",
    count(form.categories.length, "kategori", "kategorier"), count(questions, "spørsmål", "spørsmål"),
  ].join(" · ");
  must<HTMLAnchorElement>(".builder-start-game", root).href = reply.start;
  must<HTMLAnchorElement>(".builder-edit-again", root).href = reply.edit;
  history.replaceState(null, "", page.urls.home);
  show("saved");
}

export function setupSave(): void {
  const submit = must('button[type="submit"]', page.editor);
  page.editor.addEventListener("submit", (e) => {
    e.preventDefault();
    if (saving || !state.current) return; // one save at a time; the next one sends whatever came after
    flushDraft();
    const draft = state.current;
    const found = check(draft.quiz);
    if (found.length) {
      showProblems(found);
      return;
    }
    const snapshot: Snapshot = { id: draft.id, rev: draft.rev ?? 0, origin: draft.origin, quiz: toQuiz(draft.quiz),
      form: structuredClone(draft.quiz) };
    saving = snapshot;
    submit.setAttribute("aria-busy", "true");
    void upload(snapshot, false).finally(() => {
      saving = null;
      submit.removeAttribute("aria-busy");
    });
  });
}
