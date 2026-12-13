// Sending a file to the media folder. XHR rather than fetch, for the progress: a song is several
// MB, and phones upload slowly.

import type { UploadReply } from "./types";

export interface UploadHandlers {
  progress: (percent: number) => void;
  done: (reply: UploadReply) => void;
  failed: (message: string) => void;
}

export function sendFile(url: string, file: File, on: UploadHandlers): void {
  const body = new FormData();
  body.append("file", file);
  const xhr = new XMLHttpRequest();
  xhr.open("POST", url);
  xhr.responseType = "json";
  xhr.upload.addEventListener("progress", (e) => {
    if (e.lengthComputable) on.progress(Math.round((e.loaded / e.total) * 100));
  });
  xhr.addEventListener("error", () => on.failed("Fikk ikke kontakt med serveren. Prøv igjen."));
  xhr.addEventListener("load", () => {
    const reply = xhr.response as (UploadReply & { error?: string }) | null;
    if ((xhr.status !== 200 && xhr.status !== 201) || !reply) {
      on.failed(reply?.error || `Opplastingen feilet (HTTP ${xhr.status}).`);
      return;
    }
    on.done(reply);
  });
  xhr.send(body);
}

// The file chosen in a file input, which is then emptied: choosing the same file again fires change again.
export function takeFile(input: HTMLInputElement): File | null {
  const file = input.files?.[0] ?? null;
  input.value = "";
  return file;
}
