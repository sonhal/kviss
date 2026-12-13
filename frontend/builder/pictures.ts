// Pictures: a question (and the final) can show a picture with the question and another with the answer.
// Each field is the file's name in the media folder, typed or picked from the pictures already there
// (a <datalist> filled from GET /lag/bilde), or set by ⤒ Last opp bilde, which sends the file to
// POST /lag/bilde. The server turns it the right way up, scales it down and stores it without the
// camera's metadata (images.py).

import { saveSoon } from "./autosave";
import { isImageName } from "./check";
import { h, must, say, targetOf } from "./dom";
import { nextRev, putDraft } from "./drafts";
import { imageFiles, mediaUrl } from "./files";
import { picturesAt } from "./form";
import { editing, page, state } from "./page";
import { megabytes } from "./text";
import type { Pictures } from "./types";
import { sendFile, takeFile } from "./upload";

const LIST_ID = "b-image-files";

function renderImageList(): void {
  const list = document.getElementById(LIST_ID);
  list?.replaceChildren(...(imageFiles.files ?? []).map((f) => h("option", { value: f.name })));
}

// place: what the fields are for, in the hint ("finale" says they're never shown on the phones).
export function pictureFields(path: string, part: Pictures, place = ""): HTMLElement[] {
  const field = (key: keyof Pictures, label: string): HTMLElement => {
    const id = `b-${path.replaceAll(".", "-")}-${key}`;
    const box = h("div", { class: "builder-picture" },
      h("label", { class: "builder-field", for: id }, h("span", { text: label })),
      h("input", { id, type: "text", list: LIST_ID, autocomplete: "off", spellcheck: "false",
        class: "builder-picture-name", "data-path": `${path}.${key}`, value: part[key] || "",
        placeholder: "Last opp, eller skriv for å søke" }),
      h("img", { class: "builder-picture-preview", alt: "", hidden: true }),
      h("div", { class: "builder-row" },
        h("button", { type: "button", class: "tool", "data-action": "picture-upload", text: "⤒ Last opp bilde" }),
        h("button", { type: "button", class: "tool", "data-action": "picture-clear", text: "Fjern" }),
        h("input", { type: "file", class: "builder-picture-input", hidden: true,
          accept: "image/jpeg,image/png,image/webp,image/gif,.jpg,.jpeg,.png,.webp,.gif" })),
      h("p", { class: "muted builder-picture-status", "aria-live": "polite", hidden: true }));
    showPicture(box);
    return box;
  };
  return [
    field("image", "Bilde med spørsmålet"),
    field("answer_image", "Bilde med svaret"),
    h("p", { class: "muted", text: `JPEG, PNG, WebP eller GIF, maks ${page.maxImageMb} MB. Bildet med svaret erstatter `
      + "bildet med spørsmålet når svaret vises. Bilder lagres snudd riktig vei, mindre og uten GPS-posisjon og "
      + "annen informasjon fra kameraet."
      + (place === "finale" ? " I finalen vises bildene bare på TV-en, ikke på telefonene." : "") }),
  ];
}

const nameInput = (box: Element): HTMLInputElement => must<HTMLInputElement>(".builder-picture-name", box);

function showPicture(box: Element): void {
  const name = nameInput(box).value.trim();
  const img = must<HTMLImageElement>(".builder-picture-preview", box);
  must<HTMLButtonElement>('[data-action="picture-clear"]', box).disabled = !name;
  if (!name || !isImageName(name)) {
    img.hidden = true;
    img.removeAttribute("src");
    return;
  }
  img.onerror = () => { img.hidden = true; };
  img.onload = () => { img.hidden = false; };
  const url = mediaUrl(page.urls.image, name);
  if (img.getAttribute("src") !== url) img.src = url;
}

function setPicture(box: Element, name: string): void {
  const input = nameInput(box);
  input.value = name;
  input.dispatchEvent(new Event("input", { bubbles: true })); // saved like typing
  showPicture(box);
}

function uploadPicture(box: HTMLElement, file: File): void {
  const status = must(".builder-picture-status", box);
  const button = must<HTMLButtonElement>('[data-action="picture-upload"]', box);
  const max = page.maxImageMb;
  if (file.size > max * 1024 * 1024) {
    say(status, `«${file.name}» er ${megabytes(file.size)}. Maks er ${max} MB.`);
    return;
  }
  // The question may be moved, or the editor closed, before the upload is done: keep the object it belongs to.
  const draft = editing();
  const path = (nameInput(box).dataset.path ?? "").split(".");
  const key = path.pop();
  const part = picturesAt(draft.quiz, path.join("."));
  if (!part || (key !== "image" && key !== "answer_image")) return;
  const done = (message: string): void => {
    button.disabled = false;
    say(status, message);
  };
  button.disabled = true;
  say(status, `Laster opp «${file.name}» …`);
  sendFile(page.urls.imageUpload, file, {
    progress: (percent) => say(status, `Laster opp «${file.name}» … ${percent} %`),
    failed: done,
    done: (reply) => {
      if (imageFiles.add(reply.file, 0)) renderImageList();
      if (draft === state.current && box.isConnected) {
        setPicture(box, reply.file);
      } else {
        part[key] = reply.file;
        draft.rev = nextRev(draft);
        draft.updated = new Date().toISOString();
        if (draft === state.current) saveSoon(); else putDraft(draft);
      }
      done(reply.reused ? `«${reply.file}» fantes allerede på serveren, og brukes.`
        : `Lastet opp som «${reply.file}» (${reply.format}).`);
    },
  });
}

export function setupPictures(): void {
  const editor = page.editor;
  editor.append(h("datalist", { id: LIST_ID }));
  imageFiles.settled = renderImageList;

  editor.addEventListener("focusin", (e) => {
    if (targetOf(e)?.matches(".builder-picture-name")) imageFiles.fetch();
  });
  // A name picked from the list, or typed and left: show it.
  editor.addEventListener("change", (e) => {
    const el = targetOf(e);
    const box = el?.matches(".builder-picture-name") ? el.closest(".builder-picture") : null;
    if (box) showPicture(box);
  });
  editor.addEventListener("input", (e) => {
    const el = e.target;
    if (!(el instanceof HTMLInputElement) || !el.matches(".builder-picture-name")) return;
    const box = el.closest(".builder-picture");
    // Picking from the <datalist> fires input with the whole name: show it at once.
    if (box && imageFiles.has(el.value.trim())) showPicture(box);
  });
  editor.addEventListener("click", (e) => {
    const button = targetOf(e)?.closest<HTMLElement>("button[data-action]");
    const box = button?.closest(".builder-picture");
    if (!button || !box) return;
    if (button.dataset.action === "picture-upload") must(".builder-picture-input", box).click();
    if (button.dataset.action === "picture-clear") {
      setPicture(box, "");
      say(must(".builder-picture-status", box), "");
      nameInput(box).focus();
    }
  });
  editor.addEventListener("change", (e) => {
    const input = e.target;
    if (!(input instanceof HTMLInputElement) || !input.classList.contains("builder-picture-input")) return;
    const box = input.closest<HTMLElement>(".builder-picture");
    const file = takeFile(input);
    if (file && box) uploadPicture(box, file);
  });
}
