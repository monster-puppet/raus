// The tab Beans: the bean profiles with their settings, teaching a new one,
// and the lesson: after the photos the owner shows where the pale beans begin.
import { $, arrow, colour, make, sure, unfold, whenChanged, write } from './dom.js';
import { handsOff, machine, post } from './machine.js';
import { slider } from './slider.js';
import { show } from './tabs.js';

// the settings of a profile: [name, value in words, step of the slider]
const PROFILE_SETTINGS = {
  strict: ['How strict', v => v == 0 ? 'normal' : v > 0 ? '+' + v + ', takes out more' : v + ', takes out less', .5],
  target_rate: ['Speed', v => v + ' beans per second', 1],
  stop_after: ['Switch off after', v => v + ' s without beans', 1],
};
const HOW = { photos: 'taught with photos', picked: 'taught with hand-picked beans' };

let openProfile = null;           // the profile whose settings are unfolded
let hadLesson = false;            // the lesson of the last answer, to notice a new one
let lesson = null;                // the answer of /teach: name, colours of all beans from dark to pale, where the line is
let photoButtons = {};

export function startBeans() {
  $('pnew').onclick = () => teach('teach', { name: $('pname').value });
  $('phand').onclick = () => teach('colour', { name: $('pname').value });
  $('rsave').onclick = () => post('/taught', { cut: lesson.cut });
  sure($('rdrop'), () => post('/taught', { discard: true }));

  // the strip with all beans: drag the line, or move it with the arrow keys
  const strip = $('strip');
  const moveTo = event => {
    const box = strip.getBoundingClientRect();
    putLine((event.clientX - box.left) / box.width * lesson.beans.length);
  };
  let dragging = false;
  strip.onpointerdown = event => {
    dragging = true;
    strip.setPointerCapture(event.pointerId);
    moveTo(event);
  };
  strip.onpointermove = event => {
    if (dragging) moveTo(event);
  };
  strip.onpointerup = strip.onpointercancel = () => {
    dragging = false;
  };
  strip.onkeydown = event => {
    const move = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1 }[event.key];
    if (move) {
      event.preventDefault();
      putLine(lesson.cut + move);
    }
  };
}

// Starts teaching: 'teach' takes photos, 'colour' learns from hand-picked beans.
async function teach(job, which) {
  if (await post('/start', { job, ...which })) $('pname').value = '';
}

export function drawBeans(working) {
  const m = machine;
  $('pnew').disabled = working;
  $('phand').disabled = working;
  whenChanged($('plist'), [m.profiles.map(p => [p.id, p.name, p.ready, p.how, p.good]), working], () => {
    const rows = m.profiles.length ? m.profiles.map(profile => profileRow(profile, working)) : [make('p', { className: 'dim', textContent: 'None yet.' })];
    $('plist').replaceChildren(...rows);
  });
  if (handsOff()) {
    for (const profile of m.profiles) {
      for (const key in PROFILE_SETTINGS) {
        const input = $('p_' + profile.id + '_' + key);
        if (input) {
          input.value = profile.settings[key];
          input.refresh();
        }
      }
    }
  }

  const teaching = working && ['teach', 'colour'].includes(m.job);
  $('shoot').hidden = !teaching || !!m.question;
  if (teaching) {
    write($('sh1'), m.job == 'teach' ? (m.photos || 'No') + ' photos so far.' : 'Learning the colour.');
    write($('sh2'), 'Nothing is blown out. It stops by itself when no more beans come.');
  }

  if (m.lesson && !hadLesson) {
    if (m.setup == null) show('beans');
    loadLesson();
  }
  if (!m.lesson) $('review').hidden = true;
  hadLesson = m.lesson;
}

