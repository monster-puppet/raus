// The tab Settings: the tiles of the menu, and behind them the pages for calibration,
// the machine (air pressure and trays) and general things (logo, colours, standby). Wi-Fi and firmware have their own files.
import { showBright } from './cameras.js';
import { $, attribute, icon, make, megabytes, number, setOnce, sure, write } from './dom.js';
import { startDrops } from './drop.js';
import { busy, handsOff, link, machine, post, touch } from './machine.js';
import { slider } from './slider.js';
import { showSwitch, startSwitch } from './switch.js';
import { SETTINGS, show, sub, tab } from './tabs.js';
import { needsOwner } from './update.js';
import { network } from './wifi.js';

const { applyLogo, applyLook, systemDark } = window;       // from look.js

const PSI = 14.504;               // so many psi are one bar
const LOOKS = { bright: 'Bright', dark: 'Dark', auto: 'Automatic' };
// minutes until the screen goes dark, and the words for them
// How fast beans are found, against the slowest choice: measured on the Pi with five beans in the picture.
const SIZES = [[384, '384 × 216', '3.3× speed'], [576, '576 × 324', '1.8× speed'], [768, '768 × 432', '1× speed']];      // of the camera pictures
const EXACT = [[true, 'Exact', '1× speed'], [false, 'Fast', '1.2× speed']];      // how the colour of a bean is measured
const STANDBY = [[2, '2 minutes'], [5, '5 minutes'], [10, '10 minutes'], [20, '20 minutes'], [60, '1 hour'], [0, 'Never']];
// the settings of the machine that have a slider: [name, value in words, step]
const MACHINE_SLIDERS = {
  pressure: ['Air pressure', v => v.toFixed(1) + ' bar', .1],
};
// the four sliders of the trays: [name, least, most, step]
const TRAY_SLIDERS = [
  ['Tray 1, shakes per second', 1, 100, 1],
  ['Tray 1, strength', 0, 1, .05],
  ['Tray 2, shakes per second', 1, 100, 1],
  ['Tray 2, strength', 0, 1, .05],
];
// what the calibration does, in its order: [name, what it does]
export const CALIBRATION_STEPS = [
  ['Air', 'Fills up and looks for leaks'],
  ['Valves', 'Opens each valve once'],
  ['Trays', 'Finds the best shaking speed'],
  ['Cameras', 'Lines up both cameras'],
  ['Puffs', 'Learns the right moment to shoot'],
];

export function startSettings() {
  // the menu: every tile shows how things are, and opens its own page
  Object.keys(SETTINGS).forEach((key, i) => {
    const tile = make('button', {
      innerHTML: icon(SETTINGS[key][1]) + '<div><b></b><small></small></div>' + icon('next_'),
      onclick: () => show('mach', key),
    });
    tile.style.setProperty('--i', i);
    tile.id = 'g_' + key;
    tile.querySelector('b').textContent = SETTINGS[key][0];
    $('tiles').append(tile);
  });

  for (const look in LOOKS) {
    const button = make('button', {
      textContent: LOOKS[look],
      onclick: () => {
        try {
          localStorage.look = look;
        } catch (e) {
          // this browser keeps nothing: the choice holds until the page is closed
        }
        chooseLook(look);
      },
    });
    button.dataset.v = look;
    button.setAttribute('role', 'radio');
    $('look').append(button);
  }
  systemDark.onchange = () => chooseLook();
  addEventListener('storage', () => chooseLook());
  setInterval(() => chooseLook(), 30000);     // the day begins and ends while the page is open

  for (const name of ['raus', 'ladn']) {
    const button = make('button', {
      onclick: () => {
        touch();
        showLogo(name);
        post('/prefs', { logo: name });
      },
    });
    button.append(document.querySelector(name == 'raus' ? '.home .logo' : '.home .seal').cloneNode(true));
    button.dataset.v = name;
    button.setAttribute('role', 'radio');
    $('logo').append(button);
  }

  for (const [minutes, words] of STANDBY) {
    const button = make('button', {
      textContent: words,
      onclick: () => {
        touch();
        showStandby(minutes);
        post('/prefs', { standby: minutes });
      },
    });
    button.dataset.v = minutes;
    button.setAttribute('role', 'radio');
    $('stby').append(button);
  }

  for (const [size, words, speed] of SIZES) {
    const button = make('button', {
      textContent: words,
      onclick: () => {
        touch();
        showSize(size);
        post('/prefs', { size });
      },
    });
    button.append(make('small', { textContent: speed }));
    button.dataset.v = size;
    button.setAttribute('role', 'radio');
    $('size').append(button);
  }
  for (const [exact, words, speed] of EXACT) {
    const button = make('button', {
      textContent: words,
      onclick: () => {
        touch();
        showExact(exact);
        post('/prefs', { exact });
      },
    });
    button.append(make('small', { textContent: speed }));
    button.dataset.v = exact;
    button.setAttribute('role', 'radio');
    $('exact').append(button);
  }

  startSwitch('coll', async on => {
    await post('/prefs', { collect: on });
    loadCollected();
  });
  sure($('colld'), async () => {
    await post('/collected', { delete: 'all' });
    loadCollected();
  });

  startSwitch('tlight', on => testPart({ do: 'light', on }));
  for (const n of [1, 2]) {
    startSwitch('ttray' + n, on => {
      machine.shake.on = machine.shake.on.map((before, k) => k == n - 1 ? on : before);
      shakeTrays();
    });
  }
  slider('tshake', 'thz', 'Shakes per second', 1, 100, 1, value => value, shakeTrays);
  slider('tshake', 'tpower', 'Strength', 0, 1, .05, value => Math.round(value * 100) + ' %', shakeTrays);
  for (const n of [1, 2, 3, 4]) {
    $('tvalves').append(make('button', { textContent: n, ariaLabel: 'Valve ' + n, onclick: () => testPart({ do: 'valve', n }) }));
  }
  $('tpump').onclick = () => testPart({ do: 'pump' });
  $('tshow').onclick = () => showBright($('tcams').hidden);

  startDrops();
  $('tray').onclick = () => post(machine.job == 'trays' && busy() ? '/stop' : '/start', { job: 'trays' });
  $('calall').onclick = () => post('/start', { job: 'calibrate' });
}

