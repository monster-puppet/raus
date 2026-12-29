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
    input.style.setProperty('--p', 100 * (input.value - min) / (max - min) + '%');
  };
  input.oninput = () => {
    touch();
    input.refresh();
  };
  input.onchange = () => send(+input.value);
  (parent.append ? parent : $(parent)).append(label);
  return input;
}
