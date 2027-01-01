// The tabs, the pages of the settings, and the way from one to the other:
// taps, the back and forward buttons of the browser, and the address (#mach/wifi).
import { $, icon, make, slideIn, still, stopSlideIn } from './dom.js';
import { machine } from './machine.js';
import { listParts } from './parts.js';

// name of the section: [word on the tab, icon]
export const TABS = {
  sort: ['Sort', 'play'],
  beans: ['Beans', 'bean'],
  hist: ['History', 'bag'],
  mach: ['Settings', 'tune'],
  con: ['Connect', 'link'],
};
// the pages of the settings: [word on the tile, icon]
export const SETTINGS = {
  cal: ['Calibrate', 'aim'],
  parts: ['Machine', 'wind'],
  gen: ['General', 'tune'],
  wifi: ['Wi-Fi', 'wifi_'],
  soft: ['Firmware', 'down'],
  data: ['Data', 'bag'],
  test: ['Debug', 'hand'],
};

export let tab = 'sort';          // the open tab, or 'setup' while the guided setup runs
export let sub = '';              // the open page of the settings
export const onShow = {};         // more to do when a tab opens: tab name -> function, filled in by app.js
export const onPeek = {};         // the same for a tab that needs it as soon as a finger pulls it in, instead of onShow
export const beforeShow = { now() {} };                  // puts pages at rest that a finger has moved. panes.js puts the function in

export const TAB_ORDER = Object.keys(TABS);
const nav = document.querySelector('nav');
const wide = matchMedia('(min-width:760px)');
let shownBefore = false;
let placedBefore = false;

export function startTabs() {
  for (const key in TABS) {
    const button = make('button', { innerHTML: icon(TABS[key][1]) + TABS[key][0], id: 't_' + key, onclick: () => show(key) });
    button.setAttribute('role', 'tab');
    nav.append(button);
  }
  nav.append(make('i', { id: 'ind' }));
  addEventListener('resize', () => mark());
  document.fonts.ready.then(() => mark());
  wide.onchange = place;
  place();
  document.querySelector('.home').onclick = () => show('sort');
  $('mback').onclick = back;
}

// On a wide screen the tabs are in the header, on a narrow one below the page.
function place() {
  if (wide.matches) $('stop').before(nav);
  else document.querySelector('main').after(nav);
  if (placedBefore) mark();
  placedBefore = true;
}

// Where the line under a tab is: [left end, width]. null if the tabs cannot be seen.
export function lineAt(key) {
  const button = $('t_' + key);
  if (key == 'sort' && wide.matches && nav.offsetWidth) {  // there the logo is the tab
    const logo = document.querySelector('.home').getBoundingClientRect();
    return [logo.left - nav.getBoundingClientRect().left, logo.width];
  }
  if (!button || !button.offsetWidth) return null;
  const width = innerWidth < 760 ? button.offsetWidth * .5 : button.offsetWidth;
  return [button.offsetLeft + (button.offsetWidth - width) / 2, width];
}

// Moves the line under the tabs to the open one.
export function mark() {
  const line = lineAt(tab);
  if (line) $('ind').style.transform = `translateX(${line[0]}px) scaleX(${line[1] / 100})`;
}

// Shows the open tab and page, and hides all others but those that are still on their way.
export function arrange() {
  const leaving = element => element.classList.contains('out_') || element.classList.contains('beside_');
  $('setup').hidden = tab != 'setup';
  document.body.classList.toggle('front', tab == 'sort');     // only there the photo fills the screen
  for (const name in TABS) {
    $(name).hidden = name != tab && !leaving($(name));
    $('t_' + name).setAttribute('aria-selected', name == tab);
  }
  if (tab != 'mach') return;
  $('menu').hidden = !!sub && !leaving($('menu'));
  $('subs').hidden = !sub && !leaving($('subs'));
  if (sub) choosePage(sub);
}

function choosePage(page) {
  for (const e of document.querySelectorAll('.sub')) e.hidden = e.id != 'm_' + page;
  listParts(page);
}

// Makes a place ready to be seen beside the open one.
export function prepare([key, page]) {
  if (key != 'mach') return;
  if (tab != 'mach') {
    $('menu').hidden = !!page;
    $('subs').hidden = !page;
  }
  if (page) choosePage(page);
}

// Ends the movements of taps, before a finger moves the pages.
export function calm() {
  for (const element of [...TAB_ORDER.map($), $('menu'), $('tiles'), ...document.querySelectorAll('.sub')]) {
    stopSlideIn(element);
    unleave(element);
  }
}

