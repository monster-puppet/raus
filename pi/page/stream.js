// The stream on the Sort tab: every bean the machine counts swims through once,
// the pale ones are blown onto the orange lines. The numbers are real, the single beans are a drawing.
import { $, make, still } from './dom.js';
import { machine } from './machine.js';
import { tab } from './tabs.js';

const chance = Math.random;
const mix = (a, b, t) => a + (b - a) * t;
const clamp = v => Math.max(0, Math.min(1, v));
const smooth = t => {
  t = clamp(t);
  return t * t * (3 - 2 * t);
};

let canvas;                  // the canvas behind the big words
let pen;
let width = 0;               // size of the canvas on the page
let height = 0;
let density = 1;             // pixels of the screen for one pixel of the page, at most 2
let gate = 0;                // where the air nozzles are, from the left
let middle;                  // height of the middle lane
let size;                    // size of a bean
let low;                     // height of the lines for the pale beans
let background;              // everything that stands still, drawn once
let puffPicture;
let ringPicture;
let ink;                     // the colours of the look, see INKS
let beanPictures;            // two good beans and a pale one
let beans = [];              // the beans on their way
let coming = [];             // the beans that start soon: [second, pale or not]
let puffs = [];              // when each puff of air began
let counted = null;          // the numbers of the last time: [good, pale]
let running = false;
let visible = false;
let stoppedAt = 0;
let frame = 0;
let plannedUntil = 0;
let lastTime = 0;
let lane = 0;
let row = 0;
let late = 0;                // how many answers in a row said that a camera is too slow
let tired = false;           // that happened in this batch: no more movement until the next one

// What is drawn on the photo, for the bright and the dark look.
const INKS = {
  bright: { good: [['#4f2a15', '#d9b48a'], ['#6b3c20', '#e2c099']], line: '60,38,18', light: '90,62,34', air: '96,142,172', word: '#3b332a', out: '#a33a0a', way: '190,84,36', nozzle: '#6d6256', pale: '#fff6dd', edge: '#94702f' },
  dark: { good: [['#c4875a', '#3a2012'], ['#d69a6c', '#432616']], line: '255,236,214', light: '246,235,210', air: '214,234,246', word: '#e2d9cb', out: '#ffb491', way: '242,166,127', nozzle: '#d8d2c8', pale: '#f6dda6', edge: '#8a6a35' },
};

// A still picture instead of movement, for people who want it.
const calm = () => still.matches || tired;
// On the screen of the Pi itself it moves at 20 pictures per second, and not at all if a camera gets below 95 % of its own:
// the sorting needs the Pi more than the drawing does.
const ENOUGH = .95;
const slow = () => location.hostname == 'localhost' && !machine.virtual;
const next = () => slow() ? setTimeout(() => requestAnimationFrame(step), 40) : requestAnimationFrame(step);   // 40 ms, then the next of the 60 per second

// A small canvas that is drawn once. After that only pictures are copied.
function picture(w, h, draw) {
  const c = make('canvas', { width: Math.ceil(w * density), height: Math.ceil(h * density) });
  const x = c.getContext('2d');
  x.scale(density, density);
  draw(x);
  return c;
}

function fade(gradient, ...stops) {
  stops.forEach(([place, tint]) => gradient.addColorStop(place, tint));
  return gradient;
}

// The height of lane i (0 to 6) at the place x, and the way of a pale bean of row r after the nozzles.
function goodPath(i, x) {
  const u = (x - gate) / width;
  return middle + height * (-.035 * Math.sin(u * 5) - .05 * smooth(u * 2) + (i - 3) * .075 * (.5 + .5 * smooth(Math.abs(u) * 2.4)));
}
const palePath = (i, r, x) => mix(goodPath(i, x), low + (r - 1) * height * .045, smooth((x - gate) / width / .3));

