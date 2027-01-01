// The list beside a long page of the settings: what is on this page, and where we are.
// Beside the page on a wide screen, in a row above it on a narrow one. It stays in place while the page scrolls.
import { $, make, still } from './dom.js';

const LONG = ['parts', 'gen'];    // the pages that get one
const main = document.querySelector('main');

let listed = '';                  // the page that the list is for
let heads = [];                   // its headings,
let buttons = [];                 // and the button for each of them
let chosen = -1;                  // the one that was tapped: it stays marked until somebody scrolls

export function listParts(page) {
  if (page == listed) return;
  listed = page;
  chosen = -1;
  heads = LONG.includes(page) ? [...$('m_' + page).querySelectorAll('h2')] : [];
  buttons = heads.map((head, i) => make('button', { textContent: head.textContent, onclick: () => goTo(i) }));
  $('parts').replaceChildren(...buttons);
  $('parts').hidden = !heads.length;
  $('subs').classList.toggle('long', !!heads.length);
  light(0);
}

function light(now) {
  buttons.forEach((button, i) => {
    if (i == now) button.setAttribute('aria-current', 'true');
    else button.removeAttribute('aria-current');
  });
  const row = $('parts');
  if (buttons[now] && row.scrollWidth > row.clientWidth) row.scrollLeft = buttons[now].offsetLeft - 20;
}

// How far down in the page a heading is
const placeOf = head => head.getBoundingClientRect().top - main.getBoundingClientRect().top + main.scrollTop;

// What covers the top of the page: the row, on a narrow screen
const covered = () => innerWidth < 760 ? $('side').offsetHeight : 0;

function goTo(i) {
  chosen = i;
  light(i);
  main.scrollTo({ top: i ? placeOf(heads[i]) - covered() - 16 : 0, behavior: still.matches ? 'auto' : 'smooth' });
}

// The line that decides moves from the top of the window to its bottom while the page scrolls.
// So the first heading is marked at the top, and the last one at the end, even if it never gets to the top of the window.
export function markPart() {
  if (!heads.length || $('subs').hidden) return;
  const most = main.scrollHeight - main.clientHeight;
  const line = main.scrollTop + (most > 0 ? main.scrollTop / most : 0) * main.clientHeight;
  light(chosen >= 0 ? chosen : Math.max(0, heads.findLastIndex(head => placeOf(head) <= line)));
}

export function startParts() {
  const free = event => {
    if (!$('parts').contains(event.target)) chosen = -1;
  };
  for (const type of ['touchstart', 'pointerdown', 'wheel', 'keydown']) addEventListener(type, free, { passive: true, capture: true });
  main.addEventListener('scroll', markPart, { passive: true });
  addEventListener('resize', markPart);
}
