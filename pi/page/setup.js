// The guided setup of a new machine: eight screens, from the first look to the first sorted batch.
// The machine keeps the step (machine.setup), so the setup goes on where it was after a restart.
import { $, make, minutes, number, slideIn, still, whenChanged } from './dom.js';
import { busy, machine, post, postLink, usable } from './machine.js';
import { CALIBRATION_STEPS } from './settings.js';
import { show, tab } from './tabs.js';
import { network, wifiBox } from './wifi.js';

// The steps in the order they are shown. Step 7, Wi-Fi, comes second.
const ORDER = [0, 7, 1, 2, 3, 4, 5, 6];
const BAR_PARTS = 7;
const stillFilms = still.matches;        // people who want less movement start the films themselves

const films = {};                 // the films that were shown, by name, so that each one is loaded once
let drawnFor = '';                // what the screen was built for the last time
let checkStarted = false;         // step 1 has started its check by itself
let waitingSince = 0;             // when this page started a job that the machine has not confirmed yet
let traysWanted = false;          // the trays shall run as soon as step 2 opens
let tried = {};                   // what the owner has tried on this step
let beansName = '';               // the name typed in step 4
let shownPlace = -1;              // the place of the step that was shown last, for the side it slides in from

export function startSetup() {
  $('skip').onclick = () => {
    if (busy()) post('/stop');
    post('/setup', {}).then(() => show('sort'));
  };
  $('again_').onclick = () => goTo(0);
}

function goTo(step) {
  tried = {};
  traysWanted = step == 2;
  return post('/setup', { step });
}

// To a step, or to the Wi-Fi step instead if the machine has no network yet.
async function goToOrWifi(step) {
  let now = {};
  try {
    now = (await (await fetch('/net', { signal: AbortSignal.timeout(4000) })).json()).now || {};
  } catch (e) {
    // no answer: then Wi-Fi comes first
  }
  return goTo(now.ssid || now.wired ? step : 7);
}

// Both trays run gently, to see and feel that they are alive.
async function runTrays() {
  await post('/trays', { v: [machine.tray[0], .3, machine.tray[2], .6] });
  post('/start', { job: 'trays' });
}

const button = (text, act, light, disabled) => make('button', { className: 'b' + (light ? ' l' : ''), textContent: text, onclick: act, disabled: !!disabled });
const heading = (title, text) => [make('h1', { textContent: title }), make('p', { className: 't', textContent: text })];
// A list. Every row: [text, sign in front of it]. Without a sign it gets a dot.
const list = (...rows) => make('ul', {}, ...rows.map(([text, sign]) => make('li', {},
  make('i', { textContent: sign || '•' }),
  make('span', { textContent: text }))));
// The line that a job has written about one thing, for example "Light: on".
const lineOf = name => machine.lines.find(line => line.startsWith(name + ':'));

function film(name) {
  if (!films[name]) {
    const video = make('video', { src: '/films/' + name + '.mp4', muted: true, loop: true, autoplay: true, preload: 'auto' });
    video.playsInline = true;
    films[name] = video;
  }
  return films[name];
}

