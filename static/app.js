// Progressive enhancement: every feature here is optional. Without this file
// the app still works through plain links and form posts.
(() => {
  "use strict";

  const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;

  // --- Background music: tell the page around this one (playlist.js) what is shown --
  if (parent !== window) {
    try { parent.kvissMusic?.show(window); } catch (_) { /* framed by another site */ }
  }

  // --- Keep the phone awake while the page is open --------------------------
  // The Wake Lock API needs HTTPS, and the lock is dropped whenever the page is hidden, so request it
  // again each time the page becomes visible. Safari on iPhone refuses a request that doesn't come from a
  // tap, so every tap asks too while there is no lock. Nothing else needs a tap on the host view, so it
  // shows a button as long as the screen may turn off.
  if ("wakeLock" in navigator) {
    const button = document.querySelector("[data-keep-awake]");
    let lock = null;
    let asking = false;
    const keepAwake = async () => {
      if (lock || asking || document.visibilityState !== "visible") return;
      asking = true;
      try {
        const got = await navigator.wakeLock.request("screen");
        if (!got.released) {
          lock = got;
          got.addEventListener("release", () => {
            lock = null;
            if (button) button.hidden = false;
            // The system can also take it while the page is showing (low battery): try again in a while.
            setTimeout(keepAwake, 5000);
          });
        }
      } catch (_) { /* refused: the next tap asks again */ }
      asking = false;
      if (button) button.hidden = !!lock;
    };
    keepAwake();
    document.addEventListener("visibilitychange", keepAwake);
    ["touchend", "click", "keydown"].forEach((type) => document.addEventListener(type, keepAwake));
  }

  // --- Board tile zooms into the question (cross-document view transition) --
  // CSS gives the question page's clue the transition name "clue"; giving the
  // tapped tile the same name makes the browser morph one into the other.
  document.addEventListener("click", (e) => {
    const tile = e.target.closest(".board button.cell");
    if (tile) tile.style.viewTransitionName = "clue";
  });
  // Coming back with the browser's Back button can restore the old page from
  // cache with the name still set; clear it so names stay unique.
  // The same goes for forms already marked as submitted below.
  addEventListener("pageshow", (event) => {
    // A cached board may still show tiles that have since been played.
    if (event.persisted && document.querySelector(".board[data-dynamic]")) location.reload();
    document.querySelectorAll(".board button.cell").forEach((t) => { t.style.viewTransitionName = ""; });
    document.querySelectorAll("form[data-sent]").forEach((f) => { delete f.dataset.sent; });
  });

  const dynamic = document.querySelector('input[name="dynamic"]');
  if (dynamic) {
    const updateMode = () => {
      document.getElementById("manual-players").hidden = dynamic.checked;
      const players = document.getElementById("players");
      players.disabled = dynamic.checked;
      players.required = !dynamic.checked;
      dynamic.form.querySelector(".start").textContent = dynamic.checked ? "Åpne påmelding" : "Start spillet";
    };
    dynamic.addEventListener("change", updateMode);
    addEventListener("pageshow", updateMode);
    updateMode();
  }

  // --- Reveal the answer in place -------------------------------------------
  const reveal = document.querySelector(".reveal");
  const answer = document.querySelector(".clue-answer[hidden]");
  let clip = null; // a music question's clip, { pause, resume }
  const showAnswer = () => {
    if (!reveal || !answer || !answer.hidden) return;
    (reveal.form || reveal).remove();
    answer.hidden = false;
    answer.classList.add("pop-in");
    document.dispatchEvent(new Event("kviss:answer")); // the map (frontend/map/tv.ts)
  };

  // Reveal in place. For a music question do the same after ✗: a new page would lose the clip and where it
  // was, and may not be allowed to play sound by itself. The server's page is fetched, and its judge buttons put in.
  const judging = document.querySelector("footer.judge:not(.done)");
  let updating = false;
  const updateInPlace = async (url, options, revealing) => {
    if (updating) return;
    updating = true;
    document.dispatchEvent(new Event("kviss:hold"));
    try {
      const res = await fetch(url, { ...options, cache: "no-store", signal: AbortSignal.timeout(8000) });
      if (!res.ok) throw new Error();
      const page = new DOMParser().parseFromString(await res.text(), "text/html");
      const next = page.querySelector("footer.judge:not(.done)");
      if (!next || new URL(res.url).pathname !== location.pathname
          || next.hasAttribute("data-buzz-judge") !== judging.hasAttribute("data-buzz-judge")) {
        location.assign(res.url); // the question is over: show what came instead
        return;
      }
      Object.assign(judging.dataset, next.dataset);
      judging.replaceChildren(...next.childNodes);
      if (!page.querySelector(".reveal")) showAnswer();
      if (next.dataset.turn) {
        document.querySelectorAll('input[name="turn"]').forEach((input) => { input.value = next.dataset.turn; });
      }
      history.replaceState(null, "", res.url);
      // Somebody may have buzzed again already: then it is their turn, and the music waits.
      const contestant = judging.querySelector("[data-contestant]");
      if (revealing || !contestant || contestant.hidden) clip?.resume();
      document.dispatchEvent(new Event("kviss:release"));
    } catch (_) {
      location.reload(); // the server knows whether it was done
    } finally {
      updating = false;
    }
  };

  if (reveal && answer) {
    reveal.addEventListener("click", (e) => {
      e.preventDefault();
      if (reveal.form) {
        updateInPlace(reveal.form.action, { method: "POST", body: new FormData(reveal.form) }, true);
      } else {
        showAnswer(); // read-only admin preview
        clip?.resume();
        history.replaceState(null, "", reveal.href);
      }
    });
  }

  // --- Music questions: play a clip from a local file or a hidden YouTube video -
  // Both sources sit behind the same small interface, so the buttons, the stop
  // at `end` and the progress bar work the same way for each.
  const music = document.querySelector(".music");
  if (music) {
    const start = Number(music.dataset.start) || 0;
    const end = music.dataset.end ? Number(music.dataset.end) : null;
    const playBtn = music.querySelector(".music-play");
    const restartBtn = music.querySelector(".music-restart");
    const bar = music.querySelector(".music-progress");
    const status = music.querySelector(".music-status");
    let player = null; // { play, pause, seek(t), time(), duration(), playing() }
    let started = false; // the host has played it: only then is there something to resume

    music.querySelectorAll(".music-fallback").forEach((el) => el.remove());
    music.querySelector(".music-controls").hidden = false;

    const say = (text) => { status.textContent = text; status.hidden = !text; };
    const stopAt = () => end ?? (player.duration() || null);

    const paint = () => {
      if (!player) return;
      playBtn.textContent = player.playing() ? "❚❚ Pause" : "▶ Spill av";
      const stop = stopAt();
      if (stop > start) {
        const p = Math.min(1, Math.max(0, (player.time() - start) / (stop - start)));
        bar.hidden = false;
        bar.firstElementChild.style.width = `${p * 100}%`;
      }
    };

    setInterval(() => {
      if (!player || !player.playing()) return;
      if (end !== null && player.time() >= end) player.pause();
      paint();
    }, 200);

    const play = () => {
      const stop = stopAt();
      // Start over if the clip already played to its end (or is before its start).
      if (player.time() < start - 0.5 || (stop && player.time() >= stop - 0.3)) player.seek(start);
      say("");
      started = true;
      player.play();
    };
    clip = {
      pause: () => { if (player && started) { player.pause(); paint(); } },
      // Carry on from where it stopped, unless it had played to its end.
      resume: () => {
        if (!player || !started || player.playing()) return;
        const stop = stopAt();
        if (stop && player.time() >= stop - 0.3) return;
        play();
        paint();
      },
    };
    document.addEventListener("kviss:buzz", clip.pause); // buzz.js: a player has buzzed, and answers now
    const toggle = () => { if (!player) return; player.playing() ? player.pause() : play(); paint(); };

    const ready = (p) => {
      player = p;
      playBtn.disabled = restartBtn.disabled = false;
      say("");
    };

    playBtn.addEventListener("click", toggle);
    restartBtn.addEventListener("click", () => {
      if (!player) return;
      player.seek(start);
      play();
      paint();
    });
    // Space bar plays/pauses (handy with a Mac on HDMI).
    document.addEventListener("keydown", (e) => {
      if (e.key !== " " || e.target.closest("button, a, input")) return;
      e.preventDefault();
      toggle();
    });

    if (music.dataset.audio) {
      // The #t= media fragment makes the first play begin at `start`, even on an
      // iPhone that has not loaded the file yet (so seeking is not possible).
      const el = new Audio(`${music.dataset.audio}#t=${start}`);
      el.preload = "auto";
      el.addEventListener("error", () => say("Fant ikke lydfilen."));
      ["play", "pause", "ended", "loadedmetadata"].forEach((ev) => el.addEventListener(ev, paint));
      ready({
        play: () => el.play().catch((e) => {
          if (e.name !== "AbortError") say("Lyden startet ikke. Trykk ▶ igjen."); // AbortError: paused before it began
        }),
        pause: () => el.pause(),
        seek: (t) => { el.currentTime = t; },
        time: () => el.currentTime,
        duration: () => (Number.isFinite(el.duration) ? el.duration : 0),
        playing: () => !el.paused,
      });
    } else {
      say("Laster …");
      const ERRORS = {
        2: "Ugyldig YouTube-ID.",
        5: "YouTube-videoen kan ikke spilles i nettleseren.",
        100: "YouTube-videoen finnes ikke eller er privat.",
        101: "Eieren tillater ikke at denne videoen spilles utenfor YouTube.",
        150: "Eieren tillater ikke at denne videoen spilles utenfor YouTube.",
      };
      // The player must exist in the page to play, so it is made invisible instead:
      // the embed shows the video title (often the answer) and must never be seen.
      const holder = document.createElement("div");
      holder.className = "music-yt";
      holder.setAttribute("aria-hidden", "true");
      holder.appendChild(document.createElement("div"));
      music.appendChild(holder);

      const create = () => {
        let yt;
        let checkStart = null;
        const state = () => (yt && yt.getPlayerState ? yt.getPlayerState() : -1);
        yt = new YT.Player(holder.firstElementChild, {
          host: "https://www.youtube-nocookie.com",
          width: 200,
          height: 200,
          videoId: music.dataset.youtube,
          playerVars: {
            start: Math.floor(start), controls: 0, disablekb: 1, fs: 0, rel: 0,
            playsinline: 1, iv_load_policy: 3, origin: location.origin,
          },
          events: {
            onReady: () => ready({
              play: () => {
                // YouTube may remember the volume the background music was turned down to.
                yt.unMute();
                yt.setVolume(100);
                yt.playVideo();
                // Browsers may block playback; tell the host instead of failing silently.
                clearTimeout(checkStart);
                checkStart = setTimeout(() => {
                  if (![YT.PlayerState.PLAYING, YT.PlayerState.BUFFERING].includes(state())) {
                    say("Starter ikke? Trykk ▶ igjen.");
                  }
                }, 4000);
              },
              pause: () => { clearTimeout(checkStart); yt.pauseVideo(); },
              seek: (t) => yt.seekTo(t, true),
              time: () => yt.getCurrentTime() || 0,
              duration: () => yt.getDuration() || 0,
              playing: () => [YT.PlayerState.PLAYING, YT.PlayerState.BUFFERING].includes(state()),
            }),
            onStateChange: paint,
            onError: (e) => {
              clearTimeout(checkStart);
              say(ERRORS[e.data] || `YouTube-feil ${e.data}.`);
            },
          },
        });
      };

      if (window.YT && window.YT.Player) {
        create();
      } else {
        const previous = window.onYouTubeIframeAPIReady;
        window.onYouTubeIframeAPIReady = () => { if (previous) previous(); create(); };
        const script = document.createElement("script");
        script.src = "https://www.youtube.com/iframe_api";
        script.onerror = () => say("Fikk ikke kontakt med YouTube.");
        document.head.appendChild(script);
      }
    }
  }

  // --- Daily Double: the bet can't be more than the chosen player may bet ----
  // The server checks it too; this just stops the browser from sending a bet it would refuse.
  const ddForm = document.querySelector(".dd-form");
  if (ddForm) {
    const amount = ddForm.querySelector('input[name="amount"]');
    const limit = () => {
      const picked = ddForm.querySelector('input[name="player"]:checked');
      if (picked) amount.max = picked.dataset.max;
    };
    ddForm.addEventListener("change", limit);
    limit();
  }

  // --- Final Jeopardy countdown ---------------------------------------------
  // The server says how many seconds are left, so a reload carries on where it was.
  const countdown = document.querySelector(".countdown");
  if (countdown) {
    const total = Number(countdown.dataset.seconds);
    const endsAt = Date.now() + Number(countdown.dataset.left) * 1000;
    const number = countdown.querySelector(".countdown-number");
    const bar = countdown.querySelector(".countdown-bar span");
    const tick = () => {
      const left = Math.max(0, (endsAt - Date.now()) / 1000);
      bar.style.width = `${(100 * left) / total}%`;
      countdown.classList.toggle("ending", left > 0 && left <= 5);
      if (left > 0) {
        number.textContent = Math.ceil(left);
        return;
      }
      clearInterval(timer);
      countdown.classList.add("over");
      number.textContent = "Tiden er ute!";
      if (navigator.vibrate) navigator.vibrate([80, 60, 80]);
    };
    const timer = setInterval(tick, 200);
    tick();
  }

  // --- Judge buttons: no double submits, a little haptic feedback -----------
  document.addEventListener("submit", (e) => {
    const form = e.target;
    if (form.dataset.sent) { e.preventDefault(); return; }
    form.dataset.sent = "1";
    const result = e.submitter && e.submitter.value;
    if (navigator.vibrate) navigator.vibrate(result === "wrong" ? [40, 60, 40] : 30);
    // A wrong answer leaves the question open, and its music goes on (see updateInPlace).
    if (result === "wrong" && clip && judging && judging.contains(form)) {
      e.preventDefault();
      if (updating) { delete form.dataset.sent; return; }
      const body = new URLSearchParams(new FormData(form));
      body.set("result", result);
      updateInPlace(form.action, { method: "POST", body }, false);
    }
  });

  // --- Sound: drumroll + fanfare, synthesized with the Web Audio API ---------
  // No audio files needed. Browsers only allow audio after a user gesture, so
  // the context is created lazily inside the host's tap.
  const Sound = (() => {
    const KEY = "kviss-muted";
    let muted = false;
    try { muted = localStorage.getItem(KEY) === "1"; } catch (_) {}
    let ctx = null, master = null, noise = null;

    function audio() {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return null;
      if (!ctx) {
        // iPhone: play even when the ring/silent switch is on silent (Safari 16.4+).
        try { if (navigator.audioSession) navigator.audioSession.type = "playback"; } catch (_) {}
        ctx = new AC();
        const comp = ctx.createDynamicsCompressor();
        master = ctx.createGain();
        master.gain.value = muted ? 0 : 0.7;
        master.connect(comp).connect(ctx.destination);
        noise = ctx.createBuffer(1, ctx.sampleRate, ctx.sampleRate);
        const d = noise.getChannelData(0);
        for (let i = 0; i < d.length; i++) d[i] = Math.random() * 2 - 1;
      }
      if (ctx.state === "suspended") ctx.resume();
      return ctx;
    }

    function burst(t, { gain, decay, type, freq, q = 1 }) {
      const src = ctx.createBufferSource();
      src.buffer = noise;
      const f = ctx.createBiquadFilter();
      f.type = type; f.frequency.value = freq; f.Q.value = q;
      const g = ctx.createGain();
      g.gain.setValueAtTime(gain, t);
      g.gain.exponentialRampToValueAtTime(0.001, t + decay);
      src.connect(f).connect(g).connect(master);
      src.start(t, Math.random() * 0.5);
      src.stop(t + decay + 0.05);
    }

    // One brassy note: two detuned sawtooths through a lowpass filter that "opens" on attack.
    function brass(freq, t, dur, vol) {
      const g = ctx.createGain();
      g.gain.setValueAtTime(0.0001, t);
      g.gain.exponentialRampToValueAtTime(vol, t + 0.03);
      g.gain.setValueAtTime(vol, t + dur - 0.08);
      g.gain.exponentialRampToValueAtTime(0.0001, t + dur + 0.25);
      const f = ctx.createBiquadFilter();
      f.type = "lowpass";
      f.frequency.setValueAtTime(700, t);
      f.frequency.exponentialRampToValueAtTime(3200, t + 0.06);
      f.frequency.exponentialRampToValueAtTime(1600, t + dur);
      f.connect(g).connect(master);
      for (const detune of [-7, 7]) {
        const o = ctx.createOscillator();
        o.type = "sawtooth";
        o.frequency.value = freq;
        o.detune.value = detune;
        o.connect(f);
        o.start(t);
        o.stop(t + dur + 0.3);
      }
    }

    return {
      get muted() { return muted; },
      setMuted(value) {
        muted = value;
        try { localStorage.setItem(KEY, value ? "1" : "0"); } catch (_) {}
        if (master) master.gain.setTargetAtTime(value ? 0 : 0.7, ctx.currentTime, 0.02);
      },
      // Snare roll that swells in volume and speed; returns false if it could not play.
      drumroll(seconds) {
        if (muted || !audio()) return false;
        const t0 = ctx.currentTime + 0.05;
        for (let t = 0; t < seconds; ) {
          const p = t / seconds;
          burst(t0 + t, { gain: 0.45 + 1.1 * p * p, decay: 0.08, type: "bandpass", freq: 1800, q: 0.9 });
          if (Math.round(t / 0.05) % 4 === 0) {
            burst(t0 + t, { gain: 0.5 + 0.8 * p, decay: 0.12, type: "lowpass", freq: 180 }); // tom rumble
          }
          t += 0.055 - 0.015 * p; // speeds up towards the end
        }
        return true;
      },
      // Cymbal crash + "ta-ta-ta-taaa" fanfare ending on a C major chord.
      fanfare() {
        if (muted || !audio()) return;
        const t = ctx.currentTime + 0.02;
        burst(t, { gain: 0.9, decay: 1.8, type: "highpass", freq: 5000 });
        burst(t, { gain: 0.9, decay: 0.35, type: "lowpass", freq: 120 }); // bass drum
        const G4 = 392, C5 = 523.25, E5 = 659.25, G5 = 783.99, C4 = 261.63;
        brass(G4, t, 0.13, 0.22);
        brass(G4, t + 0.16, 0.13, 0.22);
        brass(G4, t + 0.32, 0.13, 0.22);
        for (const f of [C4, C5, E5, G5]) brass(f, t + 0.48, 1.4, 0.16);
      },
    };
  })();

  // Mute toggle (only shown where there is sound to mute).
  const soundBtn = document.querySelector(".sound-toggle");
  if (soundBtn && document.querySelector(".final")) {
    const paint = () => {
      soundBtn.textContent = Sound.muted ? "🔇" : "🔊";
      soundBtn.setAttribute("aria-pressed", String(Sound.muted));
      soundBtn.setAttribute("aria-label", Sound.muted ? "Slå på lyd" : "Slå av lyd");
    };
    soundBtn.hidden = false;
    paint();
    soundBtn.addEventListener("click", () => { Sound.setMuted(!Sound.muted); paint(); });
  }

  // --- Host view: follow the TV live -----------------------------------------
  // Polls a small endpoint; the server answers 204 when nothing changed, so
  // idle polling costs next to nothing.
  const hostPanel = document.getElementById("host-panel");
  if (hostPanel) {
    const live = document.querySelector("[data-live]");
    const answerText = () => (hostPanel.querySelector(".host-answer") || {}).textContent || "";
    function updatePanel(panel, html) {
      const next = document.createElement("template");
      next.innerHTML = html;
      const entries = panel?.querySelector("[data-entries]");
      const updated = next.content.querySelector("[data-entries]");
      if (entries && entries.dataset.entries === updated?.dataset.entries) {
        // Same game, phase and scores, so the order is unchanged. Keep pending inputs
        // in the DOM so another player's submission doesn't dismiss the phone keyboard.
        Array.from(updated.children).forEach((row, index) => {
          const old = entries.children[index];
          if (!!old.querySelector("form") !== !!row.querySelector("form")) old.replaceWith(row);
        });
        panel.dataset.version = next.content.querySelector(".host-panel").dataset.version;
      } else {
        hostPanel.replaceChildren(next.content);
      }
    }
    const setLive = (ok) => {
      live.classList.toggle("offline", !ok);
      live.textContent = ok ? "● Live" : "● Frakoblet";
    };
    const poll = async () => {
      const panel = hostPanel.querySelector(".host-panel");
      const v = panel ? panel.dataset.version : "";
      try {
        const res = await fetch(`${hostPanel.dataset.poll}?v=${encodeURIComponent(v)}`, { cache: "no-store" });
        if (res.status === 200) {
          const before = answerText();
          updatePanel(panel, await res.text());
          const answer = hostPanel.querySelector(".host-answer");
          if (answer && answer.textContent !== before) {
            answer.classList.add("pop-in");
            if (navigator.vibrate) navigator.vibrate(40); // new question on the TV
          }
          setLive(true);
        } else if (res.status === 410) { // the game was deleted: stop asking
          const gone = document.createElement("p");
          gone.className = "host-idle";
          gone.setAttribute("role", "alert");
          gone.textContent = "Spillet er slettet.";
          hostPanel.replaceChildren(gone);
          live.hidden = true;
          return;
        } else {
          setLive(res.status === 204);
        }
      } catch (_) {
        setLive(false);
      }
      setTimeout(poll, document.hidden ? 5000 : 1500);
    };
    setTimeout(poll, 1500);
  }

  // --- A newer game has started ---------------------------------------------
  // Host pages of an old game ask now and then whether a newer game exists, and show a banner
  // linking to it. Only a banner: the page doesn't switch by itself.
  const newer = document.querySelector("[data-newer-poll]");
  if (newer && newer.hidden) {
    const check = async () => {
      try {
        const res = await fetch(newer.dataset.newerPoll, { cache: "no-store" });
        if (res.status === 200) {
          const game = await res.json();
          newer.querySelector("[data-newer-name]").textContent = game.name;
          newer.querySelector("[data-newer-link]").href = game.url;
          newer.hidden = false;
          return;
        }
      } catch (_) { /* offline for a moment: ask again later */ }
      setTimeout(check, document.hidden ? 30000 : 5000);
    };
    setTimeout(check, 5000);
  }

  // --- Animated numbers -----------------------------------------------------
  function countTo(el, from, to, delayMs = 0, duration = 900) {
    if (reduceMotion || from === to) { el.textContent = to; return; }
    el.textContent = from;
    setTimeout(() => {
      const start = performance.now();
      const tick = (now) => {
        const t = Math.min(1, (now - start) / duration);
        const eased = 1 - Math.pow(1 - t, 3); // ease-out cubic
        el.textContent = Math.round(from + (to - from) * eased);
        if (t < 1) requestAnimationFrame(tick);
      };
      requestAnimationFrame(tick);
    }, delayMs);
  }

  // Scoreboard: animate from the scores this browser saw last time.
  const scoreEls = document.querySelectorAll(".score-value[data-score]");
  if (scoreEls.length) {
    let previous = null;
    try { previous = JSON.parse(sessionStorage.getItem("kviss-scores")); } catch (_) {}
    const current = [...scoreEls].map((el) => Number(el.dataset.score));
    // Final Jeopardy: the team judged last also has its score in the spotlight, next to its bet.
    // Both count together, and slower, since this is what everyone is waiting for.
    const spotlight = document.querySelector("[data-final-score]");
    const duration = spotlight ? 2000 : 900;
    scoreEls.forEach((el, i) => {
      if (!previous || previous.length !== current.length || previous[i] === current[i]) return;
      const card = el.closest(".score");
      card.classList.add(current[i] > previous[i] ? "flash-up" : "flash-down");
      countTo(el, previous[i], current[i], 250, duration);
      if (spotlight && Number(spotlight.dataset.finalScore) === i) {
        countTo(spotlight, previous[i], current[i], 250, duration);
      }
    });
    try { sessionStorage.setItem("kviss-scores", JSON.stringify(current)); } catch (_) {}
  }

  // A tap anywhere on the stage, or a key a presenter's remote sends, moves on.
  const onAdvance = (stage, advance) => {
    stage.addEventListener("click", (e) => {
      if (!e.target.closest("a, form")) advance();
    });
    document.addEventListener("keydown", (e) => {
      // A focused button already turns Space/Enter into a click; don't count it twice.
      if (e.repeat || e.target.closest("button, a")) return;
      if ([" ", "Enter", "ArrowRight"].includes(e.key)) { e.preventDefault(); advance(); }
    });
  };

  // Podium: the host reveals one place per tap (3rd, 2nd, then the winner). Teams that
  // share a place rise together, so a tie for 1st celebrates every winner at once.
  // Without this script the CSS plays the same reveal automatically instead.
  const final = document.querySelector(".final");
  if (final) {
    const page = document.body;
    const next = final.querySelector(".next-btn");
    const order = [3, 2, 1]
      .map((place) => [...final.querySelectorAll(`.step[data-place="${place}"]`)])
      .filter((steps) => steps.length);
    let shown = 0;

    const label = () => {
      if (shown >= order.length) return;
      const steps = order[shown];
      const { place } = steps[0].dataset;
      // The same text when the win is shared: the button must not give the tie away.
      if (place === "1") next.textContent = "Avslør vinneren!";
      else next.textContent = `Avslør ${steps.length > 1 ? "delt " : ""}${place}. plass`;
    };

    const DRUMROLL_SECONDS = 2.6;
    let busy = false; // ignore taps while the drumroll plays

    const reveal = (steps) => {
      steps.forEach((step) => {
        step.classList.add("go");
        const score = step.querySelector(".step-score");
        countTo(score, 0, Number(score.dataset.score), 700);
      });
      if (navigator.vibrate) navigator.vibrate(30);
      if (shown === order.length) {
        page.classList.add("done");
        next.hidden = true;
      } else {
        label();
      }
    };

    const advance = () => {
      if (busy || shown >= order.length) return;
      const steps = order[shown++];
      const isWinner = shown === order.length;
      if (isWinner && Sound.drumroll(DRUMROLL_SECONDS)) {
        busy = true;
        next.textContent = "🥁 …";
        page.classList.add("drumroll");
        setTimeout(() => {
          busy = false;
          page.classList.remove("drumroll");
          Sound.fanfare();
          reveal(steps);
        }, DRUMROLL_SECONDS * 1000);
      } else {
        if (isWinner) Sound.fanfare();
        reveal(steps);
      }
    };

    page.classList.add("manual");
    order.flat().forEach((step) => { step.querySelector(".step-score").textContent = "0"; });
    next.hidden = false;
    label();

    // Tap anywhere on the stage (or press Space / Enter / →) to reveal the next place.
    onAdvance(final, advance);
  }

  // The awards after the podium: the same taps and keys send the form that reveals the next one.
  const awardsForm = document.querySelector("form.awards-next");
  document.querySelector(".award.latest")?.scrollIntoView({ block: "nearest" });
  if (awardsForm) {
    // A double tap must not skip past an award before the winner's name has appeared (style.css: after 1.4 s).
    const readyAt = Date.now() + (document.querySelector(".award.latest") ? 1500 : 0);
    awardsForm.addEventListener("submit", (e) => {
      if (Date.now() < readyAt) { e.preventDefault(); e.stopPropagation(); }
    });
    onAdvance(document.querySelector(".awards"), () => awardsForm.requestSubmit());
  }
})();
