// Wi-Fi: one box, which stands on the Wi-Fi page of the settings and in the guided setup.
// It shows the networks to choose from, or the codes for a phone that helps with the choice.
import { $, make, whenChanged } from './dom.js';
import { machine, post, redraw } from './machine.js';
import { tab } from './tabs.js';

export let network = null;        // the last answer of /net
export const wifiBox = make('div', { className: 'wf' });

let picked = null;                // the network whose password is asked for
let lookedOnce = false;           // the guided setup has looked for networks by itself

// what the machine is doing with its Wi-Fi, in words
const WORKING = {
  scan: 'Looking for Wi-Fi…',
  join: 'Connecting. This can take half a minute…',
  spot: 'Opening the Wi-Fi for your phone…',
  stop: 'Just a moment…',
};

export function startWifi() {
  $('wifi').append(wifiBox);
  setInterval(pollNet, 1500);
}

// Asks the machine to do something with its Wi-Fi, and shows what came of it.
async function ask(what, more = {}) {
  const ok = await post('/net', { do: what, ...more });
  await pollNet();
  return ok;
}

// Every second and a half, as long as the box can be seen.
export async function pollNet() {
  if (tab != 'mach' && machine.setup != 7) return;
  try {
    network = await (await fetch('/net')).json();
  } catch (e) {
    return;
  }
  // In the guided setup the machine looks for networks by itself, once.
  if (machine.setup == 7 && !lookedOnce && !network.list.length && !network.work) {
    lookedOnce = true;
    ask('scan');
    return;
  }
  if (machine.setup != 7) lookedOnce = false;
  drawNet();
  if (machine.setup == 7) redraw.all();
}

// How well a network comes in, 0 to 100: four bars, the word and the number.
const quality = signal => signal > 60 ? 'strong' : signal > 35 ? 'good' : 'weak';
const bars = signal => {
  const full = signal > 75 ? 4 : signal > 50 ? 3 : signal > 30 ? 2 : 1;
  const show = make('span', { className: 'bars', ariaHidden: 'true' });
  for (let n = 1; n <= 4; n++) show.append(make('i', { className: n <= full ? 'on' : '' }));
  return show;
};

const line = text => make('p', { className: 'dim', style: 'margin:6px 0 14px', textContent: text });

function drawNet() {
  const net = network;
  const spot = net.spot;
  const shown = [net.now, net.list.map(x => [x.ssid, x.open, x.signal]), net.work, net.error, net.done, spot && [spot.ssid, spot.joined, spot.itself], picked];
  whenChanged(wifiBox, shown, () => {
    let parts;
    if (net.work) parts = [line(WORKING[net.work])];
    else if (spot) parts = phoneHelps(spot);
    else parts = networks(net);
    wifiBox.replaceChildren(...parts);
  });
}

// The machine has opened a Wi-Fi of its own. A phone joins it and tells the machine which network to use.
function phoneHelps(spot) {
  const code = (picture, title, text) => make('div', { className: 'qr' },
    make('img', { src: picture + spot.ssid, alt: 'QR code' }),
    make('div', {},
      make('h3', { textContent: title }),
      make('p', { textContent: text })));

  const codes = make('div', { className: 'qrs' });
  if (spot.joined) {
    codes.append(code('/net/page.png?', 'Now choose your Wi-Fi on the phone', 'If the page is closed, scan this code to open it again.'));
  } else {
    const joins = 'It joins the Wi-Fi of the machine: ' + spot.ssid + ', password ' + spot.password + '. ';
    codes.append(
      code('/net/wifi.png?',
        spot.itself ? 'Scan this with your phone' : '1. Scan this with your phone',
        joins + (spot.itself ? 'Then a page opens by itself, where you choose your Wi-Fi.' : 'Your phone may say that it has no internet. That is right.')),
      code('/net/page.png?',
        spot.itself ? 'No page opened?' : '2. Then scan this one',
        spot.itself ? 'Some phones do not do that by themselves. Then scan this code too.' : 'It opens the page where you choose your Wi-Fi and type the password.'));
  }
  const cancel = make('button', { className: 'b l s', type: 'button', textContent: 'Cancel', onclick: () => ask('stop') });
  return [codes, make('div', { className: 'row', style: 'margin-top:12px' }, cancel)];
}

// The networks around, and the two buttons below them.
function networks(net) {
  const now = net.now || {};
  const parts = [];
  if (net.error) parts.push(make('p', { className: 'note', style: 'font-weight:500', textContent: net.error }));
  else if (now.why) parts.push(line(now.why));
  if (machine.setup == null) parts.push(line(now.ssid ? 'Connected to ' + now.ssid + '.' : now.wired ? 'Connected by cable.' : 'Not connected.'));
  if (now.ssid && now.signal != null) {
    parts.push(make('p', { className: 'dim heard', style: 'margin:6px 0 14px' }, `Signal: ${quality(now.signal)}, ${now.signal} %`, bars(now.signal)));
  }
  const addresses = now.addresses || [];
  if (addresses.length) parts.push(line('Address of the machine: ' + addresses.join(' and ')));

  for (const found of net.list) {
    if (found.company) continue;           // a network that asks for a name too: the machine cannot join those
    const mine = found.ssid == now.ssid;
    const words = (mine ? 'connected, ' : found.open ? 'no password, ' : '') + found.signal + ' %';
    const row = make('button', {
      className: 'it',
      type: 'button',
      disabled: mine,
      onclick: () => {
        picked = picked == found.ssid ? null : found.ssid;
        drawNet();
      },
    },
    make('div', {}, make('b', { textContent: found.ssid })),
    make('small', { className: 'heard' }, words, bars(found.signal)));
    parts.push(make('div', { className: 'li' }, row, ...(picked == found.ssid ? [passwordForm(found)] : [])));
  }

  const lookAgain = net.list.length ? 'Look again' : machine.setup != null ? 'Look for Wi-Fi' : 'Change Wi-Fi';
  parts.push(make('div', { className: 'row', style: 'margin-top:14px' },
    make('button', {
      className: 'b l s',
      type: 'button',
      textContent: lookAgain,
      onclick: () => {
        picked = null;
        ask('scan');
      },
    }),
    make('button', {
      className: 'b l s',
      type: 'button',
      textContent: 'Use my phone instead',
      onclick: () => {
        picked = null;
        ask('phone');
      },
    })));
  return parts;
}

// The field for the password, below the network that was tapped. An open network only gets the button.
function passwordForm(found) {
  const password = make('input', {
    className: 'in',
    type: 'text',
    maxLength: 63,
    placeholder: 'Password for ' + found.ssid,
    autocomplete: 'off',
    spellcheck: false,
  });
  const form = make('form', {}, found.open ? '' : password, make('button', { className: 'b s', textContent: 'Connect' }));
  password.setAttribute('aria-label', 'Password');
  password.setAttribute('autocapitalize', 'off');
  form.onsubmit = event => {
    event.preventDefault();
    ask('join', { ssid: found.ssid, password: found.open ? '' : password.value }).then(ok => {
      if (ok) picked = null;
    });
  };
  setTimeout(() => password.focus(), 50);
  return form;
}
