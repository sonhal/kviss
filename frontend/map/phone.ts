// A location question on a player's device: the map takes the buzzer's place, and the player puts a pin on it and locks
// it. static/buzz.js asks the server how the game is going, and passes each answer on as "kviss:status".

import * as L from "leaflet";
import { addPin, addPlace, createMap, nearest, onPick, showAll, showArea, type Area, type Place, type Point } from "./base";

// The question as this device may see it (Queries._pin_status in kviss/game/rules.py).
interface PinStatus {
  turn: string | null; // names the open turn while this player can answer
  only: string | null; // a Daily Double: the player who answers, when that is somebody else
  race: boolean; // the first one right wins; not on a Daily Double
  mine: Point | null; // the locked pin; without a result, it missed
  area: Area | null; // where the map starts
  result: (Place & { answer: string; winner: string | null; right: boolean | null; distance: string | null; points: number }) | null;
}

interface Status {
  pin?: PinStatus;
  final?: unknown;
}

function message(pin: PinStatus): string {
  const { result } = pin;
  if (result) {
    const where = result.distance ? `${result.distance} fra ${result.answer}` : `Riktig svar: ${result.answer}`;
    if (result.right === null) {
      if (pin.only) return where;
      return `${result.winner ? `${result.winner} var først!` : "Du svarte ikke."} ${where}`;
    }
    const right = pin.race ? "✓ Riktig, og du var først!" : "✓ Riktig!";
    return `${result.right ? right : "✗ Feil."} ${where}. ${result.points > 0 ? "+" : "−"}${Math.abs(result.points)} poeng`;
  }
  if (pin.only) return `Dagens dobbel: ${pin.only} svarer`;
  if (pin.mine) return "✗ Feil sted. De andre kan fortsatt svare.";
  return `Hvor er dette? Trykk på kartet.${pin.race ? " Første riktige svar vinner!" : ""}`;
}

export function setupPhone(panel: HTMLElement): void {
  const find = <T extends HTMLElement>(selector: string): T => {
    const el = panel.querySelector<T>(selector);
    if (!el) throw new Error(`kviss: the page has no ${selector}`);
    return el;
  };
  const mapEl = find(".pin-map");
  const send = find<HTMLButtonElement>(".pin-send");
  const status = find(".pin-status");
  const error = find(".form-error");

  let map: L.Map | null = null; // made for the first location question
  const layer = L.layerGroup();
  let turn: string | null = null; // the turn the player is answering
  let picked: Point | null = null; // not locked yet
  let drawn = ""; // what is on the map now
  let sending = false;

  const pick = (at: Point): void => {
    if (!turn || sending) return;
    picked = at;
    layer.clearLayers();
    addPin(layer, at, "mine");
    send.disabled = false;
  };

  const open = (): L.Map => {
    if (map) return map;
    map = createMap(mapEl, true);
    layer.addTo(map);
    onPick(map, pick);
    return map;
  };

  // Drawn again only when it changes, so the player's own zooming is left alone.
  const draw = (pin: PinStatus): void => {
    const key = JSON.stringify([pin.mine, pin.result]);
    if (key === drawn) return;
    drawn = key;
    layer.clearLayers();
    const { mine, result } = pin;
    if (result) {
      picked = null;
      addPlace(layer, result, result.answer);
      if (mine) addPin(layer, nearest(mine, result), result.right ? "right" : "wrong");
      showAll(open(), result, mine ? [mine] : []);
    } else if (mine) {
      addPin(layer, mine, "wrong");
    }
  };

  document.addEventListener("kviss:status", (e) => {
    const { pin, final } = (e as CustomEvent<Status>).detail;
    panel.hidden = !pin;
    if (!pin) return;
    const text = message(pin);
    if (status.textContent !== text) status.textContent = text;
    // The last question's result stays above the final's form, without the map.
    mapEl.hidden = Boolean(final) || Boolean(pin.only && !pin.result);
    if (pin.turn && pin.turn !== turn) { // a new question, or the same one opened again
      turn = pin.turn;
      picked = null;
      drawn = "";
      layer.clearLayers();
      send.disabled = true;
      error.hidden = true;
      showArea(open(), pin.area);
    } else if (!pin.turn) {
      turn = null;
    }
    send.hidden = !pin.turn;
    if (mapEl.hidden) return;
    if (!map) showArea(open(), pin.area); // reloaded after the answer was locked
    if (!picked || !pin.turn) draw(pin);
  });

  send.addEventListener("click", () => void lock());

  async function lock(): Promise<void> {
    if (!picked || !turn || sending) return;
    sending = true;
    send.disabled = true;
    error.hidden = true;
    document.dispatchEvent(new Event("kviss:hold")); // no status from before the pin
    try {
      const body = new URLSearchParams({ turn, lat: String(picked.lat), lng: String(picked.lng) });
      const response = await fetch(panel.dataset.pinUrl ?? "", { method: "POST", body, signal: AbortSignal.timeout(8000) });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
    } catch {
      error.textContent = "Svaret kom ikke fram. Prøv å låse det igjen.";
      error.hidden = false;
      send.disabled = false;
    } finally {
      sending = false;
      document.dispatchEvent(new Event("kviss:release")); // ask for the status again
    }
  }
}
