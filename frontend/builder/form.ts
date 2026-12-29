// The form: the quiz as the inputs hold it. Every value is the text in its input, so a half-typed
// number survives a reload. toQuiz turns it into quiz JSON for the server.

import type { Area } from "../map/base";
import type {
  Form, FormCategory, FormFinal, FormQuestion, MusicSource, Pictures, Quiz, QuizFinal, QuizIn, QuizQuestion, QuizQuestionIn,
  Typed,
} from "./types";

export const MAX_CATEGORIES = 12;
export const MAX_QUESTIONS = 20;
export const MAX_RADIUS_KM = 5000;
export const AUDIO_TYPES = [".mp3", ".m4a", ".aac", ".wav"];
export const IMAGE_TYPES = [".jpg", ".jpeg", ".png", ".webp", ".gif"];

const PICTURE_KEYS = ["image", "answer_image"] as const;

export const blankQuestion = (value?: number): FormQuestion => ({
  value: value ? String(value) : "", question: "", answer: "",
  source: "", youtube: "", audio: "", start: "", end: "", image: "", answer_image: "",
  place: "", radius: "", area: "",
});

// No questions: the editor always shows an empty row after the last one, which is then the first question (render.ts).
export const blankCategory = (): FormCategory => ({ name: "", questions: [] });

// Nothing is filled in but, maybe, the points.
export const isBlank = (q: FormQuestion): boolean =>
  ![q.question, q.answer, q.youtube, q.audio, q.image, q.answer_image, q.place].some((v) => v.trim());

export const areaText = (a: Partial<Area>): string => [a.south, a.west, a.north, a.east].join(", ");

// The text of areaText -> the area. Only the map's buttons write it, so anything else means the whole world.
export function areaOf(value: string): Area | null {
  const [south, west, north, east] = value.split(", ").map(Number);
  if (south === undefined || west === undefined || north === undefined || east === undefined) return null;
  return [south, west, north, east].every(Number.isFinite) ? { south, west, north, east } : null;
}

const text = (v: unknown): string => (v == null ? "" : String(v));

export const fromQuestion = (q: QuizQuestionIn): FormQuestion => ({
  value: text(q.value), question: text(q.question), answer: text(q.answer),
  source: q.youtube ? "youtube" : q.audio ? "audio" : "",
  youtube: text(q.youtube), audio: text(q.audio), start: text(q.start), end: text(q.end),
  image: text(q.image), answer_image: text(q.answer_image),
  place: q.location ? `${text(q.location.lat)}, ${text(q.location.lng)}` : "", radius: text(q.location?.radius_km),
  area: q.location?.area ? areaText(q.location.area) : "",
});

export function fromQuiz(quiz: QuizIn): Form {
  const final = quiz.final ?? undefined;
  return {
    title: text(quiz.title),
    slug: text(quiz.slug),
    categories: (quiz.categories ?? [blankCategory()]).map((c) => ({
      name: text(c.name),
      questions: (c.questions ?? []).map(fromQuestion),
    })),
    finalOn: Boolean(quiz.final),
    final: {
      category: text(final?.category), question: text(final?.question), answer: text(final?.answer),
      image: text(final?.image), answer_image: text(final?.answer_image),
    },
  };
}

export const blankForm = (): Form => fromQuiz({});

// Drafts from before pictures or locations existed lack their fields, and older ones have players, which quizzes no longer do.
export function upgradeForm(form: Form & { players?: string }): Form {
  delete form.players;
  const parts: Partial<Pictures>[] = [...form.categories.flatMap((c) => c.questions), form.final];
  for (const part of parts) {
    part.image ??= "";
    part.answer_image ??= "";
  }
  const questions: Partial<FormQuestion>[] = form.categories.flatMap((c) => c.questions);
  for (const q of questions) {
    q.place ??= "";
    q.radius ??= "";
    q.area ??= "";
  }
  return form;
}

export const hasMusic = (q: FormQuestion): boolean => Boolean(q.source && q[q.source]?.trim());

export const hasPicture = (part: Partial<Pictures>): boolean => Boolean(part.image?.trim() || part.answer_image?.trim());

export const hasPlace = (q: FormQuestion): boolean => Boolean(q.place.trim());

// "59.9139, 10.7522", as maps give it when a place is copied -> the place, or null if it isn't one.
export function coordinates(value: string): { lat: number; lng: number } | null {
  const m = /^\s*(-?\d+(?:\.\d+)?)\s*[,; ]\s*(-?\d+(?:\.\d+)?)\s*$/.exec(value);
  if (!m) return null;
  const [lat, lng] = [Number(m[1]), Number(m[2])];
  return Math.abs(lat) <= 90 && Math.abs(lng) <= 180 ? { lat, lng } : null;
}

