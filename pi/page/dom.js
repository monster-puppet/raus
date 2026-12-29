// Small tools for building and changing the page. Nothing in here knows about the machine.

export const $ = id => document.getElementById(id);

// A new element. Every entry of props is set on it (textContent, className, onclick and so on),
// the children are appended.
export function make(tag, props = {}, ...children) {
  const element = Object.assign(document.createElement(tag), props);
  element.append(...children);
  return element;
}

// The markup of one icon. The drawings are at the top of index.html.
export const icon = name => `<svg class="i" aria-hidden="true"><use href="#${name}"/></svg>`;

// People who asked their device for less movement get none.
export const still = matchMedia('(prefers-reduced-motion:reduce)');

export const number = n => n.toLocaleString('en-US');
// An amount of data in words. \u00a0 is a space at which the line is not broken.
export const megabytes = mb => mb < 1000 ? (+mb).toFixed(mb < 10 ? 1 : 0) + '\u00a0MB' : (mb / 1000).toFixed(1) + '\u00a0GB';
export const minutes = seconds => Math.floor(seconds / 60) + ':' + String(seconds % 60).padStart(2, '0');

// How long ago something was, in words. time: seconds since 1970.
export function ago(time) {
  const seconds = Date.now() / 1000 - time;
  if (seconds < 120) return 'just now';
  if (seconds < 7200) return Math.round(seconds / 60) + ' minutes ago';
  if (seconds < 172800) return Math.round(seconds / 3600) + ' hours ago';
  return Math.round(seconds / 86400) + ' days ago';
}

// A colour of the machine, [red, green, blue], as the style sheet wants it.
export const colour = rgb => rgb ? `rgb(${rgb})` : '';

// Writes a text only if it is another one than before, so that the browser has nothing to do twice a second.
export function write(element, text) {
  if (element.textContent !== String(text)) element.textContent = text;
}

// The same for an attribute.
export function attribute(element, name, value) {
  if (element.getAttribute(name) !== String(value)) element.setAttribute(name, value);
}

// Lets an element slide in. direction: 1 comes from the right, -1 from the left.
export function slideIn(element, direction) {
  element.style.setProperty('--d', direction);
  element.classList.remove('in_');
  void element.offsetWidth;                  // the browser has to see that the class was gone
  element.classList.add('in_');
  clearTimeout(element.slideTimer);
  element.slideTimer = setTimeout(() => element.classList.remove('in_'), 900);
}

export function stopSlideIn(element) {
  clearTimeout(element.slideTimer);
  element.classList.remove('in_');
}

// Changes a text. Words that change slide in.
export function say(element, text) {
  if (element.textContent == text) return;
  element.textContent = text;
  if (!text) return;
  element.classList.remove('chg');
  void element.offsetWidth;
  element.classList.add('chg');
}

// Shows a number. A number that grows counts up to its new value.
export function roll(element, value) {
  if (element.rollTo === value) return;
  const from = element.rollAt ?? value;
  const start = performance.now();
  element.rollTo = value;
  cancelAnimationFrame(element.rollFrame);
  if (value < from || still.matches || document.hidden) {
    element.rollAt = value;
    element.textContent = number(value);
    return;
  }
  const frame = time => {
    const part = Math.min(1, (time - start) / 480);
    element.rollAt = Math.round(from + (value - from) * part);
    const text = number(element.rollAt);
    if (element.textContent !== text) element.textContent = text;
    if (part < 1) element.rollFrame = requestAnimationFrame(frame);
  };
  element.rollFrame = requestAnimationFrame(frame);
}

// Forgets what roll has shown, so that the next number is drawn again.
export function forgetRoll(element) {
  element.rollTo = null;
}

// A part of a list opens and closes smoothly.
export function fold(element, open) {
  if (element.folding) element.folding.cancel();
  const height = element.hidden ? 0 : element.offsetHeight;
  element.hidden = false;
  if (still.matches) {
    element.hidden = !open;
    return;
  }
  element.style.overflow = 'hidden';
  element.folding = element.animate([
    { height: (open ? 0 : height) + 'px', opacity: open ? 0 : 1 },
    { height: (open ? element.offsetHeight : 0) + 'px', opacity: open ? 1 : 0 },
  ], { duration: 280, easing: 'cubic-bezier(.2,.8,.2,1)' });
  element.folding.onfinish = () => {
    element.style.overflow = '';
    element.hidden = !open;
    element.folding = null;
  };
}

// A row that opens and closes the part below it. remember is told whether it is open now.
export function unfold(button, more, remember) {
  const open = button.getAttribute('aria-expanded') != 'true';
  button.setAttribute('aria-expanded', open);
  remember(open);
  fold(more, open);
}

// The word with a small arrow at the right end of a row.
export const arrow = text => make('span', { className: 'go_', innerHTML: text + icon('next_') });

// Builds a part of the page again only when what it shows has changed.
// The element remembers the last value in its data-k.
export function whenChanged(element, value, build) {
  const key = JSON.stringify(value);
  if (element.dataset.k != key) {
    element.dataset.k = key;
    build();
  }
}

// The same for a piece of markup that belongs to a key.
export function setOnce(element, key, html) {
  const k = String(key);
  if (element.dataset.k !== k) {
    element.dataset.k = k;
    element.innerHTML = html;
  }
}

// A button that has to be tapped twice: the first tap only asks.
export function sure(button, act) {
  button.onclick = () => {
    if (button.dataset.s) return act();
    button.dataset.s = 1;
    const text = button.textContent;
    button.textContent = 'Tap again';
    setTimeout(() => {
      delete button.dataset.s;
      button.textContent = text;
    }, 3000);
  };
  return button;
}
