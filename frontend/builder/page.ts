// The builder's page and the state of the editor, shared by the other modules.
// Nothing here runs when the module loads: main.ts calls readPage() once the page is there.

import { byId, must } from "./dom";
import type { Draft, Form, Problem, StoredQuiz } from "./types";

export interface Page {
  root: HTMLElement;
  views: { start: HTMLElement; editor: HTMLFormElement; saved: HTMLElement };
  editor: HTMLFormElement;
  importDialog: HTMLDialogElement;
  bankDialog: HTMLDialogElement;
  boardDialog: HTMLDialogElement;
  partDialog: HTMLDialogElement; // the music or pictures of one question (part.ts)
  // The URLs the server put in the root's data attributes.
  urls: {
    save: string; home: string; audio: string; audioList: string; quizzes: string; questions: string; upload: string;
    image: string; imageList: string; imageUpload: string;
  };
  map: { tiles: string; credit: string }; // where the map comes from (frontend/map/base.ts)
  maxAudioMb: number;
  maxImageMb: number;
  source: StoredQuiz | null; // the stored quiz, on /kviss/rediger/<slug>
}

export let page: Page;

function data(root: HTMLElement, name: string): string {
  const value = root.dataset[name];
  if (value === undefined) throw new Error(`kviss: #builder has no data-${name}`);
  return value;
}

export function readPage(root: HTMLElement): void {
  const editor = must<HTMLFormElement>("#builder-editor", root);
  const sourceEl = document.getElementById("builder-source");
  page = {
    root,
    views: { start: must("#builder-start", root), editor, saved: must("#builder-saved", root) },
    editor,
    importDialog: byId<HTMLDialogElement>("builder-import"),
    bankDialog: byId<HTMLDialogElement>("builder-bank"),
    boardDialog: byId<HTMLDialogElement>("builder-board"),
    partDialog: byId<HTMLDialogElement>("builder-part"),
    urls: {
      save: data(root, "saveUrl"), home: data(root, "homeUrl"), audio: data(root, "audioUrl"),
      audioList: data(root, "audioListUrl"), quizzes: data(root, "quizzesUrl"), questions: data(root, "questionsUrl"),
      upload: data(root, "uploadUrl"),
      image: data(root, "imageUrl"), imageList: data(root, "imageListUrl"), imageUpload: data(root, "imageUploadUrl"),
    },
    map: { tiles: data(root, "mapTiles"), credit: data(root, "mapCredit") },
    maxAudioMb: Number(root.dataset.audioMaxMb) || 25,
    maxImageMb: Number(root.dataset.imageMaxMb) || 20,
    source: sourceEl?.textContent ? (JSON.parse(sourceEl.textContent) as StoredQuiz) : null,
  };
}

// An element in the editor; see must().
export const inEditor = <T extends Element = HTMLElement>(selector: string): T => must<T>(selector, page.editor);

export interface UndoStep {
  quiz: Form;
  cat: number;
  label: string;
}

export type View = "cat" | "final";

// The editor shows one category at a time, or the final (the list beside it, or the row of chips above it on a
// phone, picks which). Each question is a row of fields.
export const state = {
  current: null as Draft | null, // the draft open in the editor
  resumedId: null as string | null, // a draft of the quiz on /kviss/rediger/<slug> that was there before the page opened
  view: "cat" as View,
  activeCat: 0, // the category shown
  navCat: null as string | null, // the chip the row of them was last scrolled to (render.ts)
  problems: [] as Problem[], // from the last save, until their fields are edited
  undoStack: [] as UndoStep[], // the state before each change
};

// The draft open in the editor. Only called while the editor shows one.
export function editing(): Draft {
  if (!state.current) throw new Error("kviss: no draft is open");
  return state.current;
}
