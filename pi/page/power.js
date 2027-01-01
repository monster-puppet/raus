// The sheet behind the power button: standby, restart, switch off.
// And standby itself, which only the screen of the machine has: a touch wakes it up and does nothing else.
import { $, still, write } from './dom.js';
import { busy, link, machine, ownScreen, post } from './machine.js';
import { show, tab } from './tabs.js';

const FADE = 60000;               // milliseconds before standby in which the screen slowly gets darker
const SHIELD = 40000;             // from here on it is so dark that a touch only brings the light back
const LIGHT = 3700;               // milliseconds that the display takes until it shows something again
const DAWN = 1300;                // and how long the picture takes to come up
const HOME_AFTER = 120000;        // milliseconds without a touch after which the screen goes back to the tab Sort

let used = Date.now();            // when the screen or a key was last touched
let told = 0;                     // when the machine last heard that somebody is here
let slept = 0;                    // when this screen sent itself to sleep
let woken = 0;                    // when it woke up

export function startPower() {
  $('pw').onclick = () => sheet(true);
  $('shx').onclick = () => sheet(false);
  $('sheet').onclick = event => {
    if (event.target == $('sheet')) sheet(false);
  };
  $('off').onclick = () => {
    sheet(false);
    post('/power');
  };
  $('restart').onclick = () => {
    sheet(false);
    post('/power', { again: true });
  };
  $('sby').onclick = () => {
    sheet(false);
    sleep();
  };

  $('sby').hidden = !ownScreen;
  for (const type of ['pointerdown', 'keydown']) {
    addEventListener(type, () => {
      used = Date.now();
      $('fade').classList.remove('on');
      if (used - told > 60000) {   // so that it does not install a new version just now
        told = used;
        post('/used');
      }
    }, true);
  }
  // The touch that wakes the screen up must not press what lies under the black.
  $('dark').addEventListener('pointerup', event => {
    event.preventDefault();
    event.stopPropagation();
    if (Date.now() - slept > 600) setTimeout(wake, 120);
  });
  addEventListener('keydown', () => {
    if (!$('dark').hidden) wake();
  });
}

// Opens or closes the sheet with the three choices.
export function sheet(open) {
  const box = $('sheet');
  clearTimeout(box.closeTimer);
  if (open) {
    box.classList.remove('shut');
    box.hidden = false;
  } else if (!box.hidden) {
    box.classList.add('shut');
    box.closeTimer = setTimeout(() => {
      box.hidden = true;
      box.classList.remove('shut');
    }, still.matches ? 0 : 170);
  }
}

function sleep() {
  slept = Date.now();
  post('/screen', { on: false });
}

function wake() {
  used = Date.now();
  slept = 0;
  dawn();
  post('/screen', { on: true });
}

// The black goes away from the middle to the edges, and bright things come before dark ones. See .dawn in style.css.
function dawn() {
  if ($('dark').hidden) return;
  woken = Date.now();
  $('dark').hidden = true;
  $('fade').classList.remove('on', 'shield');
  if (still.matches) return;
  for (const sheet of document.querySelectorAll('.dawn')) {
    sheet.hidden = false;
    sheet.animate([{ '--far': '0vmax' }, { '--far': '132vmax' }],
      { delay: LIGHT, duration: DAWN, easing: 'cubic-bezier(.35,0,.3,1)', fill: 'both' }).onfinish = event => {
      sheet.hidden = true;
      event.target.cancel();
    };
  }
}

// The screen gets darker during the last minute before standby.
function fade() {
  const minutes = machine.prefs.standby;
  const left = minutes ? used + minutes * 6e4 - Date.now() : Infinity;
  $('fade').classList.toggle('on', left < FADE);
  // It stays for a second after a touch, so that the end of that touch does not press what lies under it.
  if (left < SHIELD || Date.now() - used > 1000) $('fade').classList.toggle('shield', left < SHIELD);
}

// Called with every answer of the machine: is it time to go back to the first tab, to sleep, or to wake up?
export function rest() {
  if (!ownScreen) return;
  const m = machine;
  const gate = link && link.gate;
  const needed = busy() || m.question || m.leaving || m.setup != null || gate && (gate.want || gate.code);
  if (!m.dark && !$('dark').hidden && Date.now() - slept > 1500) {
    used = Date.now();
    dawn();
  }
  if (needed) {
    used = Date.now();
    $('dark').hidden = true;
    for (const sheet of document.querySelectorAll('.dawn')) sheet.hidden = true;      // no show now: Stop has to be there at once
    if (m.dark) wake();
    $('fade').classList.remove('on', 'shield');
    return;
  }
  if (tab != 'sort' && Date.now() - used > HOME_AFTER) {
    sheet(false);
    show('sort');
  }
  fade();
  if (m.dark) $('dark').hidden = Date.now() - woken < 1500;       // what the machine said may be from just before it woke up
  else if (m.prefs.standby && Date.now() - used > m.prefs.standby * 6e4) sleep();
}

// The last screen, while the machine switches off or starts again.
export function drawLeaving() {
  const leaving = machine.leaving;
  $('bye').hidden = !leaving;
  if (!leaving) return;
  const off = leaving == 'off';
  write($('bye').children[0], off ? 'Switching off.' : 'Starting again.');
  write($('bye').children[1], off ? 'Wait until this screen is dark, then you can pull the plug.' : 'This takes about a minute.');
}
