// Bright or dark. Every screen keeps its own choice. Without one it follows the device.
// This file is no module: it is loaded in the head, so that the page never starts in the wrong colours.
// settings.js uses both names.
var systemDark = matchMedia('(prefers-color-scheme:dark)');

function applyLook(choice) {
  try {
    choice = choice || localStorage.look;
  } catch (e) {
    // this browser keeps nothing: the device decides
  }
  document.documentElement.dataset.look = choice || (systemDark.matches ? 'dark' : 'bright');
}

applyLook();
