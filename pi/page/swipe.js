// What fingers do on the page besides tapping and scrolling. Sideways, the pages follow the finger:
// one finger goes to the next tab, or through the pages of the settings, two fingers go back (to the right) and forward (to the left).
// And whatever can be tapped gives way as soon as a finger is on it.
import { $ } from './dom.js';
import { machine, ownScreen } from './machine.js';
import { begin, follow, grab, leaving, release, useFingers } from './panes.js';
import { startPull } from './pull.js';
import { ripple } from './ripple.js';
import { Speed } from './spring.js';

// where a finger that moves sideways means something else
const OWN = 'input,select,textarea,label.s,.strip,#kbd,video[controls]';
const FIRST = 8;                  // pixels after which it is clear whether a finger goes sideways
const AFTER = 3000;               // milliseconds after a swipe in which taps need help, see tapAgain
const SLACK = 15;                 // and what the browser keeps to itself before it tells of a movement

// The swipe that is under way: { fingers, base, caught, sideways, speed }.
// A finger: where it came down (startX, startY), how far it has moved (x, y),
// and how far the first finger had moved when this one came down (firstX, firstY).
// base: how far the pages were when the fingers had not moved yet.
let swipe = null;
let pressed = null;               // the button under the finger
let wave = null;                  // and the ripple on it
let swiped = -1e9;                // when the last swipe ended
let tap = null;                   // what a finger is on that came down soon after it, and has not moved yet

const zoomed = () => window.visualViewport && visualViewport.scale > 1.1;
const closed = () => machine.setup != null
  || document.body.classList.contains('kb')
  || ['sheet', 'dark', 'count', 'bye'].some(id => !$(id).hidden);
const own = target => target.closest && target.closest(OWN);

// Sideways belongs to us and not to the browser, which would go back by itself.
// No zoom on the machine, because two fingers would zoom a little on every swipe.
// A zoomed page on a phone moves freely.
function claimSideways() {
  for (const element of [document.documentElement, document.querySelector('main')]) {
    element.style.touchAction = ownScreen ? 'pan-y' : zoomed() ? '' : 'pan-y pinch-zoom';
  }
}

function listen(type, act, passive = true) {
  addEventListener(type, act, { passive, capture: true });
}

// Two fingers that move apart are a zoom and no swipe.
function apart(fingers, least = 12) {
  const [a, b] = fingers;
  return Math.hypot(a.x - b.x - b.firstX, a.y - b.y - b.firstY) > Math.max(least, Math.abs(b.x) * .6);
}

function track(event) {
  for (const touch of event.changedTouches) {
    const finger = swipe && swipe.fingers[touch.identifier];
    if (finger) {
      finger.x = touch.clientX - finger.startX;
      finger.y = touch.clientY - finger.startY;
    }
  }
}

// How far all fingers have moved sideways, taken together.
function middle() {
  const fingers = Object.values(swipe.fingers);
  return fingers.reduce((sum, finger) => sum + finger.x, 0) / fingers.length;
}

// Ends the swipe without a decision: the open page goes back to its place.
function giveUp() {
  if (swipe && (swipe.sideways || swipe.caught)) release(0, false);
  swipe = null;
}

function press(target, touch) {
  letUp();
  pressed = target.closest && target.closest('button:not(:disabled),a[href]');
  if (!pressed) return;
  wave = ripple(pressed, touch.clientX, touch.clientY);
  pressed.classList.add('tap_');
}

// later: a quick tap has to be seen too
function letUp(later) {
  const button = pressed;
  pressed = null;
  if (!button) return;
  if (!later && wave) wave.remove();
  wave = null;
  if (later) setTimeout(() => button != pressed && button.classList.remove('tap_'), 90);
  else button.classList.remove('tap_');
}

// For a while after a quick swipe the browser believes that something still glides, and a tap would only stop that:
// the button never hears of it. So these taps are passed on from here, and the browser keeps out of it.
function tapAgain(event) {
  const target = tap.target && tap.target.closest('button,a[href],label,input:not([type=range]),textarea');
  if (tap.target && !target) return;                       // a list or a slider: those only the browser can open
  event.preventDefault();
  tap = null;
  if (!target) return;
  if (target.matches('input,textarea')) target.focus();
  target.click();
}

