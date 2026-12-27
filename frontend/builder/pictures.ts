// Pictures: a question (and the final) can show a picture with the question and another with the answer.
// Each is shown as the TV will show it, and is the name of a file in the media folder: a new one, which
// 📁 Last opp sends to POST /api/media/bilde, or one picked by sight under Velg lagret (GET /api/media/bilde). The server turns
// an upload the right way up, scales it down and stores it without the camera's metadata (images.py).

import { changed, saveSoon } from "./autosave";
import { isImageName } from "./check";
import { choice, h, must, say, targetOf } from "./dom";
import { nextRev, putDraft } from "./drafts";
import { imageFiles, mediaUrl } from "./files";
import { picturesAt } from "./form";
import { editing, page, state } from "./page";
import { partOf } from "./part";
import { matches, MAX_OPTIONS } from "./picker";
import { refreshQuestion } from "./render";
import { megabytes } from "./text";
import type { FormFinal, FormQuestion, Pictures } from "./types";
import { sendFile, takeFile } from "./upload";

type Key = keyof Pictures;
const SIDES: { key: Key; tab: string; title: string; field: string }[] = [
  { key: "image", tab: "Spørsmålet", title: "Når spørsmålet vises", field: "Bilde med spørsmålet" },
  { key: "answer_image", tab: "Svaret", title: "Når svaret vises", field: "Bilde med svaret" },
];
const isKey = (key: string | undefined): key is Key => key === "image" || key === "answer_image";

// What goes in a .builder-part. side: the one a phone shows first, where there is only room for one at a time;
// without it, both are always shown.
export function pictureFields(path: string, part: FormQuestion | FormFinal, side?: Key): HTMLElement[] {
  const box = ({ key, title, field }: (typeof SIDES)[number]): HTMLElement =>
    h("div", { class: "builder-picture", "data-key": key, "data-loc": `${path}.${key}`, role: "group", "aria-label": field },
      h("strong", { text: title }),
      h("div", { class: "builder-tv" },
        h("span", { class: "builder-tv-place" }),
        h("span", { class: "builder-tv-question" }),
        key === "answer_image" ? h("span", { class: "builder-tv-answer" }) : null,
        h("img", { class: "builder-picture-preview", alt: "", hidden: true })),
      h("p", { class: "muted builder-picture-name" }, `${field}: `, h("span")),
      h("div", { class: "actions" },
        h("button", { type: "button", class: "tool", "data-action": "picture-upload", text: "📁 Last opp" }),
        h("button", { type: "button", class: "tool", "data-action": "picture-pick", "aria-expanded": "false", text: "Velg lagret" }),
        h("button", { type: "button", class: "tool", "data-action": "picture-clear", text: "Fjern" }),
        h("input", { type: "file", class: "builder-picture-input", hidden: true,
          accept: "image/jpeg,image/png,image/webp,image/gif,.jpg,.jpeg,.png,.webp,.gif" })),
      h("p", { class: "muted builder-picture-status", "aria-live": "polite", hidden: true }));
  const pair = h("div", { class: "builder-picture-pair", "data-side": side }, ...SIDES.map(box));
  const out = [
    side ? h("div", { class: "choices builder-sides", role: "radiogroup", "aria-label": "Hvilket bilde" },
      ...choice("builder-side", SIDES.map(({ key, tab }) => ({ value: key, text: tab })), side)) : null,
    pair,
    h("div", { class: "builder-pick", hidden: true },
      h("label", { class: "builder-field" }, h("span"),
        h("input", { type: "text", class: "builder-pick-search", autocomplete: "off", placeholder: "Søk i bildene på serveren" })),
      h("p", { class: "muted builder-pick-note", "aria-live": "polite" }),
      h("div", { class: "builder-pick-files" })),
    h("p", { class: "muted builder-picture-help", text: "Svarbildet tar plassen til spørsmålsbildet når svaret vises. Begge er "
      + `valgfrie.${side ? "" : " I finalen vises bildene bare på TV-en, ikke på telefonene."} JPEG, PNG, WebP eller GIF, `
      + `maks ${page.maxImageMb} MB. Posisjon og annen informasjon fra kameraet blir fjernet.` }),
  ].filter((el) => el !== null);
  showPictures(pair, path, part);
  return out;
}

export function showSide(within: HTMLElement, side: string): void {
  must(".builder-picture-pair", within).dataset.side = side;
  closePick(must(".builder-part", within));
}

