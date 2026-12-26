// Autosave: the open draft is written to localStorage 400 ms after the last edit.

import { nextRev, putDraft } from "./drafts";
import { state } from "./page";
import { setStatus } from "./render";
import { when } from "./text";

let saveTimer: number | null = null;

export function saveSoon(): void {
  if (saveTimer !== null) clearTimeout(saveTimer);
  saveTimer = window.setTimeout(saveNow, 400);
}

// Every edit of the open draft goes through here, so a save can tell whether the draft
// changed after it was sent.
export function changed(): void {
  if (!state.current) return;
  state.current.rev = nextRev(state.current);
  saveSoon();
}

// A pending autosave is written before anything that reads the stored drafts again or
// leaves the draft: Back in the browser, another tab's draft, the list of drafts.
export function flushDraft(): void {
  if (saveTimer !== null) saveNow();
}

// Forget a pending autosave: the draft is gone.
export function cancelSave(): void {
  if (saveTimer !== null) clearTimeout(saveTimer);
  saveTimer = null;
}

export function saveNow(): void {
  cancelSave();
  const draft = state.current;
  if (!draft) return;
  draft.updated = new Date().toISOString();
  setStatus(putDraft(draft) ? `Utkast lagret ${when(draft.updated)}` : "Utkastet kunne ikke lagres i nettleseren");
}