// Everything that stands still, and one picture of every bean, is drawn once for this size.
function prepare() {
  ink = INKS[document.documentElement.dataset.look] || INKS.bright;
  density = Math.min(2, devicePixelRatio || 1);
  gate = width * .45;
  middle = height * .47;
  low = height * .9;
  size = Math.max(18, Math.min(26, height * .078));
  beans = [];
  puffs = [];
  canvas.width = Math.round(width * density);
  canvas.height = Math.round(height * density);

  beanPictures = [...ink.good, [ink.pale, ink.edge]].map(([body, crease], n) => picture(size * 2, size * 2, x => {
    x.translate(size, size);
    x.rotate(.62);
    x.fillStyle = body;
    x.beginPath();
    x.ellipse(0, 0, size * .36, size * .5, 0, 0, 7);
    x.fill();
    x.strokeStyle = crease;
    x.lineWidth = size * .09;
    if (n == 2) x.stroke();      // the pale one has an edge, to be seen on the bright photo
    x.beginPath();
    x.moveTo(0, -size * .4);
    x.bezierCurveTo(-size * .2, -size * .12, size * .2, size * .12, 0, size * .4);
    x.stroke();
  }));

  ringPicture = picture(size * 2.4, size * 2.4, x => {
    x.strokeStyle = '#ff7a42';
    x.lineWidth = 3;
    x.beginPath();
    x.arc(size * 1.2, size * 1.2, size * .95, 0, 7);
    x.stroke();
  });

  puffPicture = picture(64, 64, x => {
    x.fillStyle = fade(x.createRadialGradient(32, 32, 0, 32, 32, 32), [0, `rgb(${ink.air})`], [.4, `rgba(${ink.air},.42)`], [1, `rgba(${ink.air},0)`]);
    x.fillRect(0, 0, 64, 64);
  });

  background = picture(width, height, x => {
    const line = (from, path) => {
      x.beginPath();
      for (let at = from; at <= width + 6; at += 5) x.lineTo(at, path(at));
      x.stroke();
    };
    // seven lanes for the good beans, three lines for the pale ones
    x.strokeStyle = `rgba(${ink.line},.2)`;
    for (let i = 0; i < 7; i++) line(0, at => goodPath(i, at));
    x.lineWidth = 2.2;
    x.strokeStyle = fade(x.createLinearGradient(gate, 0, width * .75, 0), [0, `rgba(${ink.way},.3)`], [1, `rgba(${ink.way},1)`]);
    for (let r = 0; r < 3; r++) line(gate, at => palePath(3, r, at));
    // the light of the cameras
    const top = middle - height * .17;
    x.fillStyle = fade(x.createLinearGradient(0, top, 0, top + height * .34), [0, `rgba(${ink.light},0)`], [.3, `rgba(${ink.light},.9)`], [.7, `rgba(${ink.light},.9)`], [1, `rgba(${ink.light},0)`]);
    x.fillRect(gate - .8, top, 1.6, height * .34);
    // the nozzle
    x.fillStyle = ink.nozzle;
    x.fillRect(gate - 4, middle - height * .195, 8, 9);
    x.fillStyle = '#f2a67f';
    x.beginPath();
    x.roundRect(gate - 12, middle - height * .195 - 13, 24, 15, 3);
    x.fill();
    // the two words at the right edge
    x.font = '600 16px Inter,system-ui,sans-serif';
    x.textAlign = 'right';
    x.fillStyle = ink.word;
    x.fillText('Good', width * .9, goodPath(0, width * .9) - size * .8);
    x.fillStyle = ink.out;
    x.fillText('Pale, out', width * .9, low - height * .045 - size * .75);
  });
}

// A bean starts at the second t. pale: it will be blown out.
function born(t, pale) {
  lane = (lane + 3) % 7;
  if (pale) row = (row + 1) % 3;
  // every bean lies differently, turns slowly, and is a little off its lane: otherwise they look like a pattern
  const loose = { a: chance() * 6.3, turn: (chance() - .5) * 1.6, off: (chance() - .5) * size * .5, big: .88 + chance() * .24 };
  beans.push({ ...loose, t, p: pale, i: lane, r: row, v: width * (.34 + chance() * .012), c: pale ? 2 : chance() * 2 | 0 });
}

function put(image, x, y, w, h = w) {
  pen.drawImage(image, x - w / 2, y - h / 2, w, h);
}

function putBean(bean, image, x, y, w, t) {
  pen.save();
  pen.translate(x, y + bean.off);
  pen.rotate(bean.a + bean.turn * (t - bean.t));
  put(image, 0, 0, w * bean.big);
  pen.restore();
}

