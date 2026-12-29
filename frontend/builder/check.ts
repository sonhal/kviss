// What is missing: enough to show progress and to stop a save the server would refuse anyway. The
// server's check (schemas.py) stays the authority: it also checks e.g. that an audio file exists.

import { audioFiles, imageFiles } from "./files";
import {
  areaOf, AUDIO_TYPES, coordinates, hasPlace, IMAGE_TYPES, isVideoId, MAX_RADIUS_KM, positive, radiusKm, seconds, youtubeId,
} from "./form";
import type { Form, FormQuestion, Location, Pictures, Problem } from "./types";

type Add = (message: string, ...location: Location) => void;

export const isImageName = (name: string): boolean => IMAGE_TYPES.some((ext) => name.toLowerCase().endsWith(ext));

function checkPictures(part: Pictures, add: Add, ...at: Location): void {
  for (const key of ["image", "answer_image"] as const) {
    const name = (part[key] || "").trim();
    if (!name) continue;
    if (!isImageName(name)) {
      add("Bildet må være JPEG, PNG, WebP eller GIF. Last det opp, så ordnes det.", ...at, key);
    } else if (imageFiles.files && !imageFiles.has(name)) {
      add(`Finner ikke bildet «${name}» på serveren. Velg et fra listen, eller last det opp.`, ...at, key);
    }
  }
}

// What a question with music still lacks to play it.
export function musicMissing(q: FormQuestion): string {
  if (q.source === "youtube" && !isVideoId(youtubeId(q.youtube))) return "lenke";
  return q.source === "audio" && !q.audio.trim() ? "fil" : "";
}

const goodRadius = (q: FormQuestion): boolean => {
  const km = radiusKm(q.radius);
  return typeof km === "number" && km > 0 && km <= MAX_RADIUS_KM;
};

// What a location question still lacks.
export function placeMissing(q: FormQuestion): string {
  if (!hasPlace(q)) return "";
  const at = coordinates(q.place);
  if (!at) return "sted";
  if (!goodRadius(q)) return "avstand";
  const area = areaOf(q.area);
  return !area || (at.lat >= area.south && at.lat <= area.north && at.lng >= area.west && at.lng <= area.east) ? "" : "utsnitt";
}

// What a question still lacks, as the board preview says it.
export function missing(q: FormQuestion): string[] {
  const out: string[] = [];
  if (!positive(q.value)) out.push("poeng");
  if (!q.question.trim()) out.push("spørsmål");
  if (!q.answer.trim()) out.push("svar");
  const music = musicMissing(q);
  if (music) out.push(music === "fil" ? "lydfil" : "YouTube-lenke");
  const place = placeMissing(q);
  if (place) out.push(`${place} på kartet`);
  return out;
}

export const isDone = (q: FormQuestion): boolean => !missing(q).length;

// The problems a save would run into, in Norwegian, with where they are.
export function check(form: Form): Problem[] {
  const found: Problem[] = [];
  const add: Add = (message, ...location) => found.push({ message, location, local: true });
  if (!form.title.trim()) add("Skriv en tittel.", "title");
  if (!form.categories.length) add("Kvissen trenger minst én kategori.");
  form.categories.forEach((cat, ci) => {
    if (!cat.name.trim()) add("Gi kategorien et navn.", "categories", ci, "name");
    if (!cat.questions.length) add("Kategorien trenger minst ett spørsmål.", "categories", ci);
    cat.questions.forEach((q, qi) => {
      const at = ["categories", ci, "questions", qi];
      if (!positive(q.value)) add("Poeng må være et helt tall over 0.", ...at, "value");
      if (!q.question.trim()) add("Skriv spørsmålet.", ...at, "question");
      if (!q.answer.trim()) add("Skriv svaret.", ...at, "answer");
      if (q.source === "youtube" && !isVideoId(youtubeId(q.youtube))) {
        add("Lim inn en YouTube-lenke eller en video-ID.", ...at, "youtube");
      }
      if (q.source === "audio") {
        const name = q.audio.trim();
        if (!name) add("Velg en lydfil.", ...at, "audio");
        else if (!AUDIO_TYPES.some((ext) => name.toLowerCase().endsWith(ext))) {
          add("Lydfilen må være MP3, M4A, AAC eller WAV.", ...at, "audio");
        } else if (audioFiles.files && !audioFiles.has(name)) {
          add(`Finner ikke «${name}» på serveren. Velg en fil fra listen, eller last den opp.`, ...at, "audio");
        }
      }
      if (q.source) {
        const start = seconds(q.start);
        const end = seconds(q.end);
        if (start !== null && typeof start !== "number") {
          add("Start må være sekunder (75) eller minutter og sekunder (1:15).", ...at, "start");
        }
        if (end !== null && typeof end !== "number") {
          add("Slutt må være sekunder (90) eller minutter og sekunder (1:30).", ...at, "end");
        } else if (typeof end === "number" && end <= (typeof start === "number" ? start : 0)) {
          add("Slutt må være etter start.", ...at, "end");
        }
      }
      const place = placeMissing(q);
      if (place === "sted") add("Stedet må være bredde- og lengdegrad, f.eks. 59.9139, 10.7522. Du kan også trykke på kartet.", ...at, "place");
      if (place === "avstand") add(`Skriv hvor mange kilometer unna som er riktig (over 0, maks ${MAX_RADIUS_KM}).`, ...at, "radius");
      if (place === "utsnitt") add("Stedet er utenfor utsnittet spillerne starter med. Velg utsnittet på nytt.", ...at, "area");
      checkPictures(q, add, ...at);
    });
  });
  if (form.finalOn) {
    if (!form.final.category.trim()) add("Skriv finalekategorien.", "final", "category");
    if (!form.final.question.trim()) add("Skriv finalespørsmålet.", "final", "question");
    if (!form.final.answer.trim()) add("Skriv finalesvaret.", "final", "answer");
    checkPictures(form.final, add, "final");
  }
  return found;
}

// ["categories", 0, "questions", 1, "answer"] -> "«Sport», 200"
export function placeOf(form: Form, location: Location): string {
  const [kind, ci, , qi] = location;
  if (kind === "title") return "Tittel";
  if (kind === "final") return "Finale";
  if (kind !== "categories" || typeof ci !== "number") return "";
  const cat = form.categories[ci];
  const name = cat?.name.trim() ? `«${cat.name.trim()}»` : `Kategori ${ci + 1}`;
  if (typeof qi !== "number") return name;
  const q = cat?.questions[qi];
  return `${name}, ${q && positive(q.value) ? q.value.trim() : `spørsmål ${qi + 1}`}`;
}
