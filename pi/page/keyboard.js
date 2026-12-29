// A keyboard for the touchscreen of the machine. Only there, because phones and computers have their own.
// It comes up under every text field of the class "in".
import { $, make } from './dom.js';

// three layers of three rows each: letters, numbers, signs
const LAYERS = {
  a: ['qwertyuiopå', 'asdfghjklöä', 'zxcvbnm,.-'],
  n: ['1234567890', '@#&*()\'"/\\+', '!?:;_=%€$£'],
  s: ['[]{}<>|~^`', '§½¤¨´°²³µ', '«»¡¿÷×¬¦·'],
};

let layer = 'a';
let shift = false;
let field = null;                 // the text field that is typed into

export function startKeyboard() {
  const here = location.hostname == 'localhost' && matchMedia('(any-pointer:coarse)').matches || location.search == '?kbd';
  if (!here) return;

  document.addEventListener('focusin', event => {
    if (!event.target.matches('input.in')) return;
    field = event.target;
    field.inputMode = 'none';         // keeps the keyboard of the system away
    shift = false;
    layer = field.dataset.n ? 'n' : 'a';          // a field for numbers begins with the numbers
    lay();
    $('kbd').hidden = false;
    document.body.classList.add('kb');
    setTimeout(() => field && field.scrollIntoView({ block: 'center' }), 30);
  });
  // A tap on a key must not close the keyboard, so wait a moment and look where the cursor is then.
  document.addEventListener('focusout', () => setTimeout(() => {
    if (!document.activeElement || !document.activeElement.matches('input.in')) close();
  }, 60));
}

// Types a text at the cursor. null deletes one sign, or what is selected.
function type(text) {
  if (!field) return;
  const from = field.selectionStart ?? field.value.length;
  const to = field.selectionEnd ?? from;
  if (text === null) {
    if (from == to && from) field.setRangeText('', from - 1, from, 'end');
    else field.setRangeText('', from, to, 'end');
  } else if (field.value.length - (to - from) + text.length <= (field.maxLength > 0 ? field.maxLength : 999)) {
    field.setRangeText(text, from, to, 'end');
  }
  field.dispatchEvent(new Event('input', { bubbles: true }));
}

// One key. It acts when the finger comes down, and does not take the cursor out of the text field.
function key(label, act, look = '') {
  const button = make('button', { type: 'button', textContent: label, className: look, tabIndex: -1 });
  button.onpointerdown = event => {
    event.preventDefault();
    act();
  };
  return button;
}

function close() {
  $('kbd').hidden = true;
  document.body.classList.remove('kb');
  if (field) field.blur();
  field = null;
}

// Builds the keys of the layer that is on.
function lay() {
  const letters = layer == 'a';
  const rows = LAYERS[layer].map((signs, n) => {
    const keys = [...signs].map(sign => {
      const label = shift && letters ? sign.toUpperCase() : sign;
      return key(label, () => {
        type(label);
        if (shift) {
          shift = false;
          lay();
        }
      });
    });
    if (n != 2) return make('div', {}, ...keys);
    // the last row begins with Shift (or the way to more signs) and ends with Delete
    const turn = key(letters ? 'Shift' : layer == 'n' ? 'More' : 'Less', () => {
      if (layer == 'a') shift = !shift;
      else layer = layer == 'n' ? 's' : 'n';
      lay();
    }, 'w' + (shift && letters ? ' on' : ''));
    return make('div', {}, turn, ...keys, key('Delete', () => type(null), 'w'));
  });

  const bottom = make('div', {},
    key(letters ? '123' : 'ABC', () => {
      layer = layer == 'a' ? 'n' : 'a';
      lay();
    }, 'w'),
    key('Space', () => type(' '), 'sp'),
    key('Done', () => {
      const form = field && field.form;
      const typedIn = field;
      close();
      if (form && typedIn.value) form.requestSubmit();
    }, 'w on'));

  $('kbd').replaceChildren(...rows, bottom);
}