export function startSwipes() {
  claimSideways();
  if (ownScreen) document.documentElement.style.userSelect = 'none';       // a finger scrolls, it never marks text
  if (window.visualViewport) visualViewport.addEventListener('resize', claimSideways);
  startPull(event => !closed() && !own(event.target));

  listen('touchstart', event => {
    const alone = event.touches.length == event.changedTouches.length;
    if (alone) {
      giveUp();
      press(event.target, event.touches[0]);
      tap = event.timeStamp - swiped < AFTER ? { target: event.target, x: event.touches[0].clientX, y: event.touches[0].clientY } : null;
      swipe = { fingers: {}, base: 0 };
    }
    if (!swipe) return;
    for (const touch of event.changedTouches) {
      // On a phone the edges belong to the browser, which goes back from there.
      const atEdge = !ownScreen && (touch.clientX < 24 || touch.clientX > innerWidth - 24);
      if (closed() || zoomed() || own(touch.target) || atEdge) {
        giveUp();
        return;
      }
      const first = Object.values(swipe.fingers)[0] || { x: 0, y: 0 };
      const far = swipe.base + (alone ? 0 : middle());
      swipe.fingers[touch.identifier] = { startX: touch.clientX, startY: touch.clientY, x: 0, y: 0, firstX: first.x, firstY: first.y };
      swipe.base = far - middle();                          // the pages do not jump when a finger comes along
      swipe.speed = new Speed();
      swipe.speed.add(event.timeStamp, middle());
    }
    if (event.touches.length > 2) return giveUp();
    if (alone) {
      const far = grab();
      if (far != null) {
        swipe.caught = true;
        swipe.base = far;
        // Whoever taps while the new page is still coming to rest means what is under the finger, but not on the page that leaves.
        if (leaving(event.target)) {
          tap.target = null;
          letUp();
        }
      }
    }
    useFingers(event.touches.length, !swipe.sideways);
  });

  listen('touchmove', event => {
    track(event);
    const { clientX, clientY } = event.touches[0];
    if (tap && (event.touches.length > 1 || Math.hypot(clientX - tap.x, clientY - tap.y) > FIRST)) tap = null;
    if (!swipe) return;
    const fingers = Object.values(swipe.fingers);
    if (!swipe.sideways) {
      const clear = fingers.find(finger => Math.hypot(finger.x, finger.y) > FIRST);
      if (!clear) return;
      letUp();
      if (Math.abs(clear.y) > Math.abs(clear.x)) return giveUp();
      swipe.sideways = true;
      swipe.base -= Math.max(-SLACK, Math.min(SLACK, middle()));                // they start from where they are
      begin();
    }
    if (fingers.length > 1 && !ownScreen && apart(fingers, 30)) return giveUp();
    swipe.speed.add(event.timeStamp, middle());
    follow(swipe.base + middle());
    // On a phone: fingers that move apart zoom as always, fingers that move together do not zoom a little by accident.
    if (fingers.length > 1 && event.cancelable && !ownScreen && !apart(fingers)) event.preventDefault();
  }, ownScreen);

  // The browser scrolls with this finger, so it is not ours. Two fingers it takes for a zoom before that is clear: see touchmove.
  listen('pointercancel', event => {
    if (event.pointerType != 'touch') return;
    tap = null;
    letUp();
    if (!swipe || Object.keys(swipe.fingers).length < 2) giveUp();
  });

  listen('touchcancel', () => {
    tap = null;
    letUp();
    giveUp();
  });

  listen('touchend', event => {
    letUp(true);
    if (tap && !event.touches.length) tapAgain(event);
    track(event);
    if (!swipe) return;
    const fingers = Object.values(swipe.fingers);
    if (!swipe.sideways || closed() || fingers.length > 1 && apart(fingers)) return giveUp();
    const speed = swipe.speed.at(event.timeStamp);
    swipe = null;
    swiped = event.timeStamp;
    release(speed, true);
  }, false);
}
