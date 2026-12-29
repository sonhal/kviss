// The map on the TV: the same one as the players have, and then the right place with everybody's pins. The page only
// has the place when it has the answer; without pins (no players' devices), static/app.js shows both in place.

import type { Area, Place, Point } from "./base";
import { addPin, addPlace, createMap, nearest, showAll, showArea } from "./base";

type NamedPin = Point & { name: string; right: boolean };

export function setupTv(el: HTMLElement): void {
  const map = createMap(el, false); // large names, to be read from across the room
  if (el.dataset.area) showArea(map, JSON.parse(el.dataset.area) as Area);
  const show = (): void => {
    if (!el.dataset.place) return;
    const place = JSON.parse(el.dataset.place) as Place;
    const pins = JSON.parse(el.dataset.pins ?? "[]") as NamedPin[];
    addPlace(map, place, el.dataset.answer);
    for (const pin of pins) addPin(map, nearest(pin, place), pin.right ? "right" : "wrong", pin.name);
    showAll(map, place, pins);
  };
  const answer = document.querySelector<HTMLElement>(".clue-answer");
  if (answer && !answer.hidden) show();
  else document.addEventListener("kviss:answer", show, { once: true });
}
