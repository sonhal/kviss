// Uploading an audio file: 📁 Last opp lydfil sends it to POST /api/media/lyd, which checks what it really is, stores it in
// the media folder and answers with the file name; that name is put in the question's audio field (picker.ts).

import { saveSoon } from "./autosave";
import { stopClipOf } from "./clip";
import { must, say } from "./dom";
import { nextRev, putDraft } from "./drafts";
import { audioFiles } from "./files";
import { questionAt } from "./form";
import { editing, page, state } from "./page";
import { partOf, showMusicFields } from "./part";
import { refreshQuestion } from "./render";
import { megabytes } from "./text";
import { sendFile, takeFile } from "./upload";

function uploadAudio(question: HTMLElement, file: File): void {
  const status = must(".builder-upload-status", question);
  const button = must<HTMLButtonElement>('[data-action="upload"]', question);
  const max = page.maxAudioMb;
  if (file.size > max * 1024 * 1024) {
    say(status, `«${file.name}» er ${megabytes(file.size)}. Maks er ${max} MB.`);
    return;
  }
  // The question may be moved, or the editor closed, before the upload is done: keep its form object.
  const draft = editing();
  const q = questionAt(draft.quiz, question.dataset.loc ?? "");
  if (!q) return;
  stopClipOf(question);
  button.disabled = true;
  const done = (message: string): void => {
    // The popup may have been closed, and opened again, since the upload started.
    const part = partOf(q)?.querySelector<HTMLElement>(".builder-music");
    if (!part) return;
    must<HTMLButtonElement>('[data-action="upload"]', part).disabled = false;
    say(must(".builder-upload-status", part), message);
  };
  say(status, `Laster opp «${file.name}» …`);
  sendFile(page.urls.upload, file, {
    progress: (percent) => say(status, `Laster opp «${file.name}» … ${percent} %`),
    failed: done,
    done: (reply) => {
      q.source = "audio";
      q.audio = reply.file;
      audioFiles.add(reply.file, file.size);
      draft.rev = nextRev(draft);
      if (draft === state.current) {
        const part = partOf(q)?.querySelector<HTMLElement>(".builder-music");
        if (part) {
          must<HTMLInputElement>(".builder-field-audio input", part).value = reply.file;
          must<HTMLInputElement>('[data-path$=".source"][value="audio"]', part).checked = true;
          showMusicFields(part, "audio");
        }
        refreshQuestion(q, "source", "audio");
        saveSoon();
      } else {
        draft.updated = new Date().toISOString();
        putDraft(draft);
      }
      done(reply.reused
        ? `«${reply.file}» fantes allerede på serveren, og brukes. Trykk ▶ Test for å høre den.`
        : `Lastet opp som «${reply.file}» (${reply.format}, ${megabytes(file.size)}). Trykk ▶ Test for å høre den.`);
    },
  });
}

export function setupAudio(): void {
  const editor = page.editor;
  editor.addEventListener("change", (e) => {
    const input = e.target;
    if (!(input instanceof HTMLInputElement) || !input.classList.contains("builder-upload-input")) return;
    const question = input.closest<HTMLElement>(".builder-part");
    const file = takeFile(input);
    if (file && question) uploadAudio(question, file);
  });
}

