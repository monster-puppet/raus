# RAUS: collected data

Settings > Data > "Collect data: On" makes the machine keep everything about every batch that can help
to improve it later. It is off on a new machine. Nothing of this is sent anywhere: it stays on the
machine until you fetch it.

Collecting never slows the sorting. A thread of its own writes the files, with low priority. What it
cannot keep up with is left out and counted (`missed` in `summary.json`).

## Where it is

One folder for every batch: `~/.raus/collected/<batch id>/` on the machine
(`~/.raus_pretend/collected/` for the pretend machine on a PC).

To get it:

- History, in a browser that is not the touchscreen: the link "Download" of a batch gives one zip file.
- Or copy the folder: `scp -r pi@raus.local:.raus/collected/<batch id> .`

When less than 1.5 GB is free at the start of a batch, the oldest batches are deleted first. When less
than 0.4 GB is free during a batch, collecting stops for that batch (`stopped` in `summary.json`).
Settings > Data shows how much is kept and deletes it all.

## The files of one batch

All times are seconds. In `pictures.jsonl` and `bursts.jsonl` they are the clock of the machine as the
sorter used it. In `beans.jsonl` and `readings.jsonl` they count from the start of the sorting
(`clock_at_start` in `about.json`), which is easier to read.

### about.json

Written at the start. What was in use for this batch:

- `batch`, `name`, `by`, `profile`, `version`, `virtual` (true for a pretend machine)
- `started`: seconds since 1970. `clock_at_start`: the clock of the machine at that moment
- `calibration`: the whole calibration with the settings and the colour line of the bean profile of
  this batch, as `calibration.json` holds it. `latency` are the delays of the four valves, `lanes`
  where the four streams fall, `colour` the line between good and pale (`w`, `limit`), `strict` what
  the owner added to it
- `pictures_per_second`, `picture_size`, `jets_at` (mm below the look line)
- `sorter`: `margin`, `decide_before` (seconds), `both_valves_within` (mm)

### pictures.jsonl

One line for every camera picture, in the order in which the sorter got them, also the empty ones:

    ["A", 12.345678, 12.357701, [[x, y, [L, a, b], size], ...]]

camera, when the picture was taken, when the sorter got it, and the beans that were found in it:
place in pixels of the whole chip (1536 x 864), colour, size in pixels. The numbers are not rounded.

This is everything the sorter knew. `python3 tools/replay.py <folder>` sorts the batch again from
these lines and must give exactly the same verdicts. With a changed setting, for example
`python3 tools/replay.py <folder> strict=1.5`, it shows what that would have done to these very beans.

### beans.jsonl

One line for every bean, written when it has left the picture:

- `id`: its number. `cam`: which camera had each look, for example `"AABAB"`
- `t`, `s`, `z`, `lab`, `area`: for each look the time, the place along the fall and across it (mm),
  the colour [L, a, b] and the size
- `verdict`: `"kept"`, `"out"` (blown out), `"late"` (pale, but too late for the puff), or null for
  something that was never decided (seen less than three times)
- `decided`: `at` (when), `left_ms` (how much time was left), `seen_enough` (both cameras and five
  looks, otherwise it was decided in a hurry), `looks` (how many looks it was decided on: the first so
  many entries of the lists), `arrival` (when it was expected at the jets), `fit` (the flight:
  t0, s0, v, z0, vz), `pale` (for each camera how far on the pale side of the line, above 0 is pale)
- `shot`: `valves`, `on` (when the valve was switched), `puff` (seconds), `seen_after` (the looks of
  camera B behind the jets: time, how far ahead of its path, place), `push` (how far the puff moved
  the bean, mm; above 1.2 counts as hit)

### photos/

A photo of every bean that was decided, kept or blown out, 64 x 64 pixels, from each camera that saw
it: `00017A.jpg` is bean 17 from camera A. It is cut from the newest picture before the decision.
`photos/list.jsonl` has one line per photo: `id`, `bean`, `camera`, `at`, `colour`.

### readings.jsonl

Twice a second: `at`, `pico` (pressure in bar, pump on, seconds pumped, puffs that came too late),
`beans_per_second`, `feed` (how hard tray 1 shakes), `lost` (pictures and puffs lost so far, real
machine only), and the counts so far: `good`, `rejected`, `too_late`, `hit`, `miss`.

### bursts/ and bursts.jsonl

Every 30 seconds the last pictures of both cameras, about a fifth of a second, whole and without any
loss (PNG, in the size under `picture_size` in `about.json`). `bursts.jsonl` has one line per picture: `burst`, `camera`, `t`, `file`, and
the `beans` that were found in it, as in `pictures.jsonl`. For work on finding the beans.

### empty_A.png, masked_A.png (and B)

Real machine only: what each camera took for the empty machine when it was switched on (already with
the margin of 14 added), and the parts of the picture that are left out because the LED strips
shine there (black is left out).

### summary.json

Written at the end: how many `pictures`, `beans`, `readings`, `bursts` and `photos` there are,
`missed` (what could not be kept), `stopped` (why collecting stopped early, if it did), `bytes`,
and `outcome`: the same record of the batch that History and the apps get.

### checked.json

What the owner counted by hand (History > "Count by hand"):
`kept`: [beans of the good box that were looked at, pale ones among them],
`out`: [beans of the box for pale beans that were looked at, good ones among them].
This is the only place where the truth about a batch comes from: the machine itself cannot know
whether a bean that it kept was really good.

## The drop test

Settings > Debug > Drop test keeps its last run in `~/.raus/drop_test` (always, whatever "Collect data" says).
A new run replaces it as soon as its first bean has fallen.

- `about.json`: version, `picture_size`, start, and the calibration with the camera settings.
- `001A00.png`: bean 1, camera A, picture 0. About the last fifth of a second of both cameras, so also the empty
  pictures before and after the bean. Whole, without any loss, just as the program gets them.
- `drops.jsonl`: one line per bean: `n`, what the page shows (`A`, `B`, `good`), `how` (what the cameras said about
  themselves), and `pictures`: `camera`, `t`, `file` and the `beans` that were found, as in `bursts.jsonl`.
- `empty_A.png`, `masked_A.png` (and B): as for a batch.

A bean that neither camera noticed is not in there. Nobody has told the machine which beans were pale:
write down in which order they were dropped.