// The picture at the second t.
function paint(t) {
  pen.setTransform(density, 0, 0, density, 0, 0);
  pen.clearRect(0, 0, width, height);
  pen.drawImage(background, 0, 0, width, height);

  puffs = puffs.filter(began => t - began < .55);
  for (const began of puffs) {
    const age = (t - began) / .55;
    const grow = 1 - (1 - clamp(age * 2.6)) ** 2;
    const drift = smooth((age - .35) / .65) * .8;
    for (let i = 0; i < 10; i++) {
      const e = mix((i + .6) / 10 * grow, (i + 4) / 12.5, drift);
      const s = mix(7, height * .13, e) * (1 + age * .35);
      pen.globalAlpha = .9 * (1 - age) ** 2 * (1 - e * .55);
      put(puffPicture, gate, middle - height * .195 + 10 + e * height * .36, s, s * 2.2);
    }
  }
  pen.globalAlpha = 1;

  beans = beans.filter(bean => {
    const x = bean.v * (t - bean.t) - 12;
    const fromGate = Math.abs(x - gate);
    if (x > width + 14) return false;
    if (!bean.p) {
      putBean(bean, beanPictures[bean.c], x, goodPath(bean.i, x), size * 2, t);
      return true;
    }
    const y = x > gate ? palePath(bean.i, bean.r, x) : goodPath(bean.i, x);
    const ring = clamp(1 - Math.abs(x - gate - width * .05) / (width * .14));
    if (!bean.h && x > gate - width * .02) {
      bean.h = 1;
      puffs.push(t);
    }
    putBean(bean, beanPictures[2], x, y, size * (2.5 + .7 * clamp(1 - fromGate / (width * .09))), t);
    if (ring) {
      pen.globalAlpha = ring;
      put(ringPicture, x, y + bean.off, size * 2.4);
      pen.globalAlpha = 1;
    }
    return true;
  });
}

// One frame of the moving picture.
function step(ms) {
  frame = 0;
  if (!visible || !running && ms - stoppedAt > 600) {
    beans = [];
    coming = [];
    return;
  }
  if (running && calm()) return go();
  const t = ms / 1000;
  while (coming.length && coming[0][0] <= t) {
    const [start, pale] = coming.shift();
    if (t - start < .6) born(start, pale);
  }
  paint(t);
  frame = next();
}

// Starts the movement, or draws the still picture.
function go() {
  if (!running || !visible) return;
  if (!calm()) {
    frame = frame || next();
    return;
  }
  beans = [];
  puffs = [];
  for (let i = 0; i < 48; i++) born(-i / 16, i % 11 == 5);
  paint(0);
  beans = [];
}

// The canvas got another size, or became visible.
function fit() {
  const w = canvas.clientWidth;
  const h = canvas.clientHeight;
  visible = w > 0 && h > 0;
  if (visible && (w != width || h != height || !background)) {
    width = w;
    height = h;
    prepare();
  }
  go();
}

export function startStream() {
  canvas = $('cv');
  pen = canvas.getContext('2d');
  new ResizeObserver(fit).observe(canvas);
  const redraw = () => {
    background = 0;
    fit();
  };
  document.fonts.ready.then(redraw);       // the words in the picture need the font
  new MutationObserver(redraw).observe(document.documentElement, { attributeFilter: ['data-look'] });
}

// Called with every answer of the machine: good and pale beans so far, or null for good when no batch runs.
export function feed(good, pale) {
  const was = running;
  late = slow() && Object.values(machine.how).some(camera => camera.fps < ENOUGH * machine.prefs.fps) ? late + 1 : 0;      // one hiccup is nothing
  tired = was && (tired || late > 1);
  running = good !== null;
  canvas.classList.toggle('on', running);
  if (!running) {
    if (was) stoppedAt = performance.now();
    counted = null;
    coming = [];
    return;
  }
  const t = performance.now() / 1000;
  const [moreGood, morePale] = counted ? [good - counted[0], pale - counted[1]] : [0, 0];
  counted = [good, pale];
  if (!was) go();
  if (calm() || tab != 'sort' || document.hidden || !(moreGood > 0 || morePale > 0)) return;
  // The machine tells its numbers twice a second. The new beans are spread evenly until the next time.
  const fresh = [...Array(Math.max(0, Math.min(40, moreGood))).fill(0), ...Array(Math.max(0, Math.min(20, morePale))).fill(1)].sort(() => chance() - .5);
  const from = Math.max(t, plannedUntil);
  const span = Math.max(.35, Math.min(.9, t - lastTime)) * (from - t > .25 ? .8 : 1);
  lastTime = t;
  plannedUntil = from + span;
  fresh.forEach((isPale, i) => coming.push([from + (i + .2 + chance() * .6) * span / fresh.length, isPale]));
  go();
}
