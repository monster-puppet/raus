// What the machine last said, and the way to ask it for things.
// Everything the page shows comes from two answers: /state (the sorter) and /link/state (the connection program).
import { $, write } from './dom.js';

export let machine = {};          // the last answer of /state
export let link = null;           // the last answer of /link/state: queue, clients, updates. null while that program does not answer

// True on the screen of the machine itself (and with ?kbd in the address, to try that out elsewhere).
export const ownScreen = location.hostname == 'localhost' || /[?&]kbd/.test(location.search);

// What is drawn again after an answer. app.js puts the functions in.
export const redraw = {
  all() {},                       // after /state
  connections() {},               // after /link/state
  noContact() {},                 // when the machine has not answered three times in a row
};

export const busy = () => ['countdown', 'starting', 'running', 'stopping'].includes(machine.state);

// The bean profiles that have been taught, so that the machine can sort with them.
export const usable = () => machine.profiles.filter(p => p.ready);

// While somebody moves a slider or makes a choice, the answers of the machine must not pull it back.
let touched = 0;
export function touch() {
  touched = Date.now();
}
export const handsOff = () => Date.now() - touched > 1500;

// A message in the red line at the top. It stays for five seconds, or as long as the machine repeats it.
let flashTimer;
export function flash(message) {
  write($('error').lastElementChild, message);
  $('error').hidden = false;
  clearTimeout(flashTimer);
  flashTimer = setTimeout(() => {
    flashTimer = 0;
  }, 5000);
}
export const flashing = () => !!flashTimer;

// Asks the machine to do something. Gives true if it agreed. A refusal is shown as a message.
export async function post(path, data = {}) {
  let answer = null;
  try {
    const reply = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) });
    answer = await reply.json();
    if (answer.error) flash(answer.error.message || answer.error);
  } catch (e) {
    flash('No answer from the machine. If it is still running, pull its plug.');
  }
  poll();
  return answer && !answer.error;
}

// The same for the connection program: queue, clients, updates.
export async function postLink(what, data = {}) {
  const ok = await post('/link/' + what, data);
  pollLink();
  return ok;
}

// Twice a second: how is the machine? After a new version, or when a phone is no longer approved, the page loads again.
let version = null;
let missed = 0;
export async function poll() {
  try {
    const reply = await fetch('/state');
    if (reply.status == 401) return location.reload();
    machine = await reply.json();
    if (version && machine.version != version) return location.reload();
    version = machine.version;
    missed = 0;
    redraw.all();
  } catch (e) {
    if (++missed > 2) redraw.noContact();
  }
}

// Once a second: queue, clients and updates.
export async function pollLink() {
  try {
    const reply = await fetch('/link/state');
    link = reply.ok ? await reply.json() : null;
  } catch (e) {
    link = null;
  }
  redraw.connections();
}
