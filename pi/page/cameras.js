// The live pictures of both cameras: on the Cameras tab, and in the guided setup.
// The cameras are on as long as somebody looks: asking for a picture switches them on,
// and they go off by themselves a few seconds later.
import { $, write } from './dom.js';
import { busy, machine } from './machine.js';
import { tab } from './tabs.js';

// Runs three times a second.
export function lookAtCameras() {
  const setup = machine.setup != null;
  const here = tab == 'cams' && !setup;
  const off = busy() && !machine.cams;
  const want = (here && !off || setup && machine.cams && busy()) && !document.hidden && $('dark').hidden;
  let live = 0;
  for (const camera of 'AB') {
    const picture = $((setup ? 'w' : '') + camera);
    if (!picture) continue;
    picture.hidden = !(Date.now() - (picture.loadedAt || 0) < 1500);
    live += !picture.hidden;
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
      picture.src = '/cam/' + camera + '?' + Date.now();
    }
  }
  if (!here) return;
  if (live) write($('cmsg'), 'Green rings mark what the machine sees as a bean.');
  else if (off) write($('cmsg'), 'The cameras are off while the machine does this.');
  else write($('cmsg'), machine.eye || 'Turning the cameras on…');
}