// Bright, dark or automatic. Without a choice: what this screen has chosen before, or what the device wants.
const look = () => window.chosenLook || document.documentElement.dataset.look;

export function chooseLook(choice) {
  applyLook(choice);
  for (const button of $('look').children) {
    button.setAttribute('aria-checked', button.dataset.v == look());
  }
  if (machine.prefs) showStandby(machine.prefs.standby);
}

function showLogo(name) {
  if (document.documentElement.dataset.logo != name) applyLogo(name);
  for (const button of $('logo').children) attribute(button, 'aria-checked', button.dataset.v == name);
}

function showSize(size) {
  for (const button of $('size').children) attribute(button, 'aria-checked', button.dataset.v == size);
}

function showExact(exact) {
  for (const button of $('exact').children) attribute(button, 'aria-checked', button.dataset.v == String(exact));
}

function showStandby(minutes) {
  for (const button of $('stby').children) attribute(button, 'aria-checked', button.dataset.v == minutes);
  const named = STANDBY.find(entry => entry[0] == minutes) || [0, minutes + ' minutes'];
  const standby = minutes ? 'standby after ' + named[1] : 'no standby';
  writeTile('gen', LOOKS[look()] + ', ' + standby);
}

// A part on its own. The machine closes the cameras for it, so their pictures go away first.
function testPart(wish) {
  showBright(false);
  post('/test', wish);
}

function shakeTrays() {
  testPart({ do: 'trays', on: machine.shake.on, hz: +$('thz').value, power: +$('tpower').value });
}

function showShake(shake) {
  shake.on.forEach((on, n) => showSwitch('ttray' + (n + 1), on));
  $('thz').value = shake.hz;
  $('tpower').value = shake.power;
  $('thz').refresh();
  $('tpower').refresh();
}

// The pressure is measured as long as the page Debug asks for it.
export function lookAtAir() {
  if (tab == 'mach' && sub == 'test' && !document.hidden && $('dark').hidden && !busy()) fetch('/air').catch(() => {});
}

// The pressure in both units, and what is wrong when there is none. The voltage of the sensor tells about its wires.
function showAir(bar, volts, trouble) {
  if (volts != null && volts < .3) trouble = 'No signal from the sensor, check its wires.';
  if (volts > 4.7) trouble = 'The signal is too high, check the wires and the resistors.';
  write($('tbar'), trouble ? '?' : bar.toFixed(1));
  write($('tpsi'), trouble || (bar * PSI).toFixed(1) + ' psi');
  $('dial').classList.toggle('bad', !!trouble);
  $('dial').classList.toggle('over', bar > 2.1);
  $('dial').style.setProperty('--full', trouble ? 0 : Math.min(100, Math.max(0, bar / 2.5 * 100)));
}

// How much data is kept, and how much room is left. Asked when Settings opens and after every change.
export async function loadCollected() {
  let kept = null;
  try {
    kept = await (await fetch('/collected')).json();
  } catch (e) {
    // no answer: the line stays as it is
  }
  if (!kept || kept.error) return;
  const batches = kept.batches == 1 ? '1 batch' : number(kept.batches) + ' batches';
  const room = kept.free_mb == null ? '' : ' ' + (kept.free_mb / 1000).toFixed(1) + '\u00a0GB are free.';
  $('colln').textContent = (kept.batches ? batches + ' kept, ' + megabytes(kept.mb) + '.' : 'Nothing is kept yet.') + room;
  $('colld').hidden = !kept.batches;
}