// Both screens, as they are now: the answer's shows the question's picture when it has none of its own.
function showPictures(pair: HTMLElement, path: string, part: FormQuestion | FormFinal): void {
  const [, ci] = path.split(".");
  const name = "category" in part ? part.category.trim() || "Finale"
    : `${editing().quiz.categories[Number(ci)]?.name.trim() || `Kategori ${Number(ci) + 1}`} · ${part.value.trim() || "–"}`;
  for (const { key } of SIDES) {
    const box = must(`[data-key="${key}"]`, pair);
    const own = part[key].trim();
    const shown = own || (key === "answer_image" ? part.image.trim() : "");
    must(".builder-tv-place", box).textContent = name;
    must(".builder-tv-question", box).textContent = part.question.trim() || "Spørsmålet mangler";
    if (key === "answer_image") must(".builder-tv-answer", box).textContent = part.answer.trim() || "Svaret mangler";
    must(".builder-picture-name span", box).textContent = own || (shown ? "Ingen. Spørsmålsbildet blir stående." : "Ingen");
    must('[data-action="picture-clear"]', box).hidden = !own;
    const img = must<HTMLImageElement>(".builder-picture-preview", box);
    if (!shown || !isImageName(shown)) {
      img.hidden = true;
      img.removeAttribute("src");
      continue;
    }
    img.onerror = () => { img.hidden = true; };
    img.onload = () => { img.hidden = false; };
    const url = mediaUrl(page.urls.image, shown);
    if (img.getAttribute("src") !== url) img.src = url;
  }
}

// The final's screens follow what is typed beside them.
export function refreshFinalPictures(): void {
  const { final } = editing().quiz;
  const pair = partOf(final)?.querySelector<HTMLElement>(".builder-picture-pair");
  if (pair) showPictures(pair, "final", final);
}

interface Place {
  el: HTMLElement; // the .builder-part
  path: string;
  part: FormQuestion | FormFinal;
}

function placeOf(within: Element | null): Place | null {
  const el = within?.closest<HTMLElement>(".builder-part");
  const path = el?.dataset.loc ?? "";
  const part = picturesAt(editing().quiz, path);
  return el && part ? { el, path, part } : null;
}

function setPicture({ el, path, part }: Place, key: Key, name: string): void {
  part[key] = name;
  showPictures(must(".builder-picture-pair", el), path, part);
  refreshQuestion(part, key);
}

// --- Velg lagret: the pictures on the server ---

const pickButton = (el: HTMLElement, key: string): HTMLElement => must(`[data-key="${key}"] [data-action="picture-pick"]`, el);

function closePick(el: HTMLElement): void {
  must(".builder-pick", el).hidden = true;
  el.querySelectorAll('[data-action="picture-pick"]').forEach((b) => b.setAttribute("aria-expanded", "false"));
}

function openPick({ el }: Place, key: Key): void {
  const pick = must(".builder-pick", el);
  const same = !pick.hidden && pick.dataset.key === key;
  closePick(el);
  if (same) return;
  pick.dataset.key = key;
  pick.hidden = false;
  pickButton(el, key).setAttribute("aria-expanded", "true");
  must(".builder-field span", pick).textContent = key === "image" ? "Velg bilde med spørsmålet" : "Velg bilde med svaret";
  const search = must<HTMLInputElement>(".builder-pick-search", pick);
  search.value = "";
  imageFiles.fetch();
  renderPick(el);
  search.focus({ preventScroll: true });
  pick.scrollIntoView({ block: "nearest" });
}

function renderPick(el: HTMLElement): void {
  const place = placeOf(el);
  const pick = must(".builder-pick", el);
  const key = pick.dataset.key;
  if (!place || !isKey(key)) return;
  const note = must(".builder-pick-note", pick);
  const list = must(".builder-pick-files", pick);
  const files = imageFiles.files;
  if (!files) {
    say(note, imageFiles.failed ? "Fikk ikke hentet bildene. Prøv igjen, eller last opp et." : "Henter bilder …");
    list.replaceChildren();
    return;
  }
  const found = matches(files, must<HTMLInputElement>(".builder-pick-search", pick).value);
  const shown = found.slice(0, MAX_OPTIONS);
  say(note, !files.length ? "Ingen bilder på serveren ennå. Last opp et." : !found.length ? "Ingen treff."
    : found.length > shown.length ? `Viser ${shown.length} av ${found.length}. Skriv mer for å finne resten.` : "");
  list.replaceChildren(...shown.map(({ file }) =>
    h("button", { type: "button", class: "builder-pick-file", "data-action": "picture-choose", "data-name": file.name,
      "aria-pressed": String(place.part[key] === file.name) },
    h("img", { src: mediaUrl(page.urls.image, file.name), alt: "", loading: "lazy" }), h("span", { text: file.name }))));
}

