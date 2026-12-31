// One big switch, for everything that is either on or off. The button itself is in index.html.
import { $, attribute, write } from './dom.js';
import { touch } from './machine.js';

// act(on) is called when somebody has turned it.
export function startSwitch(id, act) {
  $(id).setAttribute('role', 'switch');
  $(id).append(document.createElement('span'));
  showSwitch(id, false);
  $(id).onclick = () => {
    const on = $(id).getAttribute('aria-checked') != 'true';
    touch();
    showSwitch(id, on);
    act(on);
  };
}

export function showSwitch(id, on) {
  attribute($(id), 'aria-checked', !!on);
  write($(id).firstElementChild, on ? 'On' : 'Off');
}
