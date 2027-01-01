// One slider with its name, its value in words, and a button on each side for exactly one step.
import { $, make, write } from './dom.js';
import { touch } from './machine.js';

const HOLD = 450;                 // milliseconds until a held button goes on by itself
const PACE = 350;                 // and from one step to the next: slow enough to see what each one does

// parent: an element or its id. words(value) gives the text beside the name. send(value) is called when the finger lets go.
// The input gets a function refresh(), to call after its value was set from outside.
export function slider(parent, id, name, min, max, step, words, send) {
  const label = make('label', { className: 's', innerHTML: '<span class="n"></span><b></b><div class="fine"><button>\u2212</button><div><input type="range"></div><button>+</button></div>' });
  label.children[0].textContent = name;
  const input = label.querySelector('input');
  label.htmlFor = input.id = id;
  input.ariaLabel = name;
  input.min = min;
  input.max = max;
  input.step = step;
  input.refresh = () => {
    write(label.children[1], words(+input.value));
    const place = (input.value - min) / (max - min);
    input.style.setProperty('--p', place);       // where the knob is
    input.style.setProperty('--q', place);       // where it is seen: the style sheet lets it glide there
  };
  input.oninput = () => {
    touch();
    input.refresh();
  };
  // the knob grows for as long as a finger holds it
  input.onpointerdown = () => label.classList.add('held');
  input.onpointerup = input.onpointercancel = input.onblur = () => label.classList.remove('held');
  input.onchange = () => send(+input.value);
  const [less, more] = label.querySelectorAll('button');
  stepper(less, name + ', one step less', () => input.stepDown());
  stepper(more, name + ', one step more', () => input.stepUp());
  (parent.append ? parent : $(parent)).append(label);
  return input;

  // A tap is one step, holding goes on until the finger lets go.
  function stepper(button, words, move) {
    let timer;
    const go = () => {
      const before = input.value;
      move();
      if (input.value == before) return;
      input.oninput();
      send(+input.value);
    };
    const again = () => {
      go();
      timer = setTimeout(again, PACE);
    };
    button.ariaLabel = words;
    button.onpointerdown = () => {
      go();
      clearTimeout(timer);
      timer = setTimeout(again, HOLD);
    };
    button.onpointerup = button.onpointercancel = button.onpointerleave = () => clearTimeout(timer);
    button.oncontextmenu = event => event.preventDefault();
    button.onclick = event => {
      event.preventDefault();
      if (!event.detail) go();     // from a keyboard
    };
  }
}
