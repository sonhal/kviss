// The quiz builder (/kviss): write a quiz in the browser, then save it to the server.
// Drafts live in localStorage while they are being written (drafts.ts); the editor shows one
// at a time (render.ts, actions.ts), and saving sends it to the server (save.ts).
//
// Routing: #utkast/<id>[/k/<category>|/finale] opens a draft, no hash lists them.

import { setupActions } from "./actions";
import { setupAudio } from "./audio";
import { flushDraft } from "./autosave";
import { closeBank, setupBank } from "./bank";
import { setupBoard } from "./board";
import { must } from "./dom";
import { draftHref, drafts, findDraft, KEY, newId, putDraft, reloadDrafts, storageWorks } from "./drafts";
import { fromQuiz } from "./form";
import { closeImport, setupImport } from "./importer";
import { page, readPage, state } from "./page";
import { closePart, setupPart } from "./part";
import { setupPicker } from "./picker";
import { setupPictures } from "./pictures";
import { showView } from "./render";
import { setupSave } from "./save";
import { openEditor, renderDrafts, setupStart, showStart } from "./start";
import type { Draft } from "./types";

function route(): void {
  flushDraft(); // before re-reading storage, or a pending edit is lost
  reloadDrafts();
  closeBank();
  closeImport();
  closePart(); // a modal dialog would keep the rest of the page out of reach
  const [, id, ci, other] = /^#utkast\/([\w-]+)(?:\/k\/(\d+)|\/(finale))?$/.exec(location.hash) ?? [];
  const view = other ? "final" : "cat";
  const draft = id ? findDraft(id) : undefined;
  if (!draft) showStart();
  else if (state.current?.id === id && !page.views.editor.hidden) showView(view, Number(ci ?? 0));
  else openEditor(draft, view, Number(ci ?? 0));
}

function start(root: HTMLElement): void {
  root.hidden = false;
  readPage(root);
  if (!storageWorks()) must("#builder-no-storage", root).hidden = false;
  reloadDrafts();

  setupActions();
  setupPicker();
  setupAudio();
  setupPictures();
  setupPart();
  setupImport();
  setupBank();
  setupBoard();
  setupStart();
  setupSave();

  addEventListener("hashchange", route);
  addEventListener("storage", (e) => {
    if (e.key === KEY && !page.views.start.hidden) {
      reloadDrafts();
      renderDrafts();
    }
  });

  // /kviss/rediger/<slug>: continue the draft already made from that quiz, or start one from it.
  const source = page.source;
  if (source && !location.hash) {
    let draft = drafts.find((d) => d.origin === source.slug);
    if (draft) {
      state.resumedId = draft.id;
    } else {
      const fresh: Draft = { id: newId(), origin: source.slug, originTitle: source.title,
        updated: new Date().toISOString(), quiz: fromQuiz(source) };
      putDraft(fresh);
      draft = fresh;
    }
    history.replaceState(null, "", draftHref(draft.id));
  }
  route();
}

const root = document.getElementById("builder");
if (root) start(root);
