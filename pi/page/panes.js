// Two pages next to each other while a finger moves them: the open one, and the one that comes in beside it.
// The new page is open as soon as the finger lets go. What is left of the way is only movement, and a finger can catch it.
import { $ } from './dom.js';
import { goStraight, letGo, resist, unresist } from './spring.js';
import { arrange, arrive, beforeShow, calm, lineAt, neighbour, onPeek, prepare, sub, tab } from './tabs.js';

const FLICK = 250;                // pixels per second: from here on the direction of the finger counts, and not how far it went
const main = document.querySelector('main');
let line = null;                  // the line under the tabs

let current = null;               // the element of the open page. null: nothing is moving
let side = null;                  // the page beside it: { element, place, delta, way (1 right, -1 left), scroll, line }
let x = 0;                        // where the open page is
let moving = null;                // the movement after the finger has let go
let caught = false;               // a finger has stopped it
let fingers = 1;
let nothing = {};                 // the ways on which there is no page
let width, height, here;          // measured once, when the finger begins
let top;                          // where the pages begin, measured when the one beside is opened

const shift = far => `translate3d(${far}px,0,0)`;
const lineBetween = at => {
  const part = side && side.line ? Math.min(1, Math.abs(at) / width) : 0;
  const [left, wide] = here.map((value, i) => part ? value + (side.line[i] - value) * part : value);
  return `translateX(${left}px) scaleX(${wide / 100})`;
};

function draw() {
  current.style.transform = shift(x);
  if (side) side.element.style.transform = shift(x + side.way * width);
  if (here) line.style.transform = lineBetween(x);
}

// The page beside the open one is held at its place in the window, whatever the open one has scrolled.
function hold(page, scrolled) {
  page.element.classList.add('beside_');
  page.element.style.top = top + scrolled - page.scroll + 'px';
  page.element.style.height = Math.max(0, page.scroll + height - top) + 'px';
}

function free(element) {
  element.classList.remove('beside_');
  element.style.top = element.style.height = element.style.transform = '';
}

function shut() {
  if (!side) return;
  free(side.element);
  side = null;
  arrange();
}

// Settings and its pages are both inside the tab Settings, every other page is a tab.
const elementOf = ([key, page], inside) => inside ? $(page ? 'subs' : 'menu') : $(key);

function open(way) {
  const next = neighbour(way, fingers);
  const inside = !!next && next.place[0] == tab;
  const element = elementOf([tab, sub], inside);
  if (element != current) {
    current.style.transform = '';
    current = element;
  }
  if (!next || elementOf(next.place, inside) == current) {
    nothing[way] = true;
    return;
  }
  const scroll = main.scrollTop;
  top = current.offsetTop;
  side = { ...next, way, scroll: 0, element: elementOf(next.place, inside), line: inside ? null : lineAt(next.place[0]) };
  prepare(next.place);
  hold(side, scroll);
  side.element.hidden = false;
  if (onPeek[next.place[0]]) onPeek[next.place[0]]();
}

// A finger begins to move sideways.
export function begin() {
  if (current) return;
  calm();
  current = $(tab);
  x = 0;
  caught = false;
  nothing = {};
  width = main.clientWidth;
  height = main.clientHeight;
  here = lineAt(tab);
  line = $('ind');
  line.style.transition = 'none';
}

// The pages follow. far: how far the finger has gone from where they are at rest.
export function follow(far) {
  if (!current) return;
  const way = far < 0 ? 1 : -1;
  if (far && (!side || side.way != way)) {
    caught = false;
    shut();
    if (!nothing[way]) open(way);
  }
  x = side ? Math.max(-width, Math.min(width, far)) : resist(far, width);
  draw();
}

// How many fingers are down: two go through the history, one goes to the neighbour.
// caught: they only hold what is moving already, so both pages stay.
export function useFingers(count, caught) {
  if (fingers == count) return;
  fingers = count;
  nothing = {};
  if (!caught) shut();
}

// Everything that moves, and what it looks like while the open page is at a place.
function looks() {
  const parts = [[current, at => ({ transform: shift(at) })]];
  const { element, way } = side || {};
  if (side) parts.push([element, at => ({ transform: shift(at + way * width) })]);
  if (here) parts.push([line, at => ({ transform: lineBetween(at) })]);
  return parts;
}

// The finger lets go. decided: false if it only stopped the movement, or if the browser took it away.
export function release(speed, decided) {
  if (!current) return;
  if (!side) speed *= .5;
  const fast = Math.abs(speed) > FLICK;
  if (decided && side && caught && fast && speed * x < 0) return goOn(speed);
  if (decided && side && (fast ? speed * side.way < 0 : Math.abs(x) > width / 2)) turn();
  run(speed);
}

function run(speed) {
  moving = letGo(x, speed, looks(), away);
  x = 0;
  draw();                                                  // what is left when the movement ends
}

// One flick after the other: the page that was still on its way comes to its place quickly, and the next one follows it.
function goOn(speed) {
  const way = speed < 0 ? 1 : -1;
  const hurry = Math.max(Math.abs(speed), Math.abs(x) / .12);
  moving = goStraight(x, hurry, looks(), () => {
    moving = null;
    x = 0;
    shut();
    open(way);
    if (side) turn();
    else draw();
    run(speed);
  });
}

// The page beside becomes the open one, and the other way round.
function turn() {
  const next = side;
  const left = { element: current, place: [tab, sub], delta: -next.delta, way: -next.way, scroll: main.scrollTop, line: next.line && here };
  x += next.way * width;
  free(next.element);
  side = left;
  current = next.element;
  here = next.line || here;
  hold(left, next.scroll);
  arrive(next);
  main.scrollTop = next.scroll;
  nothing = {};
  draw();
}

// A finger catches the movement. Gives how far it would have to go for this, or null if nothing moved.
export function grab() {
  if (!moving) return null;
  x = moving.at();
  moving.stop();
  moving = null;
  caught = true;
  draw();
  return side ? x : unresist(x, width);
}

// Is this on the page that is on its way out?
export const leaving = target => !!side && side.element.contains(target);

// Everything at rest, at once.
export function away() {
  if (!current) return;
  if (moving) moving.stop();
  moving = null;
  shut();
  current.style.transform = '';
  current = null;
  x = 0;
  line.style.transition = '';
  if (here) line.style.transform = lineBetween(0);
  here = null;
}

beforeShow.now = away;
addEventListener('resize', away);