// The small line of a tile, and the orange dot that says: look here.
function writeTile(key, text, dot) {
  const tile = $('g_' + key);
  const small = tile.querySelector('small');
  if (small.textContent != text) small.textContent = text;
  tile.classList.toggle('new', !!dot);
}

export function drawMenu() {
  const m = machine;
  const calibrating = m.job == 'calibrate' && busy();
  const calibration = calibrating ? 'Running now'
    : !m.ready ? 'Not done yet'
    : m.retime ? 'Needed again, the air pressure was changed'
    : 'Done';
  writeTile('cal', calibration, !m.ready || m.retime);
  writeTile('parts', m.job == 'trays' && busy() ? 'The trays are running' : 'Air ' + m.set.pressure.toFixed(1) + ' bar, trays');
  const testing = m.job == 'test' && busy();
  writeTile('test', m.light ? 'The light is on' : m.shake.on.includes(true) ? 'A tray is shaking' : 'Light, trays, valves, air');
  for (const button of document.querySelectorAll('#m_test button')) button.disabled = busy() && (!testing || button.id == 'tshow' || button.id == 'dgo') && !(m.job == 'drop' && button.closest('#dcard'));
  // between two parts the Pico is away for a moment: then the last pressure stays
  if (m.bar != null) showAir(m.bar, m.volts);
  else if (m.eye) showAir(null, null, m.eye);
  const now = network && network.now;
  writeTile('wifi', !now ? '' : now.ssid ? now.ssid : now.wired ? 'Connected by cable' : 'Not connected');
  const update = link && link.update;
  const found = update && update.found;
  const ready = found && needsOwner(update);
  writeTile('soft', ready ? 'Version ' + found.version + ' is ready' : 'Version ' + m.version, ready);
  writeTile('data', m.prefs.collect ? 'Collecting every batch' : 'Off');
  if (handsOff()) {
    showStandby(m.prefs.standby);
    showLogo(m.prefs.logo);
    showSize(m.prefs.size);
    showExact(m.prefs.exact);
    showSwitch('coll', m.prefs.collect);
    showSwitch('tlight', m.light);
    showShake(m.shake);
  }
}

// The sliders are made once, with the limits that the machine names.
export function makeSliders() {
  for (const key in MACHINE_SLIDERS) {
    const [name, words, step] = MACHINE_SLIDERS[key];
    const [least, most] = machine.limits[key];
    slider('sliders', 's_' + key, name, least, most, step, words, value => post('/settings', { [key]: value }));
  }
  TRAY_SLIDERS.forEach(([name, least, most, step], n) => {
    const words = value => step < 1 ? Math.round(value * 100) + ' %' : value;
    const send = () => post('/trays', { v: [0, 1, 2, 3].map(q => +$('r_' + q).value) });
    slider('trays', 'r_' + n, name, least, most, step, words, send);
  });
}

export function drawCalibrateButton(working) {
  $('calall').disabled = working;
  $('retime').hidden = !machine.retime;
}

export function drawTrayButton(working) {
  const testing = working && machine.job == 'trays';
  setOnce($('tray'), testing, icon(testing ? 'halt' : 'play') + (testing ? 'Stop tray test' : 'Start tray test'));
  $('tray').disabled = working && !testing;
}

// The five steps of the calibration: done, running now, or still to come.
export function drawCalibration(working) {
  const calibrating = machine.job == 'calibrate';
  const lineOf = name => calibrating && machine.lines.find(line => line.startsWith(name + ':'));
  let now = working && calibrating && !machine.question;
  let html = '';
  let count = 0;
  for (const [name, about] of CALIBRATION_STEPS) {
    count++;
    const line = lineOf(name);
    const state = line ? 'ok' : now ? 'now' : '';
    if (state == 'now') now = false;
    html += `<li class="${state}"><i>${line ? '✓' : count}</i><b>${name}</b><small data-t="${name}">${about}</small></li>`;
  }
  const list = $('steps');
  if (list.dataset.k == html) return;
  list.dataset.k = html;
  list.innerHTML = html;
  // a finished step shows what the machine has measured
  for (const small of list.querySelectorAll('small')) {
    const line = lineOf(small.dataset.t);
    if (line) small.textContent = line.slice(small.dataset.t.length + 2);
  }
}

// The sliders follow the machine, unless a finger is on one of them.
export function drawSliders() {
  if (!handsOff()) return;
  for (const key in MACHINE_SLIDERS) {
    $('s_' + key).value = machine.set[key];
    $('s_' + key).refresh();
  }
  machine.tray.forEach((value, n) => {
    $('r_' + n).value = value;
    $('r_' + n).refresh();
  });
}
