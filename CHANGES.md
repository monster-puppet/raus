# Changes

## 2.7.32
- 56 pictures per second can be calibrated and sorts better: the two cameras take turns, the machine decides with fewer pictures of each bean and blows a little longer. 120 stays as it was. Calibrate again after changing it

## 2.7.31
- Settings > Machine > Cameras: the pictures per second. 120 uses the middle of the camera, 56 the full picture

## 2.7.30
- The sorting animation also moves on the screen of the machine, at 20 pictures per second. It stands still if the cameras become slower
- Both trays shake with full strength unless something else is set, also after a calibration

## 2.7.29
- Waking up from standby, the picture spreads from the middle to the edges, and bright parts come before dark ones
- Settings > Machine and General: a list of what is on the page, with a mark for where you are. Tap a name to go there
- The resolution of the cameras and the colour accuracy are together under Cameras
- Round corners everywhere

## 2.7.28
- Finding beans is faster, with exactly the same colours
- Settings > Machine: the colour accuracy. Exact looks at every pixel of a bean, Fast at a quarter of them. Both settings of the cameras say how fast each choice is

## 2.7.27
- Settings > Debug: a drop test. Drop single beans past the cameras and see how often and how well both saw them. All pictures of the last test are kept
- The resolution of the cameras can be chosen, and the usual one is smaller: 384 x 216. No pictures are lost any more, also with many beans at once
- Settings > Wi-Fi shows how strong the signal is

## 2.7.26
- The beans on the sorting picture lie and turn differently, each in its own way

## 2.7.25
- The photo fills the whole start screen, in the colours of the look
- While sorting, the beans fly over the photo instead of in a black box

## 2.7.24
- The upper tray shakes 36 times per second, and the calibration looks for its best speed around that

## 2.7.22
- Every slider has a button on each side for exactly one step. Held down, it goes on slowly
- The tray test under Settings > Machine also goes from 1 to 100 shakes per second

## 2.7.20
- The screen slowly gets darker during the last minute before standby

## 2.7.18
- No tab Live any more: the cameras are under Settings > Debug
- Larger buttons in the bar at the top

## 2.7.16
- Debug: the compressor runs for 5 seconds

## 2.7.15
- Debug in two columns, all on one screen, and the pressure gauge has a needle
- Stop only shows while a part really runs, no longer after a click of a valve

## 2.7.14
- Debug always shows the air pressure, on a gauge with bar and psi

## 2.7.13
- Debug: shorter, with one line for every part

## 2.7.12
- Debug: a switch for each tray, the pressure in bar and psi, and much less text

## 2.7.11
- The page can be put on the home screen of a phone as an app, with its own icon and without the browser around it

## 2.7.10
- The display has round corners

## 2.7.9
- Choose the logo under General: RAUS or the red LADN stamp
- A shorter menu in Settings: Machine holds the air pressure and the trays, General holds the logo, the colours and standby

## 2.7.8
- One big switch for everything that is on or off
- Sliders glide to their new place, and the knob grows under the finger
- Firmware always shows what the version that runs has brought
- Test parts is now called Debug
- The air pressure can be set to 1.9 bar at most, and the compressor always stops above 2.1 bar
- Without a signal from the pressure sensor the compressor stays off, and the screen says why

## 2.7.7
- Test parts: the pressure sensor, with its pressure and its voltage, and whether it is connected

## 2.7.6
- Test parts: the trays, one by one or together, with 1 to 100 shakes per second and any strength
- Every camera preview shows how its pictures are taken: ISO, exposure time, pictures per second and focus
- The tab Cameras is now called Live
- The magnets of the trays never get a pulse longer than 6 ms, however slowly they shake

## 2.7.5
- A page that fits on the screen no longer moves when you pull it

## 2.7.4
- The display of the machine shows texts and light buttons in the warmer cream too, no longer almost white

## 2.7.3
- A softer orange, and the dark colours are a lighter, warm brown
- The bright colours are darker and warmer on the display of the machine, which showed them almost white. Phones keep theirs

## 2.7.2
- Bigger buttons in the menu, and the power button looks like the others. The logo is the way to Sort. Phones keep their menu
- The menu stays where it is when the Stop button appears
- The machine shows the time, under the logo
- New: Settings > Screen > Colours > Automatic, bright from 7:00 to 20:00 and dark at night

## 2.7.1
- A tap right after a swipe counts. Before, it was often lost, and you had to tap twice
- A quick orange ripple under the finger shows that a button was touched
- After two minutes without a touch the screen of the machine goes back to Sort, unless something is running

## 2.7.0
- Swiping: the page follows your finger, with the next one beside it. Let go, and it goes on or springs back. You can catch it while it still moves
- Scrolling no longer waits for the rest of the page. On the touchscreen, a page that is pulled past its top or its end springs back
- Buttons give way as soon as a finger is on them
- A camera that does not answer is named, with what to check, after a few seconds. Before, the tab Cameras stayed empty, and a job could wait forever

## 2.6.1
- New versions are found within about a minute
- The choice in Settings > Firmware is now called Automatic updates

## 2.6.0
- New: Settings > Firmware > Install new versions by themselves. Switched on, the machine installs every new version without asking, when nobody has used it for five minutes and nothing is running. A version that did not work is not tried again. It is off unless you switch it on
- The machine looks for a new version sooner after the start, and again after five minutes if GitHub could not be reached
- A dark screen stays dark when the programs start again

