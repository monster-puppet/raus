// An orange ring that runs out from under the finger, over the button that was touched and no further.
import { make, still } from './dom.js';

// Gives the element, to take it away early when the finger scrolls instead.
export function ripple(button, x, y) {
  if (still.matches) return null;
  const { left, top, width, height } = button.getBoundingClientRect();
  const style = getComputedStyle(button);
  const far = Math.hypot(Math.max(x - left, left + width - x), Math.max(y - top, top + height - y));
  const wave = make('i');
  const box = make('div', { className: 'ripple_' });
  Object.assign(box.style, { left: left + 'px', top: top + 'px', width: width + 'px', height: height + 'px', borderRadius: style.borderRadius });
  Object.assign(wave.style, { left: x - left - far + 'px', top: y - top - far + 'px', width: 2 * far + 'px', height: 2 * far + 'px' });
  box.append(wave);
  document.body.append(box);
  if (style.backgroundColor == getComputedStyle(wave).backgroundColor) wave.style.background = style.color;        // orange on orange shows nothing
  if (!button.matches('.sw,.it,.ex,.bk,.lk,nav button')) box.animate([{ transform: 'none' }, { transform: 'scale(.965)' }], { duration: 80, fill: 'forwards' });      // like the button
  wave.animate([
    { transform: 'scale(.12)', opacity: .65, easing: 'cubic-bezier(.3,.5,.5,1)' },
    { transform: 'scale(1)', opacity: .45, offset: .65 },
    { transform: 'scale(1)', opacity: 0 },
  ], { duration: 400, fill: 'forwards' }).onfinish = () => box.remove();
  return box;
}