// Called with every answer of the machine. working: a job runs. batch: the numbers of a running batch. sorting: the job is a batch.
export function drawSetup(working, batch, sorting) {
  const on = machine.setup != null;
  document.body.classList.toggle('setup', on);
  $('skip').hidden = !on;
  if (!on) {
    if (tab == 'setup') {
      if (machine.ready) show('sort');
      else show('mach', 'cal');
    }
    // what the setup borrowed goes back to its own tab
    if ($('review').parentNode != $('beans')) {
      $('beans').prepend($('review'));
      $('wslot').replaceChildren();
    }
    if (wifiBox.parentNode != $('wifi')) $('wifi').append(wifiBox);
    drawnFor = '';
    return;
  }
  if (tab != 'setup') show('setup');

  const now = {
    step: machine.setup,
    working,
    batch,
    sorting,
    job: machine.job,
    done: machine.state == 'done',
    error: machine.state == 'error' && !machine.wrong ? machine.error : '',
  };
  const step = now.step;

  // step 4 borrows the lesson from the Beans tab, step 7 the Wi-Fi box from the settings
  if (step == 4 && $('review').parentNode != $('wslot')) $('wslot').append($('review'));
  if (step != 4 && $('review').parentNode == $('wslot')) $('beans').prepend($('review'));
  $('wslot').hidden = !machine.lesson;
  if (step != 7 && wifiBox.parentNode != $('wifi')) $('wifi').append(wifiBox);

  // The check of step 1 starts by itself, once.
  if (step != 1) {
    checkStarted = false;
    if (step != 2) waitingSince = 0;
  } else if (working) {
    if (now.job == 'check') checkStarted = true;
    waitingSince = 0;
  } else if (!checkStarted) {
    checkStarted = true;
    tried.check = true;
    waitingSince = Date.now();
    fetch('/start', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{"job":"check"}' }).catch(() => {});
  } else if (Date.now() - waitingSince > 4000) {
    waitingSince = 0;
  }
  // The trays of step 2 start when somebody comes to this screen, never by just opening the page.
  if (step == 2) {
    if (working) {
      waitingSince = 0;
    } else if (traysWanted) {
      traysWanted = false;
      waitingSince = Date.now();
      runTrays();
    } else if (Date.now() - waitingSince > 4000) {
      waitingSince = 0;
    }
  }
  now.waiting = waitingSince;

  // The screen is built again only when something that it shows has changed.
  const m = machine;
  const shows = JSON.stringify([
    !!waitingSince, step, working, now.job, m.state, now.error, m.question, m.result,
    step == 2 || step == 1 || step == 3 ? m.lines : 0,
    m.lesson,
    step == 7 && network ? network.now : 0,
    usable().map(p => p.id),
    step == 5 && sorting && batch ? [batch.beans, batch.quakers, batch.seconds] : 0,
    step == 4 ? m.photos : 0,
    tried,
    m.wrong,
  ]);
  if (shows == drawnFor) return;
  const sameStep = drawnFor && JSON.parse(drawnFor)[1] == step;
  drawnFor = shows;

  whenChanged($('wbar'), step, () => {
    const reached = Math.max(1, ORDER.indexOf(step));
    $('wbar').replaceChildren(...[...Array(BAR_PARTS)].map((_, i) => make('i', { className: i < reached ? 'on' : '' })));
  });

  const page = PAGES[step];
  let [body, foot] = page ? page(now) : [[], []];

  // most screens have a short film beside the words
  const name = filmFor(now);
  if (name) {
    const video = film(name);
    video.muted = true;
    body = [make('div', { className: 'sp' }, make('div', {}, ...body.filter(Boolean)), video)];
    if (stillFilms) {
      video.autoplay = false;
      video.controls = true;
    } else {
      setTimeout(() => video.play().catch(() => {
        video.controls = true;
      }), 0);
    }
  }

  // Nothing is taken away from under somebody who is typing.
  const active = document.activeElement;
  const typing = active && active.className == 'in' && $('wbody').contains(active);
  if (typing && sameStep && !working && !now.error) return;

  $('wbody').replaceChildren(...body.filter(Boolean));
  $('wfoot').replaceChildren(...foot.filter(Boolean));
  $('wfoot').hidden = !$('wfoot').children.length;
  if (!sameStep) {
    const place = ORDER.indexOf(step);
    slideIn(document.querySelector('.wz'), place < shownPlace ? -1 : 1);
    shownPlace = place;
    document.querySelector('main').scrollTop = 0;
  }
}

function backButton(now) {
  if (!now.step) return '';
  const back = () => {
    if (busy()) post('/stop');
    if (now.step == 1) goToOrWifi(0);
    else goTo(ORDER[ORDER.indexOf(now.step) - 1]);
  };
  return button('Back', back, true, now.working && now.job != 'check' && now.job != 'trays');
}

// What went wrong, in the middle of the screen.
function errorLine(now) {
  if (!now.error) return '';
  return make('p', { className: 'note', style: 'font-weight:500', textContent: now.error });
}

// Every screen gives [what stands in the middle, the buttons at the bottom]. Empty entries are left out.
const PAGES = {
  0: welcomePage,
  7: wifiPage,
  1: checkPage,
  2: traysPage,
  3: calibratePage,
  4: beansPage,
  5: batchPage,
  6: readyPage,
};

function welcomePage() {
  const body = [
    ...heading('Let’s set up your machine.', 'It takes about 20 minutes. At the end, your first batch is sorted. You can stop at any time and go on later.'),
    list(
      ['Keep fingers, hair and sleeves away from the trays and the air nozzles while it runs', '!'],
      ['The machine stands on a flat table, and its power supplies are plugged in'],
      ['One box stands under each chute'],
      ['The hopper is empty'],
      ['You have at least 300 g of roasted beans, all from the same roast, and a strip of white paper: two strips of A4, 7 cm wide, taped together end to end']),
  ];
  return [body, [button('Start', () => goToOrWifi(1))]];
}

function wifiPage(now) {
  const wifi = network && network.now || {};
  const connected = wifi.ssid || wifi.wired;
  const title = wifi.ssid ? 'Connected to ' + wifi.ssid + '.' : wifi.wired ? 'Connected by cable.' : 'Connect the machine to your Wi-Fi.';
  const text = connected ? 'That is all it needs. You can also choose another Wi-Fi.' : 'It needs it for updates, and so that you can use your phone. Sorting works without it.';
  const next = connected ? button('Next', () => goTo(1)) : button('Go on without Wi-Fi', () => goTo(1), true);
  return [[...heading(title, text), wifiBox], [next, backButton(now)]];
}

// Are both boards, both cameras and the light there?
function checkPage(now) {
  const checking = now.waiting || now.working && now.job == 'check';
  const light = !now.waiting && lineOf('Light');
  const lightOn = light == 'Light: on';
  const looks = 'The machine looks for both boards, both cameras and the light. Nothing moves yet.';
  const text = checking ? (light ? 'Look at the pictures. You should see a dark background, with a light strip at the edge.' : looks)
    : now.error ? 'Something is missing. Look at the list, then check again.'
    : looks;
  const body = [...heading('Is everything there?', text)];
  if (checking || tried.check) {
    const sign = found => found ? '✓' : checking ? '…' : '✕';
    body.push(list(
      ['Both boards', sign(!now.waiting && lineOf('Boards'))],
      ['Both cameras', sign(!now.waiting && lineOf('Cameras'))],
      [light && !lightOn ? light : 'Light', lightOn ? '✓' : light ? '!' : checking ? '…' : '✕']));
  }
  if (checking && light) {
    body.push(make('div', { className: 'cams', style: 'margin-top:20px' }, ...['A', 'B'].map(camera => make('figure', {},
      make('div', {}, make('img', { id: 'w' + camera, alt: 'Camera ' + camera, hidden: true })),
      make('figcaption', { textContent: 'Camera ' + camera })))));
  }
  body.push(errorLine(now));

  const next = async () => {
    await post('/stop');
    goTo(2);
  };
  const check = () => {
    tried.check = true;
    post('/start', { job: 'check' });
  };
  const main = checking ? button('Continue', next, false, !light) : button(tried.check ? 'Check again' : 'Check', check, false, now.working);
  return [body, [main, backButton(now)]];
}

function traysPage(now) {
  const running = now.waiting || now.working && now.job == 'trays';
  const text = running ? 'Touch each tray lightly with a finger. You should feel both of them hum.' : 'Now the two trays run for a moment, still without beans and air.';
  const body = [...heading('Do both trays shake?', text)];
  if (tried.no) {
    body.push(list(
      ['Is the plug of that tray in the right place on the board? See the wiring page of the manual.'],
      ['Is there a small gap between the magnet and the steel disc, without touching?'],
      ['Can the tray move freely on its springs?'],
      ['Are the screws of the springs tight?']));
  }
  body.push(errorLine(now));

  if (!running) return [body, [button(tried.no ? 'Try again' : 'Run the trays', runTrays, false, now.working), backButton(now)]];
  const yes = async () => {
    await post('/stop');
    goTo(3);
  };
  const no = () => {
    tried.no = true;
    post('/stop');
  };
  return [body, [button('Yes, both', yes, false, now.waiting), button('No', no, true, now.waiting)]];
}

function calibratePage(now) {
  const running = now.working && now.job == 'calibrate';
  const finished = now.done && now.job == 'calibrate';
  const question = machine.question || '';
  const title = finished ? 'The machine knows itself now.' : 'Calibrate the machine.';
  const text = finished ? 'Air, valves, trays, cameras and puffs are measured and saved.'
    : running ? 'Follow the messages at the top. The rest happens by itself and takes a few minutes.'
    : 'It measures its own air, valves, trays and cameras. Have the strip of white paper and about 300 g of beans ready. It tells you when it needs them.';
  const body = [...heading(title, text)];
  if (running && /paper/.test(question)) {
    const why = /Take/.test(machine.question) ? '' : 'White paper shows the machine what white is under its own light, so it sees the colours of the beans correctly. The picture below is live.';
    body.push(
      make('p', { className: 'dim', style: 'margin-bottom:12px', textContent: why }),
      make('div', { className: 'cams one' }, make('figure', {},
        make('div', {}, make('img', { id: 'wB', alt: 'Camera B', hidden: true })),
        make('figcaption', { textContent: 'Camera B' }))));
  }
  // the five parts of the calibration, with what was measured
  const parts = make('ul');
  let current = running && !machine.question;
  for (const [name, about] of CALIBRATION_STEPS) {
    const line = running || finished ? lineOf(name) : 0;
    parts.append(make('li', { className: line ? '' : current ? 'now' : '' },
      make('i', { textContent: line ? '✓' : '•' }),
      make('span', {}, make('b', { style: 'font-weight:600', textContent: name + '  ' }), line ? line.slice(name.length + 2) : about)));
    if (!line) current = false;
  }
  body.push(parts, errorLine(now));

  const calibrate = () => post('/start', { job: 'calibrate' });
  if (finished) return [body, [button('Next', () => goTo(4)), button('Calibrate again', calibrate, true)]];
  return [body, [
    button(running ? 'Working…' : now.error ? 'Try again' : 'Calibrate', calibrate, false, now.working),
    machine.ready && !now.working ? button('Keep the last calibration', () => goTo(4), true) : '',
    backButton(now),
  ]];
}

// The first beans are taught.
function beansPage(now) {
  const m = machine;
  const shooting = now.working && now.job == 'teach';
  const known = usable();
  const saved = !m.lesson && !now.working && now.done && /is saved/.test(m.result || '');
  if (m.lesson) return [[], []];             // the lesson itself stands in the slot below
  if (shooting) {
    const title = m.question ? 'Pour in your beans.' : (m.photos || 'No') + ' photos so far.';
    const text = m.question ? 'Empty the hopper first. Then follow the message at the top.' : 'Nothing is blown out. It stops by itself when no more beans come.';
    return [[...heading(title, text)], []];
  }
  if (saved && known.length) {
    const body = heading('It knows your beans.', 'You can teach it other roasts later, under Beans. If you ever choose the wrong ones, it notices.');
    return [[...body], [button('Next', () => goTo(5))]];
  }

  const name = make('input', {
    className: 'in',
    maxLength: 60,
    placeholder: 'Or type a name',
    value: beansName,
    oninput: event => {
      beansName = event.target.value;
    },
  });
  name.setAttribute('aria-label', 'Name of the beans');
  const chips = ['Light roast', 'Medium roast', 'Dark roast'].map(roast => button(roast, () => {
    beansName = roast;
    name.value = roast;
  }, true));
  const body = [
    ...heading('Teach it your first beans.', 'The machine takes photos of about 300 beans, and you show it where the pale ones begin. What are these beans called?'),
    make('div', { className: 'chips' }, ...chips),
    name,
    errorLine(now),
  ];
  const takePhotos = () => {
    const profile = machine.profiles.find(p => p.name == beansName.trim());
    tried.taught = true;
    post('/start', profile ? { job: 'teach', profile: profile.id } : { job: 'teach', name: beansName });
  };
  return [body, [
    button('Take photos', takePhotos, false, now.working),
    known.length ? button('Skip, I have beans saved', () => goTo(5), true) : '',
    backButton(now),
  ]];
}

// The first batch is sorted.
function batchPage(now) {
  const batch = now.batch;
  const beans = (machine.profiles.find(p => p.id == machine.profile) || {}).name;
  const finished = now.done && now.job == 'sort';
  if (now.sorting) {
    const numbers = batch && [
      [number(batch.beans - batch.quakers), 'good beans'],
      [number(batch.quakers), 'pale beans out'],
      [batch.rate, 'beans per second'],
      [minutes(batch.seconds), 'time'],
    ];
    const body = [
      ...heading(batch ? 'Sorting.' : 'Filling with air.', 'The good beans land in one box, the pale ones in the other. It switches itself off when the hopper is empty.'),
      batch ? make('div', { className: 'f' }, ...numbers.map(([value, words]) => make('div', {}, make('b', { textContent: value }), make('span', { textContent: words })))) : '',
    ];
    return [body, []];
  }
  // After the batch, a button can make the profile that was used a little more or less strict.
  const tune = change => async () => {
    const used = machine.profiles.find(p => p.id == (machine.using || {}).id);
    if (used) await post('/profile', { id: used.id, settings: { strict: used.settings.strict + change } });
    goTo(6);
  };
  if (finished) {
    const removed = make('div', { className: 'rm' });
    fetch('/removed')
      .then(reply => reply.json())
      .then(photos => removed.replaceChildren(...photos.map(id => make('img', { src: '/removed/' + id, alt: 'Removed bean' }))))
      .catch(() => {});
    const count = number(batch ? batch.quakers : 0) + ' of ' + number(batch ? batch.beans : 0);
    const body = [...heading('Your first batch is done.', count + ' beans were removed. These are some of them. Look into both boxes too: was it right?'), removed];
    return [body, [
      button('Yes, it was right', () => goTo(6)),
      button('Too many good ones removed', tune(-1), true),
      button('Pale ones were left', tune(1), true),
    ]];
  }
  const body = [
    ...heading('Your first batch.', 'Pour the beans from the photos back in, and fill up with the same roast, up to 850 g. Put an empty box under both chutes.'),
    beans ? list(['Beans: ' + beans, '✓']) : '',
    errorLine(now),
  ];
  return [body, [
    button('Start sorting', () => post('/start', { job: 'sort', batch: 'First batch' }), false, now.working),
    button('Later', () => goTo(6), true),
    backButton(now),
  ]];
}

function readyPage(now) {
  const body = heading('Your machine is ready.', 'From now on, just choose your beans and press Start. Under Beans you can teach it other roasts, and you can run this setup again under Settings.');
  const finish = () => post('/setup', {}).then(() => show('sort'));
  const phone = () => post('/setup', {}).then(() => {
    show('con');
    postLink('open');
  });
  return [[...body], [button('Finish', finish), button('Connect my phone', phone, true), backButton(now)]];
}

// The film beside the words: what to do with the hands right now. '' for none.
function filmFor(now) {
  const m = machine;
  const question = m.question || '';
  const { step, working, done, job } = now;
  if (step == 0) return 'boxes';
  if (step == 1) return 'light';
  if (step == 2) return 'trays';
  if (step == 3) {
    if (question) return /Push|paper yet/.test(question) ? 'paper' : /Fill/.test(question) ? 'pour' : '';
    return working || done ? '' : 'paper';
  }
  if (step == 4) {
    if (m.lesson || m.photos && working) return '';
    if (/300 beans/.test(question)) return 'pour';
    return working || /is saved/.test(m.result || '') && done ? '' : 'teach';
  }
  if (step == 5) return working || done && job == 'sort' ? '' : 'batch';
  if (step == 6) return 'ready';
  return '';
}