// Opens a tab, and for the settings one of their pages.
// direction is given when the browser went back (-1) or forward (1): then the history is left alone.
export function show(key, page = '', direction = 0) {
  if (machine.setup != null && key != 'setup') return;
  if (direction && key == tab && page == sub) return;      // a swipe was here before the browser
  beforeShow.now();
  const main = document.querySelector('main');
  const was = tab;
  const wasSub = sub;
  const first = !shownBefore;
  const way = direction || (was == key ? (page ? 1 : -1) : TAB_ORDER.indexOf(key) < TAB_ORDER.indexOf(was) ? -1 : 1);
  shownBefore = true;

  // the tab that is left slides away, held at the place where it was
  const old = $(was);
  if (!first && was != key && old && !old.hidden && !still.matches) {
    const width = old.offsetWidth;
    const left = old.offsetLeft;
    const top = old.offsetTop - main.scrollTop;
    stopSlideIn(old);
    Object.assign(old.style, { width: width + 'px', left: left + 'px', top: top + 'px' });
    old.style.setProperty('--d', way);
    old.classList.add('out_');
    clearTimeout(old.leaveTimer);
    old.leaveTimer = setTimeout(() => unleave(old), 200);
  }

  tab = key;
  sub = key == 'mach' ? page : '';
  unleave($(key), true);
  arrange();
  main.scrollTop = 0;
  if (!first && (was != key || wasSub != sub)) {
    if (key == 'mach') {
      slideIn(sub ? $('m_' + sub) : $('menu'), way);
      if (!sub) slideIn($('tiles'), way);
    } else if (key != 'setup') {
      slideIn($(key), way);
    }
  }
  mark();
  if (key != 'setup') visit(key, first, direction);
  if (onShow[key]) onShow[key]();
}

// A tab that was sliding away is put back to normal.
function unleave(section, stay) {
  clearTimeout(section.leaveTimer);
  if (!section.classList.contains('out_')) return;
  section.classList.remove('out_');
  section.style.width = section.style.left = section.style.top = '';
  if (!stay && section.id != tab) section.hidden = true;
}

// Every place is one step in the history of the browser, so back and forward work with its own buttons too.
// Below a page of the settings there is always Settings itself.
let step = history.state && history.state.step || 0;
let places = [];                 // step -> address, to know what lies ahead and behind
try {
  if (step) places = JSON.parse(sessionStorage.places) || [];
} catch (e) {
  // this browser keeps nothing: only what was opened since then is known
}

function put(hash, replace) {
  history[(replace ? 'replace' : 'push') + 'State']({ step: replace ? step : ++step }, '', hash);
  if (!replace) places.length = Math.min(places.length, step);
  places[step] = hash;
  try {
    sessionStorage.places = JSON.stringify(places);
  } catch (e) {
    // see above
  }
}

function visit(key, first, fromHistory) {
  const hash = '#' + key + (sub ? '/' + sub : '');
  if (fromHistory || !first && location.hash == hash) return;
  if (first && history.state) return put(hash, true);
  if (sub && (first || location.hash != '#mach')) {
    put('#mach', first);
    first = false;
  }
  put(hash, first);
}

// The tab and the page that an address names.
export function placeInAddress(hash = location.hash) {
  const [name, page] = hash.slice(1).split('/');
  return [TABS[name] ? name : 'sort', name == 'mach' && SETTINGS[page] ? page : ''];
}

export function back() {
  if (step > 0) history.back();
}

// What a swipe brings in from the right (1) or from the left (-1): { place: [tab, page], delta: steps in the history, 0 for a new one },
// or null. One finger goes through the menu of the settings and its pages first, on the way that the browser keeps,
// and everywhere else to the next tab. Two fingers always go back and forward.
export function neighbour(way, fingers) {
  const stepped = delta => places[step + delta] ? { place: placeInAddress(places[step + delta]), delta } : null;
  if (fingers > 1) return stepped(way);
  if (sub) return way > 0 ? stepped(1) : { place: ['mach', ''], delta: step > 0 ? -1 : 0 };
  if (tab == 'mach' && way > 0 && (places[step + 1] || '').startsWith('#mach/')) return stepped(1);
  const next = TAB_ORDER[TAB_ORDER.indexOf(tab) + way];
  return next ? { place: [next, ''], delta: 0 } : null;
}

// A finger has brought this place in: it is open from now on. panes.js does the movement.
export function arrive({ place: [key, page], delta }) {
  tab = key;
  sub = page;
  arrange();
  mark();
  if (delta) {
    step += delta;
    history.go(delta);
  } else {
    visit(key, false, 0);
  }
  if (onShow[key] && !onPeek[key]) onShow[key]();
}

// The browser went back or forward. Gives the direction: -1 back, 1 forward.
export function historyMoved(event) {
  const next = event.state ? event.state.step : step + 1;
  const direction = next < step ? -1 : 1;
  step = next;
  if (!event.state) history.replaceState({ step }, '');
  return direction;
}
