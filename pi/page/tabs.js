// The tabs, the pages of the settings, and the way from one to the other:
// taps, the back and forward buttons of the browser, and the address (#mach/wifi).
import { $, icon, make, slideIn, still, stopSlideIn } from './dom.js';
import { machine } from './machine.js';

// name of the section: [word on the tab, icon]
export const TABS = {
  sort: ['Sort', 'play'],
  beans: ['Beans', 'bean'],
  hist: ['History', 'bag'],
  cams: ['Cameras', 'cam'],
  mach: ['Settings', 'tune'],
  con: ['Connect', 'link'],
};
// the pages of the settings: [word on the tile, icon]
export const SETTINGS = {
  cal: ['Calibrate', 'aim'],
  air: ['Air pressure', 'wind'],
  trays: ['Trays', 'wave'],
  test: ['Test parts', 'hand'],
  wifi: ['Wi-Fi', 'wifi_'],
  scr: ['Screen', 'moon'],
  soft: ['Firmware', 'down'],
  data: ['Data', 'bag'],
};

export let tab = 'sort';          // the open tab, or 'setup' while the guided setup runs
export let sub = '';              // the open page of the settings
export const onShow = {};         // more to do when a tab opens: tab name -> function, filled in by app.js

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

// Moves the line under the tabs to the open one.
export function mark() {
  const button = $('t_' + tab);
  const line = $('ind');
  if (!button || !button.offsetWidth) return;
  const width = innerWidth < 760 ? button.offsetWidth * .5 : button.offsetWidth;
  const left = button.offsetLeft + (button.offsetWidth - width) / 2;
  line.style.transform = `translateX(${left}px) scaleX(${width / 100})`;
}

// Opens a tab, and for the settings one of their pages.
// direction is given when the browser went back (-1) or forward (1): then the history is left alone.
export function show(key, page = '', direction = 0) {
  if (machine.setup != null && key != 'setup') return;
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

  $('setup').hidden = key != 'setup';
  tab = key;
  sub = key == 'mach' ? page : '';
  for (const name in TABS) {
    $(name).hidden = name != key && !$(name).classList.contains('out_');
    $('t_' + name).setAttribute('aria-selected', name == key);
  }
  unleave($(key), true);
  if (key == 'mach') {
    $('menu').hidden = !!sub;
    $('subs').hidden = !sub;
    for (const e of document.querySelectorAll('.sub')) e.hidden = e.id != 'm_' + sub;
  }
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
const places = [];               // step -> address, to know what lies ahead

function put(hash, replace) {
  history[(replace ? 'replace' : 'push') + 'State']({ step: replace ? step : ++step }, '', hash);
  if (!replace) places.length = Math.min(places.length, step);
  places[step] = hash;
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

// The tab and the page that the address names.
export function placeInAddress() {
  const [name, page] = location.hash.slice(1).split('/');
  return [TABS[name] ? name : 'sort', name == 'mach' && SETTINGS[page] ? page : ''];
}

export function back() {
  if (step > 0) history.back();
}

// A swipe with one finger, to the left (1) or to the right (-1). In the settings it goes through the menu
// and its pages first, on the way that the browser keeps. Everywhere else it goes to the next tab.
export function swipeTo(direction) {
  if (sub) {
    if (direction < 0) back();
    else history.forward();
  } else if (tab == 'mach' && direction > 0 && (places[step + 1] || '').startsWith('#mach/')) {
    history.forward();
  } else {
    const next = TAB_ORDER[TAB_ORDER.indexOf(tab) + direction];
    if (next) show(next);
  }
}

// The browser went back or forward. Gives the direction: -1 back, 1 forward.
export function historyMoved(event) {
  const next = event.state ? event.state.step : step + 1;
  const direction = next < step ? -1 : 1;
  step = next;
  if (!event.state) history.replaceState({ step }, '');
  return direction;
}