// "50" or "2,5" kilometres. Empty means left out.
export function radiusKm(value: string): Typed | null {
  value = value.trim().replace(",", ".");
  if (!value) return null;
  return /^\d+(\.\d+)?$/.test(value) ? Number(value) : value;
}

// The picture fields that are filled in, as the quiz names them.
function withPictures<T extends Partial<Pictures>>(out: T, part: Pictures): T {
  for (const key of PICTURE_KEYS) {
    const name = part[key].trim();
    if (name) out[key] = name;
  }
  return out;
}

// A whole number, or what was typed (the server then says what's wrong with it).
export function wholeNumber(value: string): Typed | null {
  value = value.trim();
  if (!value) return null;
  return /^-?\d+$/.test(value) ? Number(value) : value;
}

export const positive = (value: string): boolean => {
  const n = wholeNumber(value);
  return typeof n === "number" && Number.isInteger(n) && n > 0 && n <= 1_000_000;
};

// Seconds into a clip: "75", "42.5" or "1:15". Empty means left out.
export function seconds(value: string): Typed | null {
  value = value.trim().replace(",", ".");
  if (!value) return null;
  if (/^\d+(\.\d+)?$/.test(value)) return Number(value);
  const m = /^(\d+):([0-5]?\d(\.\d+)?)$/.exec(value);
  return m ? Number(m[1]) * 60 + Number(m[2]) : value;
}

export const isVideoId = (value: string): boolean => /^[\w-]{11}$/.test(value);

// A pasted YouTube link becomes the 11-character video ID the quiz needs.
export function youtubeId(value: string): string {
  value = value.trim();
  if (isVideoId(value)) return value;
  try {
    const url = new URL(value.includes("://") ? value : `https://${value}`);
    const id = url.hostname.endsWith("youtu.be")
      ? url.pathname.slice(1)
      : url.searchParams.get("v") || /^\/(?:shorts|embed|live)\/([^/]+)/.exec(url.pathname)?.[1];
    if (id && isVideoId(id)) return id;
  } catch {
    // not a link: leave it for the server to explain
  }
  return value;
}

export function toQuiz(form: Form): Quiz {
  const quiz: Quiz = { title: form.title, categories: [] };
  if (form.slug) quiz.slug = form.slug;
  quiz.categories = form.categories.map((c) => ({
    name: c.name,
    questions: c.questions.map((q) => {
      const out: QuizQuestion = { value: wholeNumber(q.value), question: q.question, answer: q.answer };
      if (q.source === "youtube") out.youtube = youtubeId(q.youtube);
      if (q.source === "audio") out.audio = q.audio.trim();
      if (q.source) {
        const start = seconds(q.start);
        const end = seconds(q.end);
        if (start !== null) out.start = start;
        if (end !== null) out.end = end;
      }
      if (hasPlace(q)) {
        const at = coordinates(q.place);
        const area = areaOf(q.area);
        out.location = at ? { ...at, radius_km: radiusKm(q.radius), ...(area && { area }) } : q.place.trim();
      }
      return withPictures(out, q);
    }),
  }));
  if (form.finalOn) {
    const { category, question, answer } = form.final;
    quiz.final = withPictures<QuizFinal>({ category, question, answer }, form.final);
  }
  return quiz;
}

export const isSource = (value: string): value is MusicSource => value === "" || value === "youtube" || value === "audio";

// --- paths: "categories.0.questions.2.value" names form.categories[0].questions[2].value ---
// The inputs carry their path in data-path, and the boxes around them in data-loc.

// Set what the input at the path holds. Paths come from the page's own inputs.
export function setPath(form: Form, path: string, value: string | boolean): void {
  const keys = path.split(".");
  const last = keys.pop();
  let obj: unknown = form;
  for (const key of keys) obj = (obj as Record<string, unknown>)[key];
  if (last === undefined || typeof obj !== "object" || obj === null) throw new Error(`kviss: no field ${path}`);
  (obj as Record<string, unknown>)[last] = value;
}

export function getPath(form: Form, path: string): unknown {
  let obj: unknown = form;
  for (const key of path.split(".")) {
    if (typeof obj !== "object" || obj === null) return undefined;
    obj = (obj as Record<string, unknown>)[key];
  }
  return obj;
}

// "categories.0.questions.2" -> that question
export function questionAt(form: Form, loc: string): FormQuestion | undefined {
  const m = /^categories\.(\d+)\.questions\.(\d+)$/.exec(loc);
  return m ? form.categories[Number(m[1])]?.questions[Number(m[2])] : undefined;
}

// "final" or a question's path -> what its pictures belong to
export function picturesAt(form: Form, loc: string): FormQuestion | FormFinal | undefined {
  return loc === "final" ? form.final : questionAt(form, loc);
}
