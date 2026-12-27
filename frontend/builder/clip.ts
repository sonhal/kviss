// Testing a clip: ▶ Test plays it as the question screen will, from Start, stopping at Slutt.
// One clip at a time. YouTube plays in the same invisible player as in the game (the embed shows
// the title), so a video the owner won't allow outside YouTube fails here too, with the same
// message. Audio files come from /files/audio/, which serves any file in the media folder: /files/games/
// only serves the files of the game on the TV.

import { h, must, say } from "./dom";
import { mediaUrl } from "./files";
import { isVideoId, questionAt, seconds, youtubeId } from "./form";
import { editing, page } from "./page";
import { mmss } from "./text";

// The same messages as on the question screen (app.js).
const YOUTUBE_ERRORS: Record<number, string> = {
  2: "Ugyldig YouTube-ID.",
  5: "YouTube-videoen kan ikke spilles i nettleseren.",
  100: "YouTube-videoen finnes ikke eller er privat.",
  101: "Eieren tillater ikke at denne videoen spilles utenfor YouTube.",
  150: "Eieren tillater ikke at denne videoen spilles utenfor YouTube.",
};

interface Player {
  play(): void;
  stop(): void;
  time(): number;
  playing(): boolean;
  fail?: (message: string) => void;
}

interface Clip {
  question: Element;
  button: HTMLElement;
  status: HTMLElement;
  player: Player;
  timer?: number;
  startCheck?: number;
}

let clip: Clip | null = null; // the clip playing

export function stopClip(message = ""): void {
  if (!clip) return;
  const stopped = clip;
  clip = null;
  clearInterval(stopped.timer);
  clearTimeout(stopped.startCheck);
  stopped.player.stop();
  stopped.button.textContent = "▶ Test";
  say(stopped.status, message);
}

// Stop the clip if it is this question's: its source or file is about to change.
export function stopClipOf(question: Element | null): void {
  if (clip && clip.question === question) stopClip();
}

export function testClip(question: HTMLElement): void {
  const button = must(".builder-test", question);
  const status = must(".builder-preview", question);
  if (clip?.button === button) {
    stopClip();
    return;
  }
  stopClip();
  const q = questionAt(editing().quiz, question.dataset.loc ?? "");
  if (!q) return;
  const start = seconds(q.start) ?? 0;
  const end = seconds(q.end);
  if (typeof start !== "number") return say(status, "Start må være sekunder (75) eller minutter og sekunder (1:15).");
  if (end !== null && typeof end !== "number") {
    return say(status, "Slutt må være sekunder (90) eller minutter og sekunder (1:30).");
  }
  if (end !== null && end <= start) return say(status, "Slutt må være etter start.");
  const id = youtubeId(q.youtube);
  if (q.source === "youtube" && !isVideoId(id)) return say(status, "Lim inn en YouTube-lenke eller en video-ID først.");
  if (q.source === "audio" && !q.audio.trim()) return say(status, "Skriv filnavnet først.");

  // Errors arrive later; only the clip that caused them may stop.
  const fail = (message: string): void => {
    if (clip === playing) stopClip(message);
  };
  const playing: Clip = {
    question, button, status,
    player: q.source === "youtube" ? youtubeClip(id, start, fail) : audioClip(q.audio.trim(), start, fail),
  };
  clip = playing;
  button.textContent = "■ Stopp";
  say(status, "Laster …");
  playing.timer = window.setInterval(() => {
    if (clip !== playing || !playing.player.playing()) return;
    const t = playing.player.time();
    if (end !== null && t >= end) {
      stopClip(`Ferdig: spilte ${mmss(start)}–${mmss(end)} (${mmss(end - start)}).`);
      return;
    }
    say(status, `▶ ${mmss(t)}${end !== null ? ` · stopper ved ${mmss(end)}` : " · spiller til slutten"}`);
  }, 200);
  // Browsers may block playback; say so instead of waiting silently.
  playing.startCheck = window.setTimeout(() => {
    if (clip === playing && !playing.player.playing()) stopClip("Starter ikke? Trykk ▶ Test igjen.");
  }, 6000);
  playing.player.play();
}

function audioClip(name: string, start: number, fail: (message: string) => void): Player {
  // #t= starts the first play at `start`, even before the file has loaded (iPhone).
  const el = new Audio(`${mediaUrl(page.urls.audio, name)}#t=${start}`);
  el.addEventListener("error", () => fail(`Fant ikke lydfilen «${name}» i media-mappen på serveren.`));
  el.addEventListener("ended", () => fail("Ferdig: spilte til slutten av lydfilen."));
  return {
    play: () => {
      el.play().catch((e: unknown) => {
        if (!(e instanceof DOMException && e.name === "AbortError")) fail("Lyden startet ikke. Trykk ▶ Test igjen.");
      });
    },
    stop: () => el.pause(),
    time: () => el.currentTime,
    playing: () => !el.paused && el.currentTime > 0,
  };
}

// One hidden YouTube player for the page, made the first time a YouTube clip is tested.
let youtubePlayer: Promise<YT.Player> | null = null;

function loadYouTube(): Promise<YT.Player> {
  youtubePlayer ??= new Promise((resolve, reject) => {
    const create = (): void => {
      const spot = h("div");
      document.body.append(h("div", { class: "music-yt", "aria-hidden": "true" }, spot));
      const player: YT.Player = new YT.Player(spot, {
        host: "https://www.youtube-nocookie.com",
        width: 200,
        height: 200,
        playerVars: { controls: 0, disablekb: 1, fs: 0, rel: 0, playsinline: 1, iv_load_policy: 3, origin: location.origin },
        events: {
          onReady: () => resolve(player),
          onError: (e) => clip?.player.fail?.(YOUTUBE_ERRORS[e.data] ?? `YouTube-feil ${e.data}.`),
        },
      });
    };
    if (window.YT?.Player) {
      create();
      return;
    }
    const previous = window.onYouTubeIframeAPIReady;
    window.onYouTubeIframeAPIReady = () => {
      previous?.();
      create();
    };
    const script = h("script", { src: "https://www.youtube.com/iframe_api" });
    script.onerror = () => {
      youtubePlayer = null; // try again next time
      reject(new Error("no YouTube"));
    };
    document.head.append(script);
  });
  return youtubePlayer;
}

function youtubeClip(id: string, start: number, fail: (message: string) => void): Player {
  let player: YT.Player | null = null;
  let stopped = false;
  const playerState = (): number => player?.getPlayerState() ?? -1;
  return {
    fail,
    play: () => {
      loadYouTube().then((p) => {
        if (stopped) return;
        player = p;
        p.loadVideoById({ videoId: id, startSeconds: start });
      }, () => fail("Fikk ikke kontakt med YouTube."));
    },
    stop: () => {
      stopped = true;
      player?.stopVideo();
    },
    time: () => player?.getCurrentTime() || 0,
    playing: () => {
      if (playerState() === YT.PlayerState.ENDED) fail("Ferdig: spilte til slutten av videoen.");
      return playerState() === YT.PlayerState.PLAYING;
    },
  };
}
