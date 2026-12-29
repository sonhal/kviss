// The map on the pages that aren't the quiz builder: a player's device, or the TV.

import { setupPhone } from "./phone";
import { setupTv } from "./tv";

const panel = document.querySelector<HTMLElement>("[data-pin-panel]");
if (panel) setupPhone(panel);
const tv = document.querySelector<HTMLElement>("[data-tv-map]");
if (tv) setupTv(tv);
