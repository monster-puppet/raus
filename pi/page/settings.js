// The tab Settings: the tiles of the menu, and behind them the pages for calibration,
// air pressure, trays and the screen. Wi-Fi and firmware have their own files.
import { showBright } from './cameras.js';
import { $, attribute, icon, make, megabytes, number, setOnce, sure } from './dom.js';
import { busy, handsOff, link, machine, post, touch } from './machine.js';
import { slider } from './slider.js';
import { SETTINGS, show } from './tabs.js';
import { needsOwner } from './update.js';
import { network } from './wifi.js';

const { applyLook, systemDark } = window;       // from look.js

const LOOKS = { bright: 'Bright', dark: 'Dark', auto: 'Automatic' };
// minutes until the screen goes dark, and the words for them
const STANDBY = [[2, '2 minutes'], [5, '5 minutes'], [10, '10 minutes'], [20, '20 minutes'], [60, '1 hour'], [0, 'Never']];
// the settings of the machine that have a slider: [name, value in words, step]
const MACHINE_SLIDERS = {
  pressure: ['Air pressure', v => v.toFixed(1) + ' bar', .1],
};
// the four sliders of the trays: [name, least, most, step]
const TRAY_SLIDERS = [
  ['Tray 1, shakes per second', 42, 70, 1],
  ['Tray 1, strength', 0, 1, .05],
  ['Tray 2, shakes per second', 42, 70, 1],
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

  for (const [on, words] of [[false, 'Off'], [true, 'On']]) {
    const button = make('button', {
      textContent: words,
      onclick: async () => {
        touch();
        showCollect(on);
        await post('/prefs', { collect: on });
        loadCollected();
      },
    });
    button.dataset.v = on;
    button.setAttribute('role', 'radio');
    $('coll').append(button);
  }
  sure($('colld'), async () => {
    await post('/collected', { delete: 'all' });
    loadCollected();
  });

  for (const [on, words] of [[false, 'Off'], [true, 'On']]) {
    const button = make('button', {
      textContent: words,
      onclick: () => {
        touch();
        showLight(on);
        testPart({ do: 'light', on });
      },
    });
    button.dataset.v = on;
    button.setAttribute('role', 'radio');
    $('tlight').append(button);
  }
  for (const [on, words] of [[false, 'Off'], [true, 'On']]) {
    const button = make('button', {
      textContent: words,
      onclick: () => {
        touch();
        showGauge(on);
        testPart({ do: 'gauge', on });
      },
    });
    button.dataset.v = on;
    button.setAttribute('role', 'radio');
    $('tgauge').append(button);
  }
  for (const n of [1, 2]) {
    const button = make('button', {
      textContent: 'Tray ' + n,
      onclick: () => {
        touch();
        machine.shake.on = machine.shake.on.map((on, k) => k == n - 1 ? !on : on);
        showShake(machine.shake);
        shakeTrays();
      },
    });
    button.setAttribute('role', 'switch');
    $('ttrays').append(button);
  }
  slider('tshake', 'thz', 'Shakes per second', 1, 100, 1, value => value, shakeTrays);
  slider('tshake', 'tpower', 'Strength', 0, 1, .05, value => Math.round(value * 100) + ' %', shakeTrays);
  for (const n of [1, 2, 3, 4]) {
    $('tvalves').append(make('button', { textContent: 'Valve ' + n, onclick: () => testPart({ do: 'valve', n }) }));
  }
  $('tpump').onclick = () => testPart({ do: 'pump' });
  $('tshow').onclick = () => showBright($('tcams').hidden);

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

function showStandby(minutes) {
  for (const button of $('stby').children) attribute(button, 'aria-checked', button.dataset.v == minutes);
  const named = STANDBY.find(entry => entry[0] == minutes) || [0, minutes + ' minutes'];
  const standby = minutes ? 'standby after ' + named[1] : 'no standby';
  writeTile('scr', LOOKS[look()] + ', ' + standby);
}

function showCollect(on) {
  for (const button of $('coll').children) attribute(button, 'aria-checked', button.dataset.v == String(!!on));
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
  shake.on.forEach((on, n) => attribute($('ttrays').children[n], 'aria-checked', String(on)));
  $('thz').value = shake.hz;
  $('tpower').value = shake.power;
  $('thz').refresh();
  $('tpower').refresh();
}

function showLight(on) {
  for (const button of $('tlight').children) attribute(button, 'aria-checked', button.dataset.v == String(!!on));
}

function showGauge(on) {
  for (const button of $('tgauge').children) attribute(button, 'aria-checked', button.dataset.v == String(!!on));
}

// The pressure, and what the voltage of the sensor says about its wires.
function airNow() {
  const { bar, volts } = machine;
  if (volts == null) return bar.toFixed(1) + ' bar';
  const wires = volts < .3 ? 'No signal from the sensor, check its wires.'
    : volts > 4.7 ? 'The signal is too high, check the wires and the resistors.'
    : 'The sensor answers.';
  return bar.toFixed(1) + ' bar, ' + volts.toFixed(2) + ' V. ' + wires;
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
  writeTile('air', m.set.pressure.toFixed(1) + ' bar');
  writeTile('trays', m.job == 'trays' && busy() ? 'Running now' : 'Test and fine-tune');
  const testing = m.job == 'test' && busy();
  writeTile('test', m.light ? 'The light is on' : m.shake.on.includes(true) ? 'A tray is shaking' : 'Light, trays, valves, air');
  for (const button of document.querySelectorAll('#m_test button')) button.disabled = busy() && (!testing || button.id == 'tshow');
  const air = testing && m.bar != null ? airNow() : '';
  if ($('tbar').textContent != air) $('tbar').textContent = air;
  $('tbar').hidden = !air;
  const now = network && network.now;
  writeTile('wifi', !now ? '' : now.ssid ? now.ssid : now.wired ? 'Connected by cable' : 'Not connected');
  const update = link && link.update;
  const found = update && update.found;
  const ready = found && needsOwner(update);
  writeTile('soft', ready ? 'Version ' + found.version + ' is ready' : 'Version ' + m.version, ready);
  writeTile('data', m.prefs.collect ? 'Collecting every batch' : 'Off');
  if (handsOff()) {
    showStandby(m.prefs.standby);
    showCollect(m.prefs.collect);
    showLight(m.light);
    showGauge(m.gauge);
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
