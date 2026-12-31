// One slider with its name and its value in words.
import { $, make, write } from './dom.js';
import { touch } from './machine.js';

// parent: an element or its id. words(value) gives the text beside the name. send(value) is called when the finger lets go.
// The input gets a function refresh(), to call after its value was set from outside.
export function slider(parent, id, name, min, max, step, words, send) {
  const label = make('label', { className: 's', innerHTML: '<span class="n"></span><b></b><input type="range">' });
  label.children[0].textContent = name;
  const input = label.lastChild;
  input.id = id;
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
  (parent.append ? parent : $(parent)).append(label);
  return input;
}
