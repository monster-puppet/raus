// The tab Sort: the big words, the numbers of the running batch, Start and Stop,
// the choice of the beans, and the warnings that lie over every tab (question, countdown, wrong beans).
import { $, forgetRoll, icon, make, minutes, roll, say, setOnce, whenChanged, write } from './dom.js';
import { busy, flash, flashing, handsOff, link, machine, post, postLink, touch, usable } from './machine.js';
import { show } from './tabs.js';

// what the machine is doing, in words
const WORD = {
  sort: 'Sorting',
  calibrate: 'Calibrating',
  colour: 'Learning the colour',
  teach: 'Taking photos',
  trays: 'Tray test',
  test: 'Testing parts',
  drop: 'Drop test',
  look: 'Cameras on',
};

export function startSorting() {
  $('stop').onclick = $('cancel').onclick = $('cstop').onclick = () => post('/stop');
  $('ok_').onclick = () => {
    $('ask').hidden = true;
    post('/answer', { question: machine.question });
  };
  $('start').onclick = async () => {
    if (busy()) return post('/stop');
    if (!machine.ready) return show('mach', 'cal');
    if (!usable().length) return show('beans');
    if (await post('/start', { job: 'sort', batch: $('name').value, profile: $('prof').value })) $('name').value = '';
  };
  $('addq').onclick = async () => {
    if (await postLink('queue', { name: $('name').value, profile: $('prof').value })) $('name').value = '';
  };
  $('prof').onchange = () => {
    touch();
    post('/choose', { id: $('prof').value });
  };
  $('roast').onchange = () => post('/pretend', { roast: $('roast').value });
  $('wuse').onclick = () => again({ profile: machine.wrong.suggest });
  $('wany').onclick = () => again({ force: true });
  $('wnew').onclick = () => {
    show('beans');
    $('pname').focus();
  };
  $('next').onclick = () => link && link.queue[0] && postLink('next', { item: link.queue[0].id });
}

// The same batch once more, after the machine stopped because the beans looked wrong.
function again(change) {
  if (link && machine.batch_id) return postLink('again', { batch: machine.batch_id, ...change });
  return post('/start', { job: 'sort', batch: machine.batch, profile: (machine.using || {}).id, ...change });
}

function headline(batch, sorting) {
  const m = machine;
  if (m.question) return 'Waiting for you.';
  if (m.state == 'countdown') return 'Starting soon.';
  if (m.state == 'starting' || sorting && !batch) return 'Filling with air.';
  if (m.state == 'stopping') return 'Stopping.';
  if (m.state == 'running') return WORD[m.job] + (sorting && m.batch ? ': ' + m.batch : '') + '.';
  if (m.state == 'error') return m.wrong ? 'Wrong beans?' : 'Something is wrong.';
  if (m.state == 'done' && m.job == 'sort') return 'All done.';
  if (m.ready && usable().length) return 'Ready.';
  return 'Let’s get started.';
}

function subline(working, sorting) {
  const m = machine;
  if (m.state == 'error') return '';
  if (sorting) return m.by ? 'Started by ' + m.by : '';
  if (working) return '';
  if (m.state == 'done' && m.job == 'sort') return 'The hopper is empty, and the machine switched itself off.';
  if (!m.ready) return 'First, the machine has to calibrate itself.';
  if (!usable().length) return 'The machine is ready. Now teach it your beans.';
  return 'Put a box under both chutes, fill the hopper and press Start.';
}

// The big words, the Stop button in the header, and the question of the machine.
// working: a job runs. batch: the numbers of the batch, if there are any. sorting: the job is a batch.
export function drawStage(working, batch, sorting) {
  say($('state'), headline(batch, sorting));
  say($('sub'), subline(working, sorting));
  document.querySelector('.stage .tx').classList.toggle('up', !!(sorting && batch));
  document.body.classList.toggle('sorting', sorting);
  const title = (machine.virtual ? 'Pretend machine, ' : '') + 'RAUS';
  if (document.title != title) document.title = title;
  // a test of single parts stays ready for a few seconds after the last one: then there is nothing to stop
  const still = machine.job == 'test' && machine.state == 'running' && !machine.light && !machine.pumping && !machine.shake.on.includes(true);
  $('stop').hidden = !working || still;
  $('ask').hidden = !machine.question;
  if (machine.question) write($('ask').children[1], machine.question);
}

