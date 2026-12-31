// The live pictures of both cameras: on the tab Live, in the guided setup, and brightened on the page Test parts.
// The cameras are on as long as somebody looks: asking for a picture switches them on,
// and they go off by themselves a few seconds later.
import { $, make, write } from './dom.js';
import { busy, machine } from './machine.js';
import { sub, tab } from './tabs.js';

let seen = 0;                     // when there was last a picture, or nobody who looked
let bright = false;               // the brightened pictures on the page Test parts are open

export function showBright(on) {
  bright = on;
  $('tcams').hidden = !on;
  write($('tshow'), on ? 'Close preview' : 'Preview');
  if (on) $('tcams').scrollIntoView({ block: 'end' });
}

// The line on a picture: how it was taken. It comes and goes with the picture.
function tellHow(picture, how) {
  const line = picture.line = picture.line || make('p', { className: 'how' });
  if (line.parentNode != picture.parentNode) picture.after(line);
  line.hidden = picture.hidden || !how;
  if (line.hidden) return;
  const words = ['ISO ' + how.iso, how.fps + ' fps'];
  if (how.exposure_us) words.splice(1, 0, '1/' + Math.round(1e6 / how.exposure_us) + ' s');
  if (how.focus) words.push('Focus ' + Math.round(100 / how.focus) + ' cm');
  write(line, words.join('   '));
}

// Runs three times a second.
export function lookAtCameras() {
  const setup = machine.setup != null;
  if (bright && (setup || busy() || tab != 'mach' || sub != 'test')) showBright(false);
  const here = (tab == 'cams' || bright) && !setup;
  const off = busy() && !machine.cams;
  const want = (here && !off || setup && machine.cams && busy()) && !document.hidden && $('dark').hidden;
  let live = 0;
  for (const camera of 'AB') {
    const picture = $((setup ? 'w' : bright ? 't' : '') + camera);
    if (!picture) continue;
    picture.hidden = !(Date.now() - (picture.loadedAt || 0) < 1500);
    live += !picture.hidden;
    tellHow(picture, (machine.how || {})[camera]);
    if (want && !picture.waiting) {
      picture.waiting = 1;
      picture.onload = () => {
        picture.waiting = 0;
        picture.loadedAt = Date.now();
        picture.hidden = false;
      };
      picture.onerror = () => {
        picture.waiting = 0;
      };
      picture.src = '/cam/' + camera + '?' + (bright ? 'bright=1&' : '') + Date.now();
    }
  }
  if (live || !here || off) seen = Date.now();
  if (!here) return;
  // only the pictures, and words only when there are none to come
  const trouble = live ? '' : off ? 'The cameras are off while the machine does this.' : machine.eye || (Date.now() - seen > 4000 ? 'Starting the cameras' : '');
  const line = $(bright ? 'tmsg' : 'cmsg');
  line.hidden = !trouble;
  write(line, trouble);
}