// One profile: a row that unfolds its settings and the buttons to teach it again or to remove it.
function profileRow(profile, working) {
  const more = make('div', { hidden: openProfile != profile.id });
  const row = make('div', { className: 'li' },
    make('button', {
      className: 'it ex',
      ariaExpanded: String(openProfile == profile.id),
      onclick: event => unfold(event.currentTarget, more, open => {
        openProfile = open ? profile.id : null;
      }),
    },
    make('span', { className: 'sw2', style: 'background:' + colour(profile.good) }),
    make('div', {},
      make('b', { textContent: profile.name }),
      make('small', { textContent: profile.ready ? HOW[profile.how] || 'ready' : 'not taught yet' })),
    arrow('Adjust')),
    more);

  const sliders = make('div', { style: 'margin-bottom:16px' });
  for (const key in PROFILE_SETTINGS) {
    const [name, words, step] = PROFILE_SETTINGS[key];
    slider(sliders, 'p_' + profile.id + '_' + key, name, machine.limits[key][0], machine.limits[key][1], step, words,
      value => post('/profile', { id: profile.id, settings: { [key]: value } }));
  }
  more.append(sliders, make('div', { className: 'row', style: 'margin-bottom:18px' },
    make('button', { className: 'b s', disabled: working, textContent: profile.ready ? 'Teach again' : 'Teach with photos', onclick: () => teach('teach', { profile: profile.id }) }),
    make('button', { className: 'b l s', disabled: working, textContent: 'Hand-picked', onclick: () => teach('colour', { profile: profile.id }) }),
    sure(make('button', { className: 'b l s', textContent: 'Remove' }), () => post('/profile', { id: profile.id, remove: true }))));
  return row;
}

// The photos are sorted from dark to pale. Show the strip and put the line where the machine guesses.
async function loadLesson() {
  try {
    const reply = await fetch('/teach');
    if (!reply.ok) return;
    lesson = await reply.json();
  } catch (e) {
    hadLesson = false;            // try again with the next answer of the machine
    return;
  }
  photoButtons = {};
  lesson.loaded = Date.now();
  $('review').hidden = false;
  $('rsave').textContent = 'Save “' + lesson.name + '”';
  const canvas = $('strip').firstElementChild;
  const pen = canvas.getContext('2d');
  const count = lesson.beans.length;
  canvas.width = count;
  canvas.height = 1;
  lesson.beans.forEach((rgb, i) => {
    pen.fillStyle = colour(rgb);
    pen.fillRect(i, 0, 1, 1);
  });
  putLine(lesson.cut);
  document.querySelector('main').scrollTop = 0;
}

// The photo of one bean, as a button that puts the line beside it. Made once.
function photo(i) {
  if (!photoButtons[i]) {
    const button = make('button', { type: 'button' }, make('img', { src: '/teach/' + i + '?' + lesson.loaded, alt: 'Bean ' + (i + 1) }));
    button.dataset.i = i;
    button.className = 'in_';
    setTimeout(() => {
      button.className = '';
    }, 900);
    photoButtons[i] = button;
  }
  return photoButtons[i];
}

// Puts the line before bean number cut: the beans from there on are pale. At least half of the beans stay.
function putLine(cut) {
  const count = lesson.beans.length;
  cut = Math.max(Math.ceil(count / 2), Math.min(count, Math.round(cut)));
  lesson.cut = cut;
  $('strip').lastElementChild.style.left = 100 * cut / count + '%';
  $('rcount').textContent = cut < count
    ? `${count - cut} of ${count} beans would be blown out, ${(100 * (count - cut) / count).toFixed(1)}\u00a0%.`
    : `None of these ${count} beans would be blown out.`;

  // the photos next to the line: the last ones that stay, and the first ones that go
  const each = innerWidth < 760 ? 6 : 10;
  const stay = [];
  const out = [];
  for (let i = Math.max(0, cut - each); i < cut; i++) {
    const button = photo(i);
    button.style.setProperty('--i', cut - i);
    button.onclick = () => putLine(i);
    stay.push(button);
  }
  for (let i = cut; i < Math.min(count, cut + each); i++) {
    const button = photo(i);
    button.style.setProperty('--i', i - cut);
    button.onclick = () => putLine(i + 1);
    out.push(button);
  }
  $('pstay').replaceChildren(...stay);
  $('pout').replaceChildren(...out);

  const strip = $('strip');
  strip.setAttribute('aria-valuemin', Math.ceil(count / 2));
  strip.setAttribute('aria-valuemax', count);
  strip.setAttribute('aria-valuenow', cut);
  strip.setAttribute('aria-valuetext', $('rcount').textContent);
}