// The countdown when somebody else has started, the box for wrong beans, the red line, and the Start button.
export function drawWarnings(working, sorting) {
  const m = machine;
  const counting = m.state == 'countdown' && m.countdown;
  $('count').hidden = !counting;
  if (counting) {
    const lines = $('count').children;
    write(lines[0], 'Started by ' + m.by);
    write(lines[1], (m.batch ? m.batch + '. ' : '') + 'Keep your hands out of the machine.');
    say(lines[2], '' + m.countdown);
  }

  const wrong = m.state == 'error' && m.wrong;
  $('wrong').hidden = !wrong;
  if (wrong) {
    write($('wrong').children[1], m.error + ' It stopped after the first beans. Pour them all back into the hopper first.');
    const better = m.profiles.find(p => p.id == wrong.suggest);
    $('wuse').hidden = !better;
    if (better) write($('wuse'), 'Use “' + better.name + '”');
  }
  if (m.error && !wrong) flash(m.error);
  else if (!flashing() || wrong) $('error').hidden = true;

  const taught = usable().length;
  if (sorting) setOnce($('start'), 1, icon('halt') + 'Stop');
  else if (!m.ready) setOnce($('start'), 3, 'Calibrate first');
  else if (taught) setOnce($('start'), 2, icon('play') + 'Start');
  else setOnce($('start'), 4, 'Teach your beans first');
  $('start').classList.toggle('o', sorting);
  $('start').disabled = working && !sorting;
}

// Which beans: the list of the taught profiles, and on the pretend machine the roast that is poured in.
export function drawChoice(working) {
  const profiles = usable();
  whenChanged($('prof'), profiles.map(p => [p.id, p.name]), () => {
    $('prof').replaceChildren(...profiles.map(p => make('option', { value: p.id, textContent: p.name })));
  });
  if (handsOff() && machine.profile) $('prof').value = machine.profile;
  $('prof').disabled = working;
  $('pick').hidden = !profiles.length;
  $('pre').hidden = !machine.virtual;
  $('roast').disabled = working;
  if (handsOff()) $('roast').value = machine.roast;
}

// The numbers of the batch. Gives [good beans, pale beans], which the stream of beans needs too.
export function drawNumbers(batch) {
  const pale = batch ? batch.quakers : 0;
  const good = batch ? batch.beans - pale : 0;
  roll($('good'), good);
  roll($('qk'), pale);
  write($('qp'), 'pale beans out' + (batch && batch.beans ? ', ' + (100 * pale / batch.beans).toFixed(1) + ' %' : ''));
  roll($('rate'), batch ? batch.rate : 0);
  write($('tm'), minutes(batch ? batch.seconds : 0));
  write($('air'), (machine.bar || 0).toFixed(1) + ' bar air');
  write($('hint'), hint(batch));
  return [good, pale];
}

function hint(batch) {
  if (batch && batch.miss > 5 && batch.miss > .3 * (batch.hit + batch.miss)) return 'Many puffs miss. Please calibrate again.';
  if (batch && batch.late > 5) return 'Some puffs were too late. Lower the speed.';
  if (machine.resting) return 'The compressor is resting for up to 15 minutes.';
  if (machine.hot) return 'The compressor is getting hot. It will need a break soon.';
  return '';
}

// The button for the next batch of the queue. Beside it Start becomes the smaller button.
export function drawNext(working, sorting) {
  const waiting = link && link.queue.length && !sorting;
  $('next').hidden = !waiting;
  $('next').disabled = working || !machine.ready || !usable().length;
  $('start').classList.toggle('l', !!waiting);
}

// The machine has not answered three times in a row.
export function drawNoContact() {
  forgetRoll($('good'));
  document.querySelector('main').className = '';
  $('count').hidden = true;
  $('state').textContent = 'No contact.';
  $('sub').textContent = 'Is the machine switched on?';
  $('stop').hidden = false;
}
