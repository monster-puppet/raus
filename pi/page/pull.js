// Only on the screen of the machine, and only for a page that is longer than the screen: pulled past its top or its end, the page follows with more and more resistance and springs back,
// and when it runs into its end by itself it bounces a little. Phones do that on their own.
// The scrolling itself is left to the browser, which does it without waiting for the page.
import { $ } from './dom.js';
import { ownScreen } from './machine.js';
import { letGo, resist, Speed, unresist } from './spring.js';
import { tab } from './tabs.js';

const main = document.querySelector('main');
const BACK = 3;                   // pixels that the finger goes back before the page is let go: from there on it scrolls again

let page = null;                  // the element that is pulled
let moving = null;                // the movement after it was let go
let finger = null;                // { scrolls, from (where the pull began), y, furthest, speed }
let place = 0;                    // how far the page has scrolled,
let most = 0;                     // how far it can
let height = 0;
let before = null;                // the last [time, place] of a page that runs by itself after the finger has left
let running = 0;                  // and how fast it was

const look = y => ({ translate: `0 ${y}px` });

function letBack(speed) {
  if (moving) moving.stop();
  const element = page;
  const from = element.pulled || 0;
  element.style.translate = '';
  element.pulled = 0;
  moving = letGo(from, speed, [[element, look]], () => {
    moving = null;
  });
}

function pull(far) {
  page.pulled = resist(far, height);
  page.style.translate = `0 ${page.pulled}px`;
}

const atEnd = way => way > 0 ? place <= 0 : place >= most - 1;       // way: 1 the finger goes down, -1 up

export function startPull(allowed) {
  if (!ownScreen) return;
  main.style.overscrollBehaviorY = 'none';                 // a finger that begins at the end can still scroll back
  const listen = (type, act) => addEventListener(type, act, { passive: true, capture: true });

  listen('touchstart', event => {
    before = null;
    if (finger && finger.from != null) letBack(0);
    finger = null;
    const touch = event.touches[0];
    if (event.touches.length > 1 || !allowed(event) || !main.contains(touch.target)) return;
    place = main.scrollTop;
    most = main.scrollHeight - main.clientHeight;
    height = main.clientHeight;
    if (most < 1 && !moving) return;                        // all of it can be seen: nothing to pull
    finger = { scrolls: false, from: null, y: touch.clientY, furthest: 0, speed: new Speed() };
    if (moving) {                                           // caught on its way back
      const y = moving.at();
      moving.stop();
      moving = null;
      finger.from = touch.clientY - unresist(y, height);
      finger.furthest = touch.clientY - finger.from;
      page.pulled = y;
      page.style.translate = `0 ${y}px`;
    } else {
      page = $(tab);
    }
  });

  // the browser says so when it takes the finger for scrolling
  listen('pointercancel', event => {
    if (finger && event.pointerType == 'touch') finger.scrolls = true;
  });

  listen('scroll', event => {
    if (event.target != main) return;
    place = main.scrollTop;
    if (!before) return;
    const [time, last] = before;
    if (event.timeStamp - time > 200) {
      before = null;                                       // it had come to rest
    } else if (place <= 0 || place >= most - 1) {
      before = null;
      if (Math.abs(running) > 300) letBack(-Math.sign(running) * Math.min(1500, Math.abs(running) * .5));
    } else if (event.timeStamp > time) {
      running = 1000 * (place - last) / (event.timeStamp - time);
      before = [event.timeStamp, place];
    }
  });

  listen('touchmove', event => {
    if (!finger || !finger.scrolls) return;
    const y = event.touches[0].clientY;
    const way = Math.sign(y - finger.y);
    finger.y = y;
    finger.speed.add(event.timeStamp, y);
    if (finger.from == null) {
      if (!way || !atEnd(way)) return;
      finger.from = y - way;
      finger.furthest = 0;
    }
    const far = y - finger.from;
    if (Math.abs(far) > Math.abs(finger.furthest) && far * finger.furthest >= 0) {
      finger.furthest = far;
    } else if (Math.abs(far) < Math.abs(finger.furthest) - BACK || far * finger.furthest < 0) {
      finger.from = null;
      letBack(0);
      return;
    }
    if (moving) {
      moving.stop();
      moving = null;
    }
    pull(far);
  });

  listen('touchend', event => {
    if (!finger) return;
    const { from, scrolls, speed } = finger;
    finger = null;
    if (from != null) {
      letBack(speed.at(event.timeStamp) * .3);
    } else if (scrolls) {
      running = -speed.at(event.timeStamp);
      before = [event.timeStamp, place];
    }
  });

  listen('touchcancel', () => {
    if (finger && finger.from != null) letBack(0);
    finger = null;
  });
}
