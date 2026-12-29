// The shapes the builder works with: the form as its inputs hold it, the drafts in localStorage,
// and the JSON the server sends and takes.

import type { Area } from "../map/base";

// --- the form (see form.ts): every value is the text in its input ---

export type MusicSource = "" | "youtube" | "audio";

export interface Pictures {
  image: string;
  answer_image: string;
}

export interface FormQuestion extends Pictures {
  value: string;
  question: string;
  answer: string;
  source: MusicSource;
  youtube: string;
  audio: string;
  start: string;
  end: string;
  place: string; // the right place on the map, "59.9139, 10.7522"; empty: not a location question
  radius: string; // km
  area: string; // where the players' map starts, "south, west, north, east"; empty: the whole world
}

export interface FormCategory {
  name: string;
  questions: FormQuestion[];
}

export interface FormFinal extends Pictures {
  category: string;
  question: string;
  answer: string;
}

export interface Form {
  title: string;
  slug: string;
  categories: FormCategory[];
  finalOn: boolean;
  final: FormFinal;
}

// --- drafts in localStorage (see drafts.ts) ---

export interface ImportNote {
  slug: string;
  title: string;
  what: string;
  at: string;
}

export interface Draft {
  id: string;
  origin: string | null; // the slug of the stored quiz it was opened from
  originTitle: string | null;
  copyOf?: string; // the title of the quiz it is a copy of
  updated: string; // ISO time
  rev?: number; // count of edits: tells a save apart from edits made while it was on its way
  quiz: Form;
  imports?: ImportNote[]; // only in the draft: the quiz schema has no place for it
}

// --- quiz JSON (schemas.py) ---

// A quiz as the server stores it, read loosely: older files may leave fields out.
export interface QuizQuestionIn {
  value?: unknown;
  question?: unknown;
  answer?: unknown;
  youtube?: unknown;
  audio?: unknown;
  start?: unknown;
  end?: unknown;
  image?: unknown;
  answer_image?: unknown;
  location?: { lat?: unknown; lng?: unknown; radius_km?: unknown; area?: Partial<Area> | null } | null;
}

export interface QuizIn {
  title?: unknown;
  slug?: unknown;
  categories?: { name?: unknown; questions?: QuizQuestionIn[] }[];
  final?: { category?: unknown; question?: unknown; answer?: unknown; image?: unknown; answer_image?: unknown } | null;
}

// A stored quiz: GET /api/quizzes/<slug>, and the one /kviss/rediger/<slug> opens.
export interface StoredQuiz extends QuizIn {
  slug: string;
  title: string;
}

// What a value turns into: a number, or the text typed, for the server to explain.
export type Typed = number | string;

export interface QuizQuestion {
  value: Typed | null;
  question: string;
  answer: string;
  youtube?: string;
  audio?: string;
  start?: Typed;
  end?: Typed;
  image?: string;
  answer_image?: string;
  location?: { lat: number; lng: number; radius_km: Typed | null; area?: Area } | string; // text: not a place, for the server to explain
}

export interface QuizFinal {
  category: string;
  question: string;
  answer: string;
  image?: string;
  answer_image?: string;
}

// The quiz a save sends (see toQuiz).
export interface Quiz {
  title: string;
  slug?: string;
  categories: { name: string; questions: QuizQuestion[] }[];
  final?: QuizFinal;
}

// --- problems: from the check before saving, or from the server ---

// ["categories", 0, "questions", 1, "answer"]
export type Location = (string | number)[];

export interface Problem {
  message: string;
  location: Location;
  local: boolean; // found here, so its message doesn't say where it is
}

// --- other replies ---

// GET /api/media/lyd and GET /api/media/bilde
export interface MediaFile {
  name: string;
  size: number;
  modified: string;
  quizzes: string[];
}

// GET /api/questions
export interface BankQuestion {
  quiz: { slug: string; title: string };
  category: string;
  category_index: number | null; // null: the final
  final: boolean;
  question: QuizQuestionIn;
}

// POST /api/media/lyd and POST /api/media/bilde
export interface UploadReply {
  file: string;
  format: string;
  reused: boolean;
}

// POST /api/quizzes?mode=editor
export interface SaveReply {
  slug: string;
  title: string;
  created: boolean;
  start: string;
  edit: string;
}

export interface SaveRefusal {
  error?: string;
  problems?: { message: string; location?: Location }[];
  conflict?: { slug: string; title: string };
}
