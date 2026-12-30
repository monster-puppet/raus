// Swipes: one finger goes to the next tab, two fingers go back (to the right) and forward (to the left).
// It counts when the fingers leave, so a late second finger is no problem.
import { $ } from './dom.js';
import { machine, ownScreen } from './machine.js';
import { TAB_ORDER, back, show, tab } from './tabs.js';

// where a finger that moves sideways means something else
const OWN = 'input,select,textarea,label.s,.strip,#kbd,video[controls]';

// The swipe that is under way: { fingers, began, sideways }.
// A finger: where it came down (startX, startY), how far it has moved (x, y),
// and how far the first finger had moved when this one came down (firstX, firstY).
let swipe = null;

const zoomed = () => window.visualViewport && visualViewport.scale > 1.1;
const closed = () => machine.setup != null
  || document.body.classList.contains('kb')
  || ['sheet', 'dark', 'count', 'bye'].some(id => !$(id).hidden);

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
function apart(fingers) {
  const [a, b] = fingers;
  return Math.hypot(a.x - b.x - b.firstX, a.y - b.y - b.firstY) > Math.max(12, Math.abs(b.x) * .6);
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

export function startSwipes() {
  claimSideways();
  if (ownScreen) document.documentElement.style.userSelect = 'none';       // a finger scrolls, it never marks text
  if (window.visualViewport) visualViewport.addEventListener('resize', claimSideways);

  listen('touchstart', event => {
    if (event.touches.length == event.changedTouches.length) swipe = { fingers: {}, began: event.timeStamp };
    if (!swipe) return;
    for (const touch of event.changedTouches) {
      // On a phone the edges belong to the browser, which goes back from there.
      const atEdge = !ownScreen && (touch.clientX < 24 || touch.clientX > innerWidth - 24);
      if (closed() || zoomed() || touch.target.closest && touch.target.closest(OWN) || atEdge) {
        swipe = null;
        return;
      }
      const first = Object.values(swipe.fingers)[0] || { x: 0, y: 0 };
      swipe.fingers[touch.identifier] = { startX: touch.clientX, startY: touch.clientY, x: 0, y: 0, firstX: first.x, firstY: first.y };
    }
    if (event.touches.length > 2) swipe = null;
  });

  listen('touchmove', event => {
    track(event);
    if (!swipe) return;
    const fingers = Object.values(swipe.fingers);
    if (!swipe.sideways) {
      for (const finger of fingers) {
        if (Math.hypot(finger.x, finger.y) > 12) {
          if (Math.abs(finger.y) > Math.abs(finger.x)) {
            swipe = null;
            return;
          }
          swipe.sideways = true;
        }
      }
    }
    // On a phone: fingers that move apart zoom as always, fingers that move together do not zoom a little by accident.
    if (fingers.length > 1 && swipe.sideways && event.cancelable && !ownScreen && !apart(fingers)) event.preventDefault();
  }, ownScreen);

  listen('touchcancel', () => {
    swipe = null;
  });

  listen('touchend', event => {
    track(event);
    const ended = swipe;
    swipe = null;
    if (!ended || closed() || event.timeStamp - ended.began > 1000) return;
    const fingers = Object.values(ended.fingers);
    const two = fingers.length > 1;
    const x = fingers.reduce((sum, finger) => sum + finger.x, 0) / fingers.length;
    const clear = fingers.every(finger => finger.x * x > 0 && Math.abs(finger.x) > (two ? 45 : 70) && Math.abs(finger.x) > 2 * Math.abs(finger.y));
    if (!clear || two && apart(fingers)) return;
    if (two) {
      if (x > 0) back();
      else history.forward();
      return;
    }
    const next = TAB_ORDER[TAB_ORDER.indexOf(tab) + (x < 0 ? 1 : -1)];
    if (next) show(next);
  });
}
