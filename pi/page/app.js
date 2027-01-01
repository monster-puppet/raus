// The control page of the machine. The same page runs on its own touchscreen and on every approved phone.
// This file starts everything, and draws the page again with every answer of the machine.
import { startBeans, drawBeans } from './beans.js';
import { lookAtCameras } from './cameras.js';
import { $, write } from './dom.js';
import { drawConnections, loadLog, startConnections } from './connect.js';
import { loadHistory } from './history.js';
import { startKeyboard } from './keyboard.js';
import { busy, machine, ownScreen, poll, pollLink, redraw } from './machine.js';
import { markPart, startParts } from './parts.js';
import { drawLeaving, rest, sheet, startPower } from './power.js';
import { drawDrops } from './drop.js';
import { chooseLook, drawCalibrateButton, drawCalibration, drawMenu, drawSliders, drawTrayButton, loadCollected, lookAtAir, makeSliders, startSettings } from './settings.js';
import { drawSetup, startSetup } from './setup.js';
import { drawChoice, drawNext, drawNoContact, drawNumbers, drawStage, drawWarnings, startSorting } from './sorting.js';
import { feed, startStream } from './stream.js';
import { startSwipes } from './swipe.js';
import { historyMoved, onPeek, onShow, placeInAddress, show, startTabs, sub } from './tabs.js';
import { lookForUpdate, startUpdate } from './update.js';
import { pollNet, startWifi } from './wifi.js';

let drawn = false;                // the machine has answered at least once

// Everything that follows the state of the machine. The order matters: later parts read what earlier ones wrote.
// The time under the logo. A phone has its own.
function tellTime() {
  const now = new Date();
  write($('now'), now.getHours() + ':' + String(now.getMinutes()).padStart(2, '0'));
  $('now').hidden = !ownScreen;
}

function draw() {
  if (!drawn) {
    drawn = true;
    document.querySelector('main').className = '';     // the page stayed hidden until now
    makeSliders();
  }
  const working = busy();
  const batch = machine.batch_now;
  const sorting = working && machine.job == 'sort';
  drawStage(working, batch, sorting);
  rest();
  drawMenu();
  drawDrops();
  drawLeaving();
  drawWarnings(working, sorting);
  drawCalibrateButton(working);
  drawChoice(working);
  drawBeans(working);
  drawTrayButton(working);
  const [good, pale] = drawNumbers(batch);
  drawCalibration(working);
  drawSliders();
  drawNext(working, sorting);
  feed(sorting && batch ? good : null, pale);
  drawSetup(working, batch, sorting);
}

redraw.all = draw;
redraw.noContact = drawNoContact;
redraw.connections = () => {
  if (drawn) {
    drawConnections();
    draw();
  }
  loadLog();
};

// more to do when a tab opens
onShow.hist = onPeek.hist = loadHistory;
onShow.con = pollLink;
onShow.mach = () => {
  markPart();
  pollNet();
  loadCollected();
  if (sub == 'soft') {
    lookForUpdate();
    pollLink();
  }
};

startTabs();
addEventListener('popstate', event => {
  const direction = historyMoved(event);
  sheet(false);
  show(...placeInAddress(), direction);
});
startSettings();
startParts();
startSorting();
startConnections();
startUpdate();
startPower();
startSwipes();
startWifi();
startKeyboard();
startSetup();
startBeans();
startStream();

show(...placeInAddress());
poll().then(pollLink);
setInterval(poll, 500);
setInterval(tellTime, 1000);
setInterval(pollLink, 1000);
setInterval(lookAtCameras, 350);
setInterval(lookAtAir, 1000);
chooseLook();
tellTime();
