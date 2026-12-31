// Bright, dark, or automatic: bright by day and dark by night. Every screen keeps its own choice. Without one it follows the device.
// This file is no module: it is loaded in the head, so that the page never starts in the wrong colours.
// settings.js uses these names.
var systemDark = matchMedia('(prefers-color-scheme:dark)');
var DAY = [7, 20];                // the hours at which the day begins and ends
var chosenLook;                   // 'bright', 'dark', 'auto', or nothing

function applyLook(choice) {
  try {
    choice = choice || localStorage.look || chosenLook;
  } catch (e) {
    // this browser keeps nothing: the device decides
  }
  chosenLook = choice || chosenLook;
  var hour = new Date().getHours();
  var dark = chosenLook == 'auto' ? hour < DAY[0] || hour >= DAY[1] : systemDark.matches;
  document.documentElement.dataset.look = chosenLook && chosenLook != 'auto' ? chosenLook : dark ? 'dark' : 'bright';
}

// The logo belongs to the machine. Each screen remembers it only to start with the right one.
function applyLogo(name) {
  try {
    if (name) localStorage.logo = name;
    name = name || localStorage.logo;
  } catch (e) {
    // this browser keeps nothing: the logo comes with the first answer of the machine
  }
  document.documentElement.dataset.logo = name || 'raus';
}

if (location.hostname == 'localhost') document.documentElement.dataset.own = '';                 // the display of the machine
applyLook();
applyLogo();
