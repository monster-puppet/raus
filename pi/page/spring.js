// The movement of everything that a finger lets go of: a spring that takes over the speed of the finger and comes to rest at 0.
// The browser gets the whole movement at once and draws it by itself, so it stays smooth while the page is busy.
import { still } from './dom.js';

const limit = (value, low, high) => Math.min(high, Math.max(low, value));

// How far something follows a finger where there is nothing more to come: less and less, and never as far as its own size.
export const resist = (far, size) => Math.sign(far) * size * (1 - 1 / (Math.abs(far) * .55 / size + 1));
// the way back: how far the finger has gone for that
export const unresist = (seen, size) => Math.sign(seen) * size / .55 * (1 / (1 - Math.min(.95, Math.abs(seen) / size)) - 1);

// How fast a finger moves, in pixels per second, from where it was in the last tenth of a second.
export class Speed {
  constructor() {
    this.marks = [];
  }

  add(time, place) {
    this.marks.push([time, place]);
    if (this.marks.length > 12) this.marks.shift();
  }

  at(time) {
    const last = this.marks[this.marks.length - 1];
    if (!last || time - last[0] > 100) return 0;           // it stood still before it left
    const older = this.marks.filter(mark => mark[0] < last[0]);
    const first = older.find(mark => last[0] - mark[0] < 100) || older[older.length - 1];
    return first ? 1000 * (last[1] - first[1]) / (last[0] - first[0]) : 0;
  }
}

// Lets go at the place `from` with this speed. parts: [element, place => what it looks like there].
// Gives { at(): where it is now, stop() }. done is called at rest, but not after stop().
export function letGo(from, speed, parts, done) {
  // a fast finger makes the spring as fast as itself, so it never shoots past the end
  const towards = from ? -Math.sign(from) * speed : 0;
  const pull = limit(from ? towards / Math.abs(from) : 0, 18, 34);
  const start = towards > pull * Math.abs(from) && from ? -pull * from : speed;
  const place = seconds => (from + (start + pull * from) * seconds) * Math.exp(-pull * seconds);
  const places = [];
  if (!still.matches) {
    for (let i = 0; i < 90 && (i < 12 || Math.abs(place(i / 60)) > .3); i++) places.push(place(i / 60));
  }
  places.push(0, 0);
  return play(places, place, parts, done);
}

// The same at one speed, for something that has to be out of the way.
export function goStraight(from, speed, parts, done) {
  const time = still.matches ? 0 : Math.abs(from) / speed;
  return play([from, 0], seconds => from * (1 - Math.min(1, seconds / (time || 1))), parts, done, time);
}

// place: where it is after so many seconds. places: the same, one for every sixtieth of a second, or for both ends.
function play(places, place, parts, done, time = (places.length - 1) / 60) {
  const moves = parts.map(([element, look]) => element.animate(places.map(look), { duration: 1000 * time }));
  moves[0].onfinish = done;
  return {
    at: () => moves[0].playState == 'finished' ? 0 : place((moves[0].currentTime || 0) / 1000),
    stop() {
      moves[0].onfinish = null;
      for (const move of moves) move.cancel();
    },
  };
}
