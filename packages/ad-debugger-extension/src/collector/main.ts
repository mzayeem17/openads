/** Entry point injected into the page's main world. Starts the recorder; the panel asks it for snapshots. */

import { install, type Win } from "./collect.js";

install(window as unknown as Win);
