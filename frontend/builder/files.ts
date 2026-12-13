// The audio files and pictures in the server's media folder (GET /lag/lyd, GET /lag/bilde),
// fetched when first needed and again at most once a minute.

import { getJson } from "./dom";
import { page } from "./page";
import type { MediaFile } from "./types";

export class MediaList {
  files: MediaFile[] | null = null; // once fetched
  failed = false; // the last fetch failed, and there is no list
  settled: () => void = () => {}; // after each fetch, to show the list again
  private pending: Promise<void> | null = null;
  private fetched = 0;

  constructor(private readonly url: () => string) {}

  fetch(): void {
    if (this.pending || (this.files && Date.now() - this.fetched < 60_000)) return;
    this.pending = getJson<MediaFile[]>(this.url())
      .then((files) => {
        this.files = files;
        this.failed = false;
        this.fetched = Date.now();
      }, () => {
        this.failed = !this.files;
      })
      .finally(() => {
        this.pending = null;
        this.settled();
      });
  }

  has(name: string): boolean {
    return Boolean(this.files?.some((f) => f.name === name));
  }

  // A file just uploaded, so it can be found before the list is fetched again. Whether it was new.
  add(name: string, size: number): boolean {
    if (!this.files || this.has(name)) return false;
    this.files.push({ name, size, modified: new Date().toISOString(), quizzes: [] });
    this.files.sort((a, b) => a.name.localeCompare(b.name, "nb"));
    return true;
  }
}

export const audioFiles = new MediaList(() => page.urls.audioList);
export const imageFiles = new MediaList(() => page.urls.imageList);

// A file in the media folder, as /lag/lyd/ and /lag/bilde/ serve it.
export const mediaUrl = (base: string, name: string): string => base + name.split("/").map(encodeURIComponent).join("/");
