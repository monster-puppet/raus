// The tab Connect, and everything else that comes from the connection program:
// the queue on the Sort tab, the code and the question when something wants to connect,
// the list of the connected phones, apps and services, and the log of what happened.
import { $, ago, arrow, attribute, icon, make, sure, unfold, whenChanged, write } from './dom.js';
import { link, machine, pollLink, postLink } from './machine.js';
import { show, tab } from './tabs.js';
import { drawUpdate } from './update.js';

let openClient = null;            // the client whose details are unfolded

export function startConnections() {
  $('logbox').ontoggle = pollLink;
  $('chome').onclick = () => postLink('open');
  $('cnet').onclick = () => postLink('connect', { address: $('addr').value });
  $('remote').onclick = () => postLink('remote', { off: !link.remote_off });
}

export function drawConnections() {
  const off = !link;
  $('coff').hidden = !off;
  $('conin').hidden = off;
  $('addq').hidden = off;
  $('vck').disabled = off;
  if (off) {
    $('queue').hidden = true;
    write($('ver'), 'Version ' + machine.version);
    return;
  }
  drawQueue();
  drawUpdate(link.update);
  drawGate();
  attribute($('remote'), 'aria-checked', !link.remote_off);
  write($('rtx'), link.remote_off ? 'Off. Services can only read, and stop the machine.' : 'On. Every service can do what you ticked.');
  write($('kb'), link.screen ? 'Easier to type on a phone that you have connected first.' : '');
  drawClients();
}

// The batches that wait, on the Sort tab, and the button that starts the first of them.
function drawQueue() {
  const queue = link.queue;
  whenChanged($('ql'), [queue, machine.profiles.map(p => p.name)], () => {
    $('queue').hidden = !queue.length;
    $('ql').replaceChildren(...queue.map((item, i) => {
      const remove = make('button', { className: 'x', innerHTML: icon('x'), onclick: () => postLink('unqueue', { item: item.id }) });
      remove.setAttribute('aria-label', 'Remove from the queue');
      const beans = (machine.profiles.find(p => p.id == item.profile) || {}).name || 'Unknown beans';
      return make('div', { className: 'it' },
        make('div', {},
          make('b', { textContent: (i + 1) + '. ' + (item.name || 'No name') }),
          make('small', { textContent: beans })),
        remove);
    }));
    if (queue[0]) {
      const name = queue[0].name;
      const short = name && name.length > 22 ? name.slice(0, 21) + '…' : name;
      $('next').innerHTML = icon('play');
      $('next').append('Next' + (name ? ': ' + short : ''));
    }
  });
}

// The dark box at the top: a code to type on the phone, or the question whether something may connect.
function drawGate() {
  const gate = link.gate;
  const box = $('gate');
  $('t_con').classList.toggle('new', !!gate.want);
  // In the guided setup the box stands outside the part that is hidden while the connection program is off.
  if (machine.setup != null && $('conin').previousElementSibling != box) $('conin').before(box);
  whenChanged(box, [gate.code, gate.want, gate.note, gate.service, gate.kind], () => {
    box.hidden = !(gate.code || gate.want || gate.note || gate.kind);
    box.replaceChildren();
    if (gate.want) {
      askToApprove(box, gate.want);
    } else if (gate.code) {
      showCode(box, gate);
    } else if (gate.note) {
      box.append(make('div', { className: 'row', style: 'justify-content:space-between' },
        make('p', { textContent: gate.note }),
        closeButton('OK')));
    } else {
      box.append(make('p', { className: 'dim', textContent: 'Contacting ' + (gate.service ? gate.service.address : '') + '…' }));
    }
  });
}

const closeButton = text => make('button', { className: 'b l', textContent: text, onclick: () => postLink('close') });

function askToApprove(box, want) {
  const phone = want.kind == 'phone';
  const rights = phone ? null : rightsBoxes(link.names, want.rights, want.rights);
  const about = phone
    ? 'It will be able to do everything that this screen can do.'
    : [want.address, want.account ? 'account: ' + want.account : ''].filter(Boolean).join(', ') || 'App in your home network';
  box.append(
    make('h2', { textContent: want.name + ' wants to connect' }),
    make('p', { className: 'dim', textContent: about }));
  if (rights) {
    box.append(want.rights.length ? make('p', { style: 'margin-top:16px', textContent: 'What may it do?' }) : '', rights);
  } else {
    box.append(make('div', { style: 'height:20px' }));
  }
  box.append(make('div', { className: 'row' },
    make('button', { className: 'b', textContent: 'Approve', onclick: () => postLink('approve', { id: want.id, rights: rights ? [...rights.on] : null }) }),
    make('button', { className: 'b l', textContent: 'Decline', onclick: () => postLink('decline', { id: want.id }) })));
  show('con');
}

