// Settings, Firmware: the version that runs, and the box for a new one.
// There is one version for both boards, the Pi and the Pico.
import { $, ago, make, whenChanged, write } from './dom.js';
import { busy, handsOff, postLink } from './machine.js';
import { showSwitch, startSwitch } from './switch.js';

export function startUpdate() {
  $('vck').onclick = () => postLink('check');
  startSwitch('auto', on => postLink('auto', { on }));
}

// Is there a new version that the owner has to do something about?
export const needsOwner = update => !!update.found && (!update.auto || update.found.failed);

// The page Firmware was opened: look for a new version by itself, as soon as the connection program answers.
let wanted = false;
export function lookForUpdate() {
  wanted = true;
}

function words(update) {
  if (update.work == 'check') return 'Looking for updates…';
  if (update.error) return update.error;
  if (!update.able) return 'Start the machine with launch.py to get updates.';
  if (update.trial) return 'New version, still being tested.';
  if (update.found && !needsOwner(update)) return 'Version ' + update.found.version + ' is installed as soon as nobody uses the machine.';
  if (update.found) return 'Version ' + update.found.version + ' is ready to install.';
  if (update.itself) return 'Installed by itself ' + ago(update.itself) + '.' + (update.checked ? ' Checked ' + ago(update.checked) + '.' : '');
  if (update.note) return update.note + (update.checked ? ' Checked ' + ago(update.checked) + '.' : '');
  if (update.checked) return 'Up to date. Checked ' + ago(update.checked) + '.';
  return 'Looks for updates by itself.';
}

// update: what the connection program knows about versions.
export function drawUpdate(update) {
  if (wanted) {
    wanted = false;
    if (update.able && !update.work) postLink('check');
  }
  write($('ver'), 'Version ' + update.version);
  $('vck').disabled = !!update.work || !update.able;
  write($('vtx'), words(update));
  $('t_mach').classList.toggle('new', needsOwner(update));
  if (handsOff()) showSwitch('auto', update.auto);
  $('auto').disabled = !update.able;

  // what the version that runs has brought: always there
  whenChanged($('vnew'), [update.version, update.notes], () => {
    $('vnew').hidden = !update.notes;
    const lines = (update.notes || '').split('\n').map(line => line.replace(/^- /, '')).filter(Boolean);
    $('vnew').replaceChildren(
      make('h2', { textContent: 'New in version ' + update.version }),
      make('ul', {}, ...lines.map(line => make('li', { textContent: line }))));
  });

  whenChanged($('upd'), [update.found, update.work, update.trial], () => {
    const box = $('upd');
    const found = update.found;
    box.replaceChildren();
    box.hidden = !(found || ['install', 'restart'].includes(update.work));
    if (box.hidden) return;
    if (update.work == 'install' || update.work == 'restart') {
      box.append(
        make('h2', { textContent: update.work == 'install' ? 'Getting the update.' : 'Starting the new version.' }),
        make('p', { className: 'dim', textContent: 'Leave the machine switched on. This page comes back by itself. If the new version does not work, the old one returns.' }));
      return;
    }
    if (!found) return;
    const install = make('button', {
      className: 'b',
      textContent: 'Install',
      disabled: busy() || update.trial,
      onclick: () => postLink('install', { version: found.version }),
    });
    const notes = (found.failed ? 'This version did not work on this machine before.\n' : '') + found.notes;
    box.append(
      make('h2', { textContent: 'Version ' + found.version + ' is here' }),
      make('p', { className: 'dim', style: 'white-space:pre-line;margin:6px 0 18px', textContent: notes }),
      make('div', { className: 'row' },
        install,
        make('span', { className: 'dim', textContent: 'Takes about a minute. Your beans, settings and results stay.' })));
  });
}