## 2.5.0
- Settings > Test parts shows the pictures of both cameras brightened, for looking and aiming. Sorting still uses the dark pictures, with their short exposure
- The tab Cameras shows only the two pictures, next to each other and as large as the screen allows
- Connecting a phone: the machine shows a QR code. Scan it with the phone and approve it on the machine. The code to type is still there
- The scroll bars are slim and in the colours of the page
- The dark look is a little lighter
- A swipe inside a page of the settings goes back to the menu, and from there forward to the page again, before it goes to another tab

## 2.4.1
- Settings > Firmware looks for a new version by itself when you open it
- Touchscreen: a finger scrolls and swipes again. The desktop of the Raspberry Pi had turned it into a mouse, which marked text instead

## 2.4.0
- New: Settings > Test parts. Switches the light on and off, opens each valve once and runs the compressor for 3 seconds. It works without cameras and before the machine is calibrated

## 2.3.0
- Settings > Wi-Fi shows the address of the machine in your network. So does the Wi-Fi screen of the guided setup
- Touchscreen: the tabs at the top are much larger and have icons, so they are easy to hit with a finger

## 2.2.0
- New: Settings > Data. Switched on, the machine keeps everything about every batch for working on it later: what the cameras saw of every bean and what was decided about it, a photo of every bean, the air pressure, and short bursts of whole camera pictures. It is off unless you switch it on, and nothing is sent anywhere
- History shows the batches that have such data. A browser can download them as one file, and you can type in what you counted by hand in the two boxes
- For programmers: `DATA.md` describes the files, and `tools/replay.py` sorts a collected batch again on any computer, also with changed settings
- The sorting itself is unchanged

## 2.1.0
- History shows for every new batch how tight the timing was: how old the pictures were when the program decided with them, how much time was left then, how many beans were decided in a hurry, pictures that were skipped and puffs that came too late
- On a slow Wi-Fi the photo of the Sort tab is there again as soon as the tab opens

## 2.0.0
- The whole software of the Raspberry Pi is rebuilt in small, tidy parts. Every page, button, setting and result is as before, and an update keeps all your data
- Finding the beans in a picture takes about half the time
- On Raspberry Pi OS 12 the cameras find the beans exactly as on Raspberry Pi OS 13
- The connection program disturbs the sorting far less: it asks less often and deletes old photos in the background
- The page can no longer get stuck on "starting" or "Stopping.", and the screen no longer stays dark after a touch at the wrong moment
- The machine's own Wi-Fi closes reliably after its five minutes
- On phones the browser now runs nothing on the control page but the machine's own program files
- Calibration and the small settings are written so that a power cut cannot damage them
- New installations: the line on the RAUS website installs exactly the version shown there, and the screen shows the control page as soon as the machine is ready
- For developers: all tests are in the folder tests, and python3 tests/run.py runs them

## 1.9.0
- The white is now a warm cream, on the bright and the dark screen, and on phones
- Beans: every profile is a card with an arrow, so you can see that it opens
- Guided setup: the Wi-Fi screen is skipped when the machine is already connected
- Guided setup: the boards, cameras and light are checked by themselves, and the trays start by themselves when you come to their screen

## 1.8.0
- New sorting animation: one stream of beans, the pale ones turn off to their own orange line. On the screen of the machine itself it is a still picture for now
- A long batch name no longer runs into the animation

## 1.7.0
- Bright or dark: choose the colours under Settings > Screen. Every screen and phone has its own choice
- Swipe with one finger to the next or previous tab
- Swipe with two fingers to the right to go back, to the left to go forward

## 1.6.0
- The cameras switch on by themselves when you open the Cameras page, and off again when nobody looks
- Machine is called Settings
- Simpler Sort page: the button says Start, and the coloured dot is gone

## 1.5.1
- Software is called Firmware under Machine, and shows an orange Update label when a new version is ready

## 1.5.0
- The control page moves: pages slide, numbers count up, lists open smoothly
- Machine is tidy now: a menu with Calibrate, Air pressure, Trays, Wi-Fi, Standby and Software, each on its own page
- Batches is called History
- A tap on the logo goes back to Sort

## 1.4.0
- One line sets up a new Raspberry Pi and its Pico: install.sh
- Wi-Fi with the phone: after the installer, one QR code is enough and the page opens by itself

## 1.3.0
- Wi-Fi in the guided setup and under Machine. Type the password on the touchscreen, or scan a QR code and do it on your phone
- A keyboard on the touchscreen
- Power button in the corner of the screen: Standby, Restart, Switch off
- Standby: the screen goes dark after 10 minutes without a touch. You can change the time under Machine

## 1.2.0
- Short films in the guided setup show every step: boxes, lights, trays, the white paper, filling in the beans, teaching and the first batch

## 1.1.1
- The Stop button is always completely visible, also on very small phones

## 1.1.0
- Guided setup: a new machine walks you through checking, calibrating, teaching your first beans and sorting your first batch. You can run it again under Machine

## 1.0.1
- The list of batches shows which beans were sorted, and up to 100 batches

## 1.0.0
- First version: sorting, bean profiles taught with photos, control page, phones and services, queue, updates for both boards
