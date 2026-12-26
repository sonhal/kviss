// Drafts in localStorage, so a closed tab or a reloaded phone keeps the work.
// Storage can be missing or full (private browsing); the builder still works, the drafts
// are then only kept until the page is closed.

import type { Draft } from "./types";

export const KEY = "kviss.utkast";

export let drafts: Draft[] = [];

const isDraft = (d: unknown): d is Draft =>
  typeof d === "object" && d !== null && typeof (d as Draft).id === "string" && Boolean((d as Draft).quiz);

function readStored(): Draft[] | null {
  try {
    const list: unknown = JSON.parse(localStorage.getItem(KEY) || "[]");
    return Array.isArray(list) ? list.filter(isDraft) : [];
  } catch {
    return null;
  }
}

// Read the stored list again: another tab may have changed it.
export function reloadDrafts(): void {
  drafts = readStored() ?? drafts;
}

// Changes re-read the stored list first, so drafts written in another tab are kept.
function writeDrafts(change: (list: Draft[]) => Draft[]): boolean {
  reloadDrafts();
  drafts = change(drafts);
  try {
    localStorage.setItem(KEY, JSON.stringify(drafts));
    return true;
  } catch {
    return false;
  }
}

export const putDraft = (draft: Draft): boolean => writeDrafts((list) => {
  const i = list.findIndex((d) => d.id === draft.id);
  if (i < 0) list.push(draft); else list[i] = draft;
  return list;
});

export const dropDraft = (id: string): boolean => writeDrafts((list) => list.filter((d) => d.id !== id));

export const dropDrafts = (unwanted: (d: Draft) => boolean): boolean =>
  writeDrafts((list) => list.filter((d) => !unwanted(d)));

export const findDraft = (id: string): Draft | undefined => drafts.find((d) => d.id === id);

// Whether the browser lets the page store anything at all.
export function storageWorks(): boolean {
  try {
    localStorage.setItem(`${KEY}.test`, "1");
    localStorage.removeItem(`${KEY}.test`);
    return true;
  } catch {
    return false;
  }
}

export function newId(): string {
  // randomUUID is missing outside secure contexts (http:// on a home network).
  return typeof crypto.randomUUID === "function"
    ? crypto.randomUUID()
    : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;
}

// place: the category, or the final.
export const draftHref = (id: string, place?: number | "finale"): string =>
  `#utkast/${id}${typeof place === "string" ? `/${place}` : place ? `/k/${place}` : ""}`;

// One past the last edit; drafts from before rev existed have none.
export const nextRev = (draft: Draft): number => (draft.rev ?? 0) + 1;