// --- uploading ---

function uploadPicture({ el, part }: Place, key: Key, file: File): void {
  const box = must(`[data-key="${key}"]`, el);
  const status = must(".builder-picture-status", box);
  const max = page.maxImageMb;
  if (file.size > max * 1024 * 1024) {
    say(status, `«${file.name}» er ${megabytes(file.size)}. Maks er ${max} MB.`);
    return;
  }
  // The question may be moved, or the popup or the editor closed, before the upload is done: keep the object it
  // belongs to, and look up where it is shown when the answer comes.
  const draft = editing();
  const done = (message: string): void => {
    const now = draft === state.current ? partOf(part)?.querySelector<HTMLElement>(`[data-key="${key}"]`) : null;
    if (!now) return;
    must<HTMLButtonElement>('[data-action="picture-upload"]', now).disabled = false;
    say(must(".builder-picture-status", now), message);
  };
  must<HTMLButtonElement>('[data-action="picture-upload"]', box).disabled = true;
  say(status, `Laster opp «${file.name}» …`);
  sendFile(page.urls.imageUpload, file, {
    progress: (percent) => say(status, `Laster opp «${file.name}» … ${percent} %`),
    failed: done,
    done: (reply) => {
      imageFiles.add(reply.file, 0); // the server scales it down: its size is not known here
      part[key] = reply.file;
      draft.rev = nextRev(draft);
      if (draft === state.current) {
        const place = placeOf(partOf(part));
        if (place) setPicture(place, key, reply.file); else refreshQuestion(part, key);
        saveSoon();
      } else {
        draft.updated = new Date().toISOString();
        putDraft(draft);
      }
      done(reply.reused ? `«${reply.file}» fantes allerede på serveren, og brukes.`
        : `Lastet opp som «${reply.file}» (${reply.format}).`);
    },
  });
}

export function setupPictures(): void {
  const editor = page.editor;
  imageFiles.settled = () => {
    editor.querySelectorAll<HTMLElement>(".builder-part").forEach((el) => {
      if (el.querySelector(".builder-pick:not([hidden])")) renderPick(el);
    });
  };
  editor.addEventListener("click", (e) => {
    const button = targetOf(e)?.closest<HTMLElement>("button[data-action]");
    const place = button?.dataset.action?.startsWith("picture-") ? placeOf(button) : null;
    if (!button || !place) return;
    const box = button.closest<HTMLElement>(".builder-picture");
    const key = box?.dataset.key ?? button.closest<HTMLElement>(".builder-pick")?.dataset.key;
    if (!isKey(key)) return;
    const status = must(`[data-key="${key}"] .builder-picture-status`, place.el);
    switch (button.dataset.action) {
      case "picture-upload":
        must(`[data-key="${key}"] .builder-picture-input`, place.el).click();
        break;
      case "picture-pick":
        openPick(place, key);
        break;
      case "picture-choose":
        setPicture(place, key, button.dataset.name ?? "");
        say(status, "");
        changed();
        closePick(place.el);
        pickButton(place.el, key).focus();
        break;
      case "picture-clear":
        setPicture(place, key, "");
        say(status, "");
        changed();
        pickButton(place.el, key).focus();
    }
  });
  editor.addEventListener("input", (e) => {
    const el = targetOf(e);
    const part = el?.matches(".builder-pick-search") ? el.closest<HTMLElement>(".builder-part") : null;
    if (part) renderPick(part);
  });
  editor.addEventListener("change", (e) => {
    const input = e.target;
    if (!(input instanceof HTMLInputElement) || !input.classList.contains("builder-picture-input")) return;
    const key = input.closest<HTMLElement>(".builder-picture")?.dataset.key;
    const place = placeOf(input);
    const file = takeFile(input);
    if (file && place && isKey(key)) uploadPicture(place, key, file);
  });
}