function showCode(box, gate) {
  const home = gate.kind == 'home';
  if (home && link.screen) return showPicture(box, gate);
  const where = home
    ? ['On your phone, open ', make('em', { textContent: link.address }), ' and type this code. The browser warns once, because the machine makes its own certificate. Choose Continue.']
    : ['Log in to ', make('em', { textContent: gate.service.name }), ' (' + gate.service.address + ') and type this code there.'];
  box.append(
    make('p', { className: 'dim' }, ...where),
    make('div', { className: 'code', textContent: gate.code }));
  if (home) {
    box.append(make('p', {
      className: 'dim',
      style: 'font-size:13px;margin-bottom:18px;overflow-wrap:anywhere',
      textContent: 'Fingerprint, for apps and careful people: ' + link.fingerprint.match(/.{8}/g).join(' '),
    }));
  }
  box.append(closeButton('Cancel'));
}

// The same for the screen of the machine: a picture for the camera of the phone, and the code to type if that does not work.
function showPicture(box, gate) {
  const picture = make('img', { alt: 'QR code for the phone', src: '/link/code.png?' + Date.now(), onerror: () => picture.remove() });
  box.append(make('div', { className: 'scan' },
    picture,
    make('div', {},
      make('h2', { textContent: 'Scan this with your phone' }),
      make('p', { className: 'dim', textContent: 'Use its camera, in the same Wi-Fi. The browser warns once, because the machine makes its own certificate. Choose Continue. Then approve the phone here.' }),
      make('p', { className: 'dim' }, 'Or open ', make('em', { textContent: link.address }), ' and type:'),
      make('div', { className: 'code', textContent: gate.code }),
      closeButton('Cancel'))),
  make('p', {
    className: 'dim',
    style: 'font-size:13px;margin:18px 0 0;overflow-wrap:anywhere',
    textContent: 'Fingerprint, for apps and careful people: ' + link.fingerprint.match(/.{8}/g).join(' '),
  }));
}

// A group of boxes to tick, one for every right. names: right -> words. ticked: the rights that are on.
// only: if given, no other rights are offered. The group keeps the ticked rights in its .on (a Set),
// and calls its .changed() after every tap, if somebody has put a function there.
function rightsBoxes(names, ticked, only) {
  const group = make('div', { className: 'rt' });
  group.on = new Set(ticked);
  for (const right in names) {
    if (only && !only.includes(right)) continue;
    const box = make('button', { type: 'button', textContent: names[right] });
    box.setAttribute('role', 'checkbox');
    box.setAttribute('aria-checked', group.on.has(right));
    box.onclick = () => {
      if (group.on.has(right)) group.on.delete(right);
      else group.on.add(right);
      box.setAttribute('aria-checked', group.on.has(right));
      if (group.changed) group.changed();
    };
    group.append(box);
  }
  return group;
}

// Everything that is connected. The list is built again when something changes,
// and "last seen" counts in whole minutes for that.
function drawClients() {
  const clients = link.clients;
  const shown = clients.map(client => ({ ...client, seen: client.online ? 0 : Math.round(client.seen / 60) }));
  whenChanged($('clients'), shown, () => $('clients').replaceChildren(...clients.map(clientRow)));
}

function clientRow(client) {
  const row = make('div', { className: 'li' });
  const dot = make('span', { className: 'dot' + (client.online ? ' on' : '') });
  const more = make('div', { hidden: openClient != client.id });
  const kind = client.kind == 'service' ? client.address.replace('https://', '')
    : client.kind == 'phone' ? 'Phone, full control'
    : 'App at home';
  const state = client.online ? 'connected' : client.why || 'last seen ' + ago(client.seen);
  row.append(
    make('button', {
      className: 'it ex',
      ariaExpanded: String(openClient == client.id),
      onclick: event => unfold(event.currentTarget, more, open => {
        openClient = open ? client.id : null;
      }),
    },
    make('div', {},
      make('b', { textContent: client.name + (client.me ? ' (this phone)' : '') }),
      make('small', { textContent: kind + ', ' + state })),
    dot,
    arrow('')),
    more);
  if (client.kind != 'phone') {
    const rights = rightsBoxes(link.names, client.rights);
    rights.changed = () => postLink('rights', { client: client.id, rights: [...rights.on] });
    more.append(rights);
  }
  more.append(sure(make('button', { className: 'b l s', textContent: 'Remove', style: 'margin-bottom:16px' }), () => postLink('remove', { client: client.id })));
  return row;
}

// The list of what happened, as long as it is open.
export async function loadLog() {
  if (tab != 'con' || !$('logbox').open) return;
  try {
    const entries = await (await fetch('/link/log')).json();
    $('log').replaceChildren(...entries.map(entry => {
      const when = new Date(entry.at).toLocaleString([], { dateStyle: 'short', timeStyle: 'short' });
      return make('div', { className: entry.ok ? '' : 'no', textContent: when + '  ' + entry.who + ': ' + entry.what });
    }));
  } catch (e) {
    // no answer: the list stays as it is
  }
}
