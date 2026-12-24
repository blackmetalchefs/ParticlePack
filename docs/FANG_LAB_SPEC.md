# Fang lab changes to Particula: the contract

This file is the interface between the Unity program (`Source/`) and the Python tools
(`Tools/particula/`). Code on either side is written against this file. Change the file first,
then the code.

Upstream: MosGeo/ParticlePack v1.3 (BSD-3). Lab branch: `fang-lab`. The lab build is version
`1.4-fl`.

## 1. Command line

```
Particula.exe -batchmode -nographics -logFile <log> [-params <file>] [-project <folder>] [-seed <n>]
```

- `-params <file>`: parameter file to read. Without it the program reads
  `<exe>_Data/Parameters.txt` as 1.3 does.
- `-project <folder>`: overrides `Project Folder Path`. The PSD folder and the save folder are
  inside it.
- `-seed <n>`: overrides `Random Seed`.
- An option given without its value, or followed by another option, is exit 2.
- `-project` works with or without a trailing path separator.
- Nothing is read or written beside the project folder. `Save Folder Name` and `PDF Folder Name`
  must each resolve, as full paths after `.` and `..`, to a folder strictly inside the project
  folder and not through a symbolic link or junction; each PSD name must resolve to a file inside
  the PSD folder; the save folder may not be or contain the PSD folder or the parameter file.
  Anything else is exit 2 before anything is created or deleted.
- A name part, other than `.` and `..`, that ends in a dot or a space or holds `~` and a digit is
  exit 2 on every system, and so on Windows is a `:` that does not follow a drive letter (Windows
  resolves such names to a different folder than the one written). The save folder may not be or
  hold the project folder, the PSD folder, the parameter file or the program's own folders,
  compared as paths and by what they open on disk. The project folder must exist and may not be a
  drive root or `/`.
- The build ships `<exe>_Data/Parameters.txt` (the Hello World example, which saves by itself) and
  a `PDFs` folder next to the program, so it runs when started without options;
  `Project Folder Path = ./` is the working directory.
- The program must behave the same with and without `-batchmode -nographics`.

## 2. Exit codes

| Code | Meaning |
|---|---|
| 0 | Ran to the end and saved every file the parameters asked for. When every grain disappeared at the bottom (`Disappear At Bottom`) the run is still exit 0, with one log line saying so: Results.dat holds the header only, MeshData.stl is not written, the fractions are null (section 5) |
| 2 | Parameter file or command-line problem: file missing, duplicate key, unknown key, value that does not parse or is out of range (`Grain Count Goal` below 1, a negative proportion, proportions that sum to 0, `Estimated Porosity` outside [0, 1), a negative `Max Run Time`), a bed or grain section that `Number of Beds` / `Number of Grains` promises but the file lacks |
| 3 | PSD file problem: file missing, a row that does not parse, a diameter of 0 or less with a positive proportion, a negative proportion, no row with a positive proportion |
| 4 | Any other error during the run. The save folder is created or emptied only after every check has passed (parameters, start-up checks and every PSD file) and before any grain is made; a folder that cannot be used, or that holds a symbolic link or junction, is exit 4 at once with nothing deleted. A run ending in exit 2 or 3 changes nothing on disk |
| 5 | `Max Run Time` reached before the save finished (reached after a complete save is exit 0); the clock is also read before each Polyhedron or Clump shape is built, so a slow library is stopped too |

The program never stays open after an error. Before a non-zero exit it logs one line
`PARTICULA ERROR code=<n> msg="<what and where>"`.

Also exit 2: `Deposition Rate Per Sec`, `Time Scale` or `Fixed Delta Time` of 0 or less; a grain
size of 0 or less after `PDF Multiplier` and `PDF Offset`; a Cylinder whose `Container Scale` x and
z differ (an elliptical container: use a round cylinder or a Box); a `Grain Count Goal` that rounds
to 0 grains; a grain group's `Scale` with an axis of 0 or less, or a `Density` of 0 or less (any
type); a Realistic or DeformedCube `Parameters` string that is not right (section 9.3), checked at
start for every group (a group at `Proportion` 0 makes no grains, and its Scale, Density and
Realistic or DeformedCube Parameters are not checked); and, without a window, `Automatic Deposition = False`. Section 9.1 names the
contact refusals (Cohesion with a Polyhedron group, with a Realistic or DeformedCube group resized
by radius, or above the step-ratio limit; Rolling Resistance or Cohesion with a cemented bed and
tapping or shaking), section 9.3 the shape-file refusals.

Without a window (`-batchmode`) nobody can press a key or watch the frames, so three settings
change meaning there: `Save Rock Automatically = False` is exit 2 (nothing would be saved),
`Exit Automatically = False` is treated as True, and `Target Frame Rate` is not applied (no
frame-rate cap and no vSync, so the run goes as fast as the machine allows), each with one log line
saying so. With a window the first two behave as in 1.3, and `Target Frame Rate` is now applied:
the file's value, with vSync off. (1.3 set the cap before it read the file and left vSync on, which
makes the engine ignore the cap: a window ran at the screen's refresh rate and a batch run at 30,
whatever the file said.)

Without a window every rendered frame advances the clock by exactly `Fixed Delta Time` x `Time Scale`
of simulated time (`Time Scale` physics steps on average), whatever the wall time the frame took, as
a capped frame always did. Two rules still count frames, so this keeps their results the same on a
loaded and an idle machine: a lost grain is confirmed over 3 frames, and a grain below y = -20 is
removed once per frame. With a window a frame advances at most that much, and less when the frame
took less wall time than `Fixed Delta Time`.

Without a window the program also limits the engine's job worker threads to 1 (the player starts
one per logical core, and several runs at once then fight over the cores), with one log line saying
so; the Unity player option `-job-worker-count <n>` on the command line sets another count, and then
the program leaves it. The count does not change results. With a window the player's default stays.
Threads the player made before the program's limit keep running, so the option at start-up is
faster still (about a fifth in one measurement); `particula.runner.run` passes
`-job-worker-count 1` by default (`workers=`).

## 3. Log lines

Every line the tools read starts with `PARTICULA ` and is one line of `key=value` pairs
(values with spaces are double-quoted). Other log output is free-form.

```
PARTICULA START version=1.4-fl seed=<n> params="<path>"
PARTICULA PHASE name=<deposit|settle|tap|shake|settle2|save> t=<simulated seconds>
PARTICULA LOST name=<grain name> d=<diameter> x=<x> y=<y> z=<z> exit=<wall|floor|top|unknown> phase=<phase>
PARTICULA SAVED state=<poured|final> grains=<n> requested=<n> lost=<n> [disappeared=<n>] [settled=<true|false>] folder="<path>"
PARTICULA ERROR code=<n> msg="<text>"
PARTICULA DONE code=0
```

`settled` is on the poured SAVED line only: the first settle's verdict. `disappeared` is there only
when a grain group has `Disappear At Bottom = True`: the grains hidden at the bottom, which are not
saved (section 5); `lost` does not count them. A `msg` value never holds a control character
or a line break: each character below a space, U+007F to U+009F, U+2028 and U+2029 is written as a
space, so a binary shape file named in an error stays on one line (also for Python's `splitlines`).
`x y z` in LOST lines are in the container's rest frame, as Results.dat positions are (z is up):
the point where the grain's centre left the space grains can occupy, carried back with the
container to its rest pose. A lost grain is removed from the pack and is never written to
Results.dat. Just before every save, any grain whose centre is outside the space grains can occupy
(below the floor, or outside the inner wall or its continuation above the rim, taken along the
container's own axis) is counted as lost with its route.

## 4. Parameter file

Format as in 1.3: `Key = Value` lines, lines starting with `-` are comments. A UTF-8 byte order
mark at the start of the file is accepted. Rules that are new:

- A key that appears twice is an error (exit 2) naming both line numbers.
- A key the program does not know is an error (exit 2).
- Lines are split on newline only; a carriage return before it is dropped.
- A setting with named choices (`Container Type`, `Friction Combine`, ...) accepts only one of the
  names; a number or a comma list is exit 2.
- Every new key below is optional. A file without them runs with the defaults.

### Run Parameters (new section)

| Key | Type | Default | Meaning |
|---|---|---|---|
| Random Seed | integer | 0 | 0 picks a seed (not from the clock, so runs started together differ) and logs it; any other value makes grain sizes, order and spawn points repeat. Without a window the same build, files and seed give the same saved files; the Windows and Linux builds do not give the same pack for one seed (200 spheres, one seed: packing fractions 0.498 and 0.496, inside the spread between seeds) |
| Settle Max Time | number | 30 | Simulated seconds to wait after the last grain (or after agitation) at most. 0 gives the 1.3 behaviour: save at once |
| Settle Speed Threshold | number | 0.02 | Settled when, over one `Settle Hold Time`, no grain has moved further than this threshold times the hold time (so it is a mean speed, in units per simulated second; a grain that only jitters in place does not block settling) |
| Settle Hold Time | number | 1 | Length of the window, in simulated seconds, over which movement is judged. Must be greater than 0 |
| Max Run Time | number | 0 | Wall-clock seconds; 0 means no cap. Reaching it is exit 5 |
| Save Poured State | boolean | False | Also save the pack after the first settle, before any agitation |

### Agitation Parameters (new section)

| Key | Type | Default | Meaning |
|---|---|---|---|
| Tap Count | integer | 0 | Vertical taps after the first settle |
| Tap Height | number | 1.0 | Lift per tap, in simulation units (about one coarse-grain diameter). The container is lifted, falls freely from this height and stops dead at its rest height |
| Tap Rate | number | 0.8 | Taps per simulated second. A tap is a lift of at least pi / 2 times the fall time sqrt(2 x height / g), the fall, and then a rest for whatever time the period leaves; the shortest period, (1 + pi / 2) x the fall time, leaves no rest. A rate faster than that is exit 2 when taps are asked for; a rate near it leaves the pack little time to come to rest before it is measured (section 9.2) |
| Shake After Deposition | boolean | False | Sideways shake after the first settle: a sine along x with amplitude `Shaking Fraction` times the container's inner width |
| Shake Frequency | number | 5 | Cycles per simulated second of that sine. `Fixed Delta Time` above 1 / (8 x frequency) is exit 2 when a shake is asked for |
| Shake Duration | number | 0 | Simulated seconds of sideways shake |
| Lid During Agitation | boolean | True | Close the lid while tapping or shaking |

The 1.3 keys `Shake Transversely` and `Shake Rotationally` still shake from the first grain on,
with two changes: the random offset is measured from the rest position (in 1.3 it accumulated and
the container drifted away), and the shake stops when deposition ends, the container returns to
rest and the pack settles before the save.

`Deposition Rate Per Sec` is capped at one grain per `Fixed Delta Time` x `Time Scale` of simulated
time (20 per second with the lab's values), which is the rate 1.3 really used. A higher request
is logged and the cap applies.

Run order: deposit, settle, tap (if `Tap Count` > 0), shake (if asked), settle2 (only after
agitation), save. The container is back at its rest position and rotation before settle2.

## 5. Output files (in the save folder)

- `Results.dat`: same format as 1.3. Positions are in the container's rest frame, so a pack saved
  while the container is displaced or tilted still sits inside the container RunInfo.json
  describes (1.3 wrote world coordinates). Space-separated, one header line, columns
  `Name PositionX PositionY PositionZ RotationEu1 RotationEu2 RotationEu3 ScaleX ScaleY ScaleZ Mass Density Volume SurfaceArea`.
  PositionZ is up. For spheres ScaleX is the diameter. Grain names are `B<bed>-G<group>-I<index>`.
- `Results_poured.dat`: same format, written when `Save Poured State = True`.
- `MeshData.stl`: unchanged, written when `Save Rock File = True`.
- Which grains are saved: every grain in the container or falling into it, including the grains of
  a bed hidden by `Disappear After Deposition` (they keep their place). A grain hidden by
  `Disappear At Bottom` has left the pack: it is in none of these files and not in `saved_grains`,
  and RunInfo.json then has `disappeared_grains` (only when a group has the key on). The program's
  packing fractions (section 9.2) count exactly the grains Results.dat holds. (Before this change the
  hidden grains were saved where they disappeared, piled through each other on the floor, and
  counted in the fraction, which could exceed 1.) When every grain has disappeared, Results.dat holds
  the header only, MeshData.stl is not written, `poured_fraction` and `final_fraction` are null, the
  height and fraction of TapCurve.csv rows are `nan`, and one log line says so.
- `TapCurve.csv` writes `nan` for a height or fraction that could not be measured (no grains), as
  RunInfo.json writes null.
- `RunInfo.json` (new, always written with a save):

```json
{
  "version": "1.4-fl",
  "seed": 12345,
  "container": {"type": "Cylinder", "inner_diameter": 2.5, "height": 10.0, "floor_z": 0.0},
  "grain_count_goal": 6000,
  "requested_grains": 6000,
  "saved_grains": 6000,
  "lost_grains": 0,
  "lost": {"wall": 0, "floor": 0, "top": 0, "unknown": 0},
  "overfilled": false,
  "phases": [{"name": "deposit", "t_start": 0.0, "t_end": 61.2}],
  "settled": true,
  "poured_settled": true,
  "test_options": [],
  "parameters": {"Grain Count Goal": "6000"}
}
```

For a Box container `container` holds `"type": "Box"`, `"size": [x, y, z]` and `floor_z`.
A Cylinder also carries `"inner_diameters": [x, y]`, two equal numbers (an elliptical cylinder is
refused at start). The file never holds NaN or Infinity: a value that cannot be computed is `null`.
`grain_count_goal` is the parameter; `requested_grains` is the number of grains after each bed's
and group's share is rounded to whole grains (a log line says so when they differ).
`test_options` lists each test option in force with its value (for example
`["-containmentOff", "-wallDiag 0.5"]`); it is `[]` in a normal run.
`inner_diameter`, `height` and `floor_z` are in simulation units and describe the space grains
can occupy. `lost` counts lost grains by the boundary they left through. `overfilled` is true when a
grain at rest has its centre above the rim: the pack is kept (the wall continues above the rim)
and the lid stays open, so treat the top of such a pack with care. `settled` is the verdict of the
last settle phase; `poured_settled` (always written) is true when the first settle, the poured
state, met the speed rule before `Settle Max Time`.

## 5a. Containment

Version 1.3 lost 6 to 9 % of the grains of an ordinary run, nearly all of them fine grains passing
through the cylinder's floor in one physics step, and far more with shaking. The lab build keeps
every grain in: after each physics step each grain is tested against the container's exact inner
surfaces (floor, wall, closed lid) in the container's own frame; a grain found inside a surface is
put back on it and given one contact impulse with the container's bounciness and friction. The
physics engine's own contacts still carry a resting pack, so the correction acts only on grains the
engine failed to stop. The side wall now receives the `Container ... Friction` and `Bounciness`
settings (in 1.3 only the floor did), and the wall continues above the rim so nothing leaves over
the top. A non-sphere grain is treated as a sphere that lies inside it.

Below the rim the floor, wall and lid move with the container and pass on its velocity. Above the
rim the wall's continuation only holds grains in: in a step where the container turns it gives
them no velocity, so a tilting container cannot throw grains up. A bed hidden by
`Disappear After Deposition` keeps its place in the container, as a cemented bed does.

Test options, refused with exit 2 unless `-testOptions` is also given: `-containmentOff` (the
unfixed behaviour, so the lost-grain log can be tested on real exits), `-launchGrain vx,vy,vz,h`
(fire grains at a surface), `-wallDiag <seconds>` (log kinetic energy and correction counts) and
`-frameCost` (one `FRAMECOST` log line at the end: frames, physics steps and the wall time of a
frame by part; it only reads the clock, so results are the same with and without it).

## 6. Units

The program works in simulation units. Converting microns to units and back is done by the
Python tools (`unit_um`: the size of one unit in microns), not by the program.

## 7. PSD files

As in 1.3: text, one `diameter,proportion` row per line, in `<project>/<PDF Folder Name>/<name>.txt`.
New: a UTF-8 byte order mark, blank lines and Windows line endings are accepted. A row with
proportion exactly 0 is legal whatever its diameter and is dropped on reading (the files shipped
with 1.3 pad their tables with such rows). Exit 3, with the file name and line number, for a row
that does not parse, a row with a negative proportion, and a row with a diameter of 0 or less and a
positive proportion. Each line is trimmed first. A line starting with `-` is a comment unless a
digit or `.` follows the `-`; then it is a row under the same rules. With
`Use Volume Proportion = True` the proportions are converted to number shares using the diameters
as written in the file; then `PDF Multiplier` multiplies and `PDF Offset` is added.

## 8. Python tools (`Tools/particula/`)

| Module | Holds |
|---|---|
| `params.py` | Read, edit and write parameter files; find duplicate keys |
| `runner.py` | Run the program with a time limit and one job worker thread (`workers`); parse `PARTICULA` log lines; return exit code, events and output paths. Before a run it deletes run.log from the work folder and Results.dat, Results_poured.dat, RunInfo.json, Shapes.json and TapCurve.csv from the save folder; it stops each run with everything the run started (a Windows job object, a Linux process group) at the time limit, when asked to stop, and on Windows when the Python process of `python -m particula card run` dies (only the command line puts its own process in a kill-on-close session job; library calls use the per-run job alone); `saved` is true only for exit 0 with Results.dat present; `poured_saved` reports Results_poured.dat. Before writing or deleting anything it resolves the save folder, the PSD folder and the PSD files and raises ValueError unless each is strictly inside the work folder |
| `results.py` | Read Results.dat and RunInfo.json; container geometry (from RunInfo, or inferred for 1.3 output). Loading a pack adds notes for `overfilled`, `settled: false`, lost grains, and for a poured pack; a null container field in RunInfo.json is an error naming the field |
| `density.py` | Packing fraction: whole pack, height slices, core region away from the walls |
| `psd.py` | Build PSD files from sieve-cut weight fractions and measured diameters; unit conversion |

Tests are in `Tools/tests/` and run with `python -m pytest Tools/tests`. Tests that need a built
program read its path from the environment variable `PARTICULA_EXE` and are skipped without it.
Tests that open a window are skipped when `PARTICULA_NO_WINDOW=1`, or on Linux without `DISPLAY` or
`WAYLAND_DISPLAY`. `Tools/requirements.txt` lists the Python requirements.
No lab measurement data goes in this repository: tests use made-up data.

## 9. Tap-density physics, powder cards, irregular grains

### 9.1 Contact Parameters (new section of the parameter file)

Version 1.3's physics has sliding friction and bounciness only. Real powder pours looser than
that model does, because grains also resist rolling and fine grains stick to each other. Every key
is optional, and with all of them at their defaults a run is computed exactly as without them.

| Key | Type | Default | Meaning |
|---|---|---|---|
| Rolling Resistance | number | 0 | Coefficient of rolling resistance: a torque opposing rolling, of size coefficient x reduced radius x normal force. Must not be negative |
| Cohesion | number | 0 | Attraction between two touching grains: pull-off force divided by their reduced radius R1 R2 / (R1 + R2), in simulation force per simulation length (grain against a flat wall: reduced radius = R). Must not be negative |
| Cohesion Range | number | 0.02 | Gap between two grain surfaces, in simulation units, over which the attraction falls linearly to zero. Must be above 0 |
| Max Angular Velocity | number | 7 | The fastest a grain may spin, in rad per simulated second (the grain prefabs' value). A fine grain rolling freely needs more: a grain of diameter d rolling at speed v spins at 2 v / d. Must be above 0 |

Because weight grows with size cubed and the attraction with size, the same `Cohesion` makes fine
grains sticky and leaves coarse grains free-flowing: the ratio of the two (the Bond number) is what
the value sets. The Python tools convert a physical value to simulation units (section 9.4).

Rolling resistance acts on Sphere grains of uniform scale only (a `Scale` with three equal axes, of
any size; such a grain collides as an exact sphere): their contacts with each other,
with the walls and with cemented grains. Other grain types and stretched spheres get none (their
shape already resists rolling; a Clump is not a Sphere grain though its parts are spheres, and a
Sphere touching a Clump or Polyhedron gets none on that contact), and a start-up line names each
such group. A contact whose rolling
speed at the surface is below 0.001 units/s gets no rolling impulse, and grains the engine has put
to sleep are not woken; `Sleep Threshold` does not switch rolling resistance off. Cohesion acts on
every grain type but Polyhedron, grain to grain and grain to floor, wall and closed lid. A Clump is
pulled at its member spheres (the closest pair of members, the force at their closest points, so an
off-centre pull turns it); the other types at the sphere of equal volume about their centre.
Cohesion above 0 with a Polyhedron group is refused (exit 2, before the save folder is touched):
cohesion between polyhedra is not supported, because a pull at the closest points of two hulls
gained energy at every step ratio tried; use Clump grains for cohesive angular grains.

Also refused at start (exit 2, before the save folder is touched):
- Cohesion above 0 with a Realistic or DeformedCube group whose `ResizeType` is `ByRadiusIn` or
  `ByRadiusOut`: such a grain's volume is known only once it is made, so its step ratio cannot be
  held to the limit (with `ByVolume` the grain is resized to the sphere of its PSD diameter, and
  the ratio uses that volume, pi/6 d^3 times the Scale product).
- Rolling Resistance or Cohesion above 0 with a bed that has `Cement After Deposition = True` and
  grains after it (the last bed never cements), together with any tapping or shaking (`Tap Count`
  above 0, `Shake After Deposition` with a `Shake Duration` above 0, `Shake Transversely` or
  `Shake Rotationally`) that moves the container: a cemented bed is moved with the container by its
  pose while the contact physics takes it as not moving, so rolling resistance and cohesion against
  it would act on the wrong relative motion. Not refused: a cemented bed that also has
  `Disappear After Deposition = True` (hidden, it has no contacts), and shaking with `Shaking
  Fraction` (for `Shake Rotationally`, `Shaking Rotation Fraction`) 0 and no taps. Refused even where
  it would do no harm: a cemented bed of Polyhedron or Clump grains, which get no rolling resistance.

Cohesion is applied once per physics step, so it has a stability limit. The cohesion step ratio is
(C R* / m) dt^2 / Cohesion Range for an equal pair of the smallest grain of each group (R* = R / 2
with R the equal-volume radius, m the grain's mass, dt `Fixed Delta Time`); at the default time
step and range it is about the pair's Bond number / 20. Each group is held to the limit of its grain
type: 0.05 for Clump grains, 0.5 for the other types, and 0.005 for every type when the container
or any grain group that makes grains has a Bounciness above 0 (a group whose share rounds to 0
grains does not count). Each limit's basis, measured:
- 0.5 (spheres, and the types pulled as a sphere of equal volume): the largest ratio at which
  300-grain sphere packs settled in 5 of 5 runs (at 0.75 1 of 3 did not); a pair at rest within
  the range keeps its energy up to 10. This limit is that ratio itself, not half of it; the other
  types were not measured separately.
- 0.05 (Clump): half of 0.1, the largest ratio at which 120-grain Clump packs settled in 5 of 5
  runs and no Clump pair at rest within the range gained more than the well depth
  C R* x Cohesion Range / 2 (a Clump pair turns as it is pulled: 0.72 of the well depth at 0.1, 1.31
  at 0.25).
- 0.005 (any Bounciness above 0): half of 0.01, from which the widest gaps of a bouncing pair grow
  (a pair at bounciness 0.8 flies apart from 0.02).

A group above its limit is refused with exit 2 before the save folder is touched, and the message
names the group, its limit, and the highest Cohesion, the largest Fixed Delta Time and the smallest
Cohesion Range that pass. A group with no grains (share 0) is not counted. RunInfo.json holds the
binding group's ratio as `cohesion_step_ratio` and that group's limit as `cohesion_step_limit` (both
null when Cohesion is 0), and the start-up log line names the same group; the binding group is the
one with the largest ratio / limit, so in every run that is accepted the ratio is at most the limit.

### 9.2 Tapping to a plateau (additions to Agitation Parameters)

| Key | Type | Default | Meaning |
|---|---|---|---|
| Tap Until Plateau | boolean | False | Keep tapping until the packing fraction stops rising; `Tap Count` is then the most taps allowed |
| Tap Plateau Change | number | 0.002 | The plateau is reached when the mean packing fraction of the last `Tap Plateau Window` taps exceeds the mean of the window before it by less than this fraction of that earlier mean. Must not be negative |
| Tap Plateau Window | integer | 10 | Number of taps in each of the two windows. At least 1 |

With `Tap Until Plateau = True`, after tap n >= 2 W (W = `Tap Plateau Window`) the run compares the
mean fraction of taps n-W+1..n with the mean of taps n-2W+1..n-W (tap 0, the poured pack, is in
neither) and stops tapping when the later mean exceeds the earlier one by less than
`Tap Plateau Change` x the earlier mean. A pack that has stopped rising or is falling has therefore
reached the plateau. `Tap Count` < 1 or 2 W > `Tap Count` is refused (exit 2).

Whenever `Tap Count` is above 0 the program measures the pack after the first settle (tap 0) and
after every tap, when the container is back at rest, logs
`PARTICULA TAP n=<taps so far> height=<pack height> fraction=<packing fraction>` each time and
rewrites `TapCurve.csv` (columns `tap,height,fraction`, row 0 the poured pack) in the save folder
after every tap, so a run stopped while tapping keeps the curve so far. Each tap's row is measured at
the end of its tap period, after the rest the period leaves (section 4, `Tap Rate`): with a period
near the shortest the pack is measured about when the container lands, before it has come to rest,
and the rows read low (measured at `Tap Height` 1 and `Tap Rate` 0.86, near the shortest period of
1.16 s, rate 0.862: 0.003 to 0.006 low, 0.006 to 0.015 low after 15 taps; at the template's 1 and 0.8 within
0.002; `final_fraction`, measured after settle2, is not affected). RunInfo.json gains
`poured_fraction`, `final_fraction` (null when not measured), `taps_done` and `tap_plateau_reached`.
The fractions are whole-container values computed by the program from grain volumes and the pack
height by the definition of `density.surface_height` and `density.whole_pack`, over exactly the
grains Results.dat holds (a grain hidden by `Disappear At Bottom` is in neither, section 5). How they compare
with the tools, by grain type (measured on packs of 150 grains of d = 1, 14 high in a cylinder 6
wide):
- Sphere of uniform scale (three equal axes): the same measurement; they agree within 0.002 (here to 1e-6).
- Polyhedron and Clump: both measure the true shapes; they agree within 0.0005 (here to 1e-6).
- Realistic and DeformedCube: the program takes the sphere of the grain's true volume (Results.dat
  `Volume`) about its centre, the tools the sphere of diameter (ScaleX ScaleY ScaleZ)^(1/3); these
  grains' meshes have that sphere's volume (a Realistic grain with `ResizeType = ByVolume`, the
  template's; ByRadiusIn and ByRadiusOut give other volumes, and then the program's fraction is
  the true one), so they agree within about 0.001 (here 0.0007 and
  0.0011; the tools also cut a sphere where it pokes through the wall, the program does not).
- Cube: a cube of edge d has volume d^3, 6 / pi times the tools' sphere of diameter d, so the tools'
  fraction is low by that factor and the program's is the true one (here 0.407 against 0.215).
- Stretched Sphere (Scale not uniform): both take the sphere of the ellipsoid's volume; the tools
  also cut it at the wall (here the program is 0.0013 higher at Scale 1 1 1.5). Its Results.dat
  `Volume` is the mesh's, 2.2 % less than the ellipsoid.

The Python tools remain the reference for packing fractions, except for Cube grains.

### 9.3 Grain types

`Bed x Grain y Type` accepts `Sphere`, `Realistic` (a sphere deformed by noise, convex), `Cube`,
`DeformedCube`, `Polyhedron` (an angular convex grain, for fractured or milled powder) and `Clump`
(several overlapping spheres moving as one grain, for satellites, agglomerates and dented shapes).
Shape settings go in `Bed x Grain y Parameters` as `Name = value` pairs separated by commas; an
unknown setting is exit 2.

| Type | Setting | Range (default) | Meaning |
|---|---|---|---|
| Polyhedron | Corners | 4 to 129 (20) | Points spread on a sphere; the grain is their convex hull. Fewer corners give a more angular grain |
| Polyhedron | Elongation | 1 to 10 (1) | Longest axis / middle axis |
| Polyhedron | Flatness | 1 to 10 (1) | Middle axis / shortest axis |
| Clump | Spheres | 1 to 64 (2) | Spheres in the clump: one core sphere and the rest satellites spread around it |
| Clump | SizeRatio | 0.05 to 1 (1) | Satellite radius / core radius |
| Clump | Spread | 0 to 2, below 1 + SizeRatio (1) | Distance of each satellite's centre from the core's, in core radii |
| both | Variation | 0 to 1 (0) | How much the shapes of one group differ from each other |
| both | Shapes | 1 to 200 (50 polyhedra, 20 clumps) | Number of different shapes made for the group; each grain takes one at random |
| both | File | path inside the project | Shapes from files instead of settings (`;` separates several): rows `x,y,z` (a polyhedron is the hull of the points; at most 255 faces) or `x,y,z,r` (a clump's spheres, every sphere overlapping the rest). The first line is a header only if none of its fields is a number. `File` excludes every other setting and may not lie in the save folder |

Sphere, Realistic, Polyhedron and Clump grains have the volume of a sphere of their PSD diameter;
Cube takes the PSD diameter as its edge length. A DeformedCube is reshaped by noise and resized as a
Realistic grain is, so with `ResizeType = ByVolume` it has the volume of the sphere of its PSD
diameter too (measured: pi/6 at d = 1); `Use Volume Proportion` and `Modify Scale Automatically`
still count it as a cube of edge d (d^3), 6 / pi too much. Results.dat's `Volume` is the true
volume of what the engine collides (a Sphere is an exact sphere, not the drawn mesh, which is 2.2 %
smaller), including the grain's Scale vector, and `Mass` = density x `Volume`. A Clump takes only a
uniform Scale; a Polyhedron may be stretched.

`Scale` and `Density`, for every type: each Scale axis and the Density must be above 0 (exit 2). A
Sphere whose Scale has three equal axes (of any size) is round: it collides as an exact sphere of
diameter d x the axis, has that sphere's volume and gets rolling resistance; any other Scale gives
a stretched Sphere, which collides with its mesh scaled by each axis. Each Sphere group gets the
collider of its own Scale and its own friction and bounciness, also when groups of one run differ
(before, every Sphere group took the collider setting of the last group built, and a stretched
Sphere got its friction and bounciness on the unused sphere collider, so they had no effect). With
`Use Volume Proportion = True` and for `Modify Scale Automatically`, a group's volume per grain is
the PSD's volume times the product of its Scale axes, the volume its grains have. Axes count as equal
when they differ by at most 1e-6 of the largest (as for a Clump, and as `results.sphere_diameters`
does). A group at `Proportion` 0 makes no grains: its Scale and Density are not checked.

Realistic and DeformedCube `Parameters`: `Amplitude`, `Frequency`, `Lacunarity`, `OctaveCount` and
`Persistence` (a number or `[low high]`), and `ResizeType` (`ByVolume`, `ByRadiusIn` or
`ByRadiusOut`) are required, `Seed` (a whole number) is optional. Names are written as here. An
unknown, missing, blank or repeated setting, or a value that does not read, is exit 2 naming the
group, checked at start for every group of every bed with a `Proportion` above 0, before the save
folder is touched. The check
draws no random numbers, so a run it passes is unchanged.

Shape files (`File = ...`): at most 200 files per group. A row with an empty field (two commas or
semicolons with nothing but spaces between them, or one at the start or end of the row; repeated
spaces or tabs are one separator) is exit 2 naming the file and
line; before, `1,,2,3` was read as the point (1, 2, 3). A Windows device name (`CON`, `PRN`, `AUX`,
`NUL`, `COM0` to `COM9`, `LPT0` to `LPT9`, in any case and with any extension) is refused as a file
name on every system, and a file that cannot be read is exit 2. A polyhedron's `inner_radius` (in
Shapes.json; it keeps the grain off the walls) skips hull faces whose doubled area is below
1e-4 x their longest edge squared, or below 1e-12 x the outer radius squared, such as the slivers
the hull of coplanar or near-duplicate points gives, whose normals are noise (a cube with a grid of
points on each face gave -0.02 to -0.56 where 0.403 is right).

Building a group's shapes can take minutes (a clump of 64 spheres takes about 0.6 s); `Max Run Time`
is checked before each shape, and a library still being built when it runs out is exit 5.

Spawn points of Polyhedron and Clump grains: as for the other types, a point is drawn 2 to 5 units
above the rim and kept when no grain is within the grain's search radius; after 500 tries the band
widens, up to 4 x 5 + 2 x the search width. From try 501 the band is also measured from the top of
the pack: the highest point of any grain counted as on it (cemented, or older than 0.5 s and slower
than 2 units/s, which in a narrow column can be a falling grain slowed by another; its outer radius
x its largest Scale axis for a Polyhedron or Clump). The band then starts one search radius above that
top, when that is higher than 2 above the rim, and reaches the widened height above it, so a grain is
not made inside the pack (before, the band stayed at the rim, and a pack about 20 above it filled it:
grains were made inside other grains, without a log line). A container too short for its grains
therefore ends with exit 0, the pack standing above the rim (`overfilled: true`). If no free point is
found in 1,001 tries the last point is used; only falling grains can be near it (a narrow container
rained on fast: they move apart as they fall). The first such grain is logged, and each save logs how
many there were so far. (A safety net, which the rules above leave no way to reach: a last point
inside the pack would end the run with exit 4.) Other grain types are spawned as in 1.3.

At start, for every Polyhedron and Clump group, the longest grain (2 x the largest outer radius x
the largest PSD diameter x the largest Scale axis) must not exceed the container's inner width (the
narrower one for a box), else exit 2. Above half the width a warning is logged. Shapes made from
settings are bounded: each Variation draw is clamped to 2 standard deviations, and a polyhedron
whose hull is below 0.05 of the volume of the ellipsoid its points were spread on is drawn again,
so its outer radius at unit size is at most 2 x 2.5^(1/3) x Elongation^(2/3) x Flatness^(1/3) for
the elongation and flatness drawn. The `SHAPES` start-up line of each group gives
`outer_radius_max`, its longest shape at unit size.

When a pack has Polyhedron or Clump grains the save folder holds `Shapes.json` (version 1): each
shape at unit size (volume pi/6) in the grain's own frame with Unity axes and its centroid at the
origin (`vertices` and `faces`, or `spheres`), and each grain's shape id. A grain point is
position + R (scale * p) with scale = (ScaleX, ScaleZ, ScaleY) and R = Unity's
Euler(RotationEu1, RotationEu3, RotationEu2) (turned about z, then x, then y); swapping y and z then
gives Results.dat axes. The Python tools read it for the true shapes (`shapes.py`), and
`results.load_pack` refuses a pack whose RunInfo names such a group when the file is missing.

### 9.4 Python tools

| Module | Holds |
|---|---|
| `card.py` | A powder card: one text file naming the powders, their weight shares, the material density and what to run. Builds the PSD and parameter files, runs the seeds, returns the results. `python -m particula` exits 130 when stopped with Ctrl+C; `card run` stopped with SIGTERM exits 143 and with SIGHUP (where it exists) 129, after doing what Ctrl+C does: no more seeds started, the runs it started stopped with everything they started, the report written for the seeds that finished. Later stop signals are absorbed until every run is dead and the report is written (the exit code is the first signal's); a signal inherited as ignored (nohup) stays ignored; output to a closed terminal is dropped without changing the exit code. Only the command-line `card run` installs those signal handlers (for SIGINT too; and puts back the previous ones); `card.run_card()` and `runner.run()` from a script install none. A Linux `card run` killed outright (SIGKILL) leaves its runs going until their time limit |
| `importers.py` | Read size data as instruments and people produce it: laser-diffraction exports, sieve weights, lists of measured diameters |
| `library.py` | A folder of powders, each stored once with its size data and density, used by name in cards |
| `report.py` | The tap-density report of a card: poured and tapped density in g/cm3 and as fractions, Hausner ratio, the tap curve, spread over seeds, and warnings |
| `physical.py` | Convert physical values (microns, kg/m3, a Hamaker constant or surface energy) to simulation units and back |

A powder card is a TOML file: `title`, `library`, one `[[powder]]` table per powder (`name` from
the library or `file`, `weight_percent`, `density_g_cm3`, `label`, import options, and the grain
shape: `shape` = `sphere`, `polyhedron` or `clump` with `shape_settings` (the settings of 9.3), or
`shape_file`, or `shape_from` image measurements: aspect ratio, circularity, solidity), `[run]` (`mode` = `pour` or `pour+tap`, and
the overrides `seeds`, `taps`, `tap_height_coarse`, `plateau`, `plateau_window`, `plateau_change`,
`friction`, `unit_um`, `width_coarse`, `height_coarse`, `poured_packing`, `grains`, `max_grains`,
`max_fines_cut_percent`, `parallel`, `timeout_minutes`), `[contact]` (`rolling_resistance`;
`cohesion`, or `surface_energy_J_m2` with `adhesion_model`, or `hamaker_J` with `separation_nm`;
`cohesion_range`, `max_angular_velocity`, `time_step_floor`, `cohesion_over_limit`), and
`[parameters]` (parameter-file keys; `Grain <setting>` applies to every grain group). An unknown
key is an error naming the nearest valid key; weights must sum to 100 within 0.5.

Automatic choices, each written to `choices.txt` with the key that overrides it: the coarse
diameter is the blend's volume-weighted D90; one simulation unit is that diameter; the cylinder is
8 coarse diameters wide and the pack 6 tall; the grain count fills that volume at a packing of
0.6; when that exceeds `max_grains` (12000) the container is narrowed to no less than 5 coarse
diameters, then the finest sizes are cut (up to 5 % of the volume), then the container is narrowed
to no less than 3, and below that the card is refused; a container at least twice as wide as the
longest Polyhedron or Clump grain; 3 seeds (5 when fewer than 50 grains are coarser than the volume
D50), all run at once (at most 8); 50 taps of one coarse diameter, or with `plateau = true` tapping
to the plateau of 9.2 with at most 200; friction 0.5. Cutting fines changes the blend, so the
report prints the weight split actually run beside the card's.

Contact settings in a card: rolling resistance acts on sphere powders only, and the card says so
when a powder has another shape. A card refuses cohesion with a Polyhedron powder (give it
`shape = "clump"` or run without cohesion). Each group's cohesion step-ratio target is 0.9 x the
limit of its grain type (9.1). Above it the tool lowers `Fixed Delta Time`, no lower than
`time_step_floor` (0.0025), holding the rain rate of the default step, and then caps the cohesion
until every group passes (`cohesion_over_limit = "refuse"` refuses instead); it names the binding
group, writes down the Bond numbers asked and run, and its planned ratio and limit are that
group's, as RunInfo.json reports them. With cohesion on the container is made taller for a looser
pour. `Settle Max Time` is 60 with cohesion on or with more than 3000 grains (sticky packs creep and
large packs settle slowly after tapping). Contact physics is off unless the card asks for it.

The run-time estimate counts physics steps (simulated time / `Fixed Delta Time`) x a measured wall
cost per step for the pack size, with factors for grain shape and contact physics (one job worker
per run, no frame-rate cap). The time limit of a run is the longest of 10 minutes + 1 s per grain,
4 x the estimate, 2 x the estimate with every tap allowed, and 1.5 x the estimate with every tap
allowed and every settle phase lasting `Settle Max Time`. An estimate above 2 hours per seed is a
warning that names what drives it.

A run folder holds `card.toml`, `choices.txt` and `choices.json`, `blend.csv`, `PDFs/`,
`shapes/` (when a powder takes its shape from a file), `Parameters.txt`, one `seed_<n>/` folder per
seed (each with its own `shapes/`), and `report.txt`, `report.json` and `seeds.csv`.

Files a card names: `file`, `shape_file` and `library` must resolve (links followed) inside the
card's folder or inside the folder given with `--library` (or `PARTICULA_LIBRARY`); a library
entry's `size_file` and `shape_file` must be bare file names beside the entry, and the entry, its
size file, the `.ocf` beside it and its shape file must resolve (links and junctions followed)
inside the library folder. UNC paths
(`\\server\share`, `//server/share`) and device paths (`\\.\`, `\\?\`, Windows device
names such as NUL) are refused before any file-system call. The command-line switch
`--allow-outside` of `card check` and `card run` (never a card key) lifts the containment, UNC
paths included. An error about a file that does not parse names the file, the line and what was
expected; text taken from a file is shown only cut to 40 printable characters, numbers as they
are, and of an `.ocf` only a `std:` value of up to three digits. Limits: a card may ask at most 50000 grains, 20 seeds,
`parallel` up to 8 and the logical cores, `taps` up to 5000 (TAPS_MAX), and `timeout_minutes` up to
2880, which also caps the time limit the tool computes when `timeout_minutes` is not given (the
refusal names the keys that drive it), and the batches of seeds times the time limit per run at most
5760 minutes for a card (CARD_TIME_MAX_MINUTES, checked again by `card run` with a `--parallel`
given there); a size file at most
20 MB, 200000 rows and 500 columns, and an Excel workbook at most 100 MB unpacked, 30 MB per sheet part and 2 million cells per sheet
(counted from the file before it is opened). A WingSALD export with more than 5 % below its
smallest size is read with a warning (its range is the instrument's); any other table with more
than 5 % below its smallest size is refused as cut. A card refuses shake keys in `[parameters]` (a card models a
pour and taps; only values that turn the shake off pass), a Tap Rate too fast for the tap height
(when not given it is min(0.8, 0.98 x the fastest the program allows)), and a powder that the
program's rounding gives no grains. For each powder `card check`, `choices.txt` and the report give the volume d10/d50/d90 of the size
data as read and its number of channels or particles (`as_read` in choices.json); the percentiles are interpolated on the cumulative curve in log size, and one that falls in material placed below the smallest size is shown as `d10 < 30 (not known)`. A plain size file (one of five exact headers, README "Plain size files") is read with no guessing (format `plain`); every other reader except WingSALD's adds a standing warning that the layout was worked out, and `python -m particula import <file> --to-plain <out.csv>` writes what was read as a plain file. Values the card and the report state are read back from the
parameter file, so `[parameters]` overrides show as run, and the report lists them.
`seeds.csv` and the report's seed table carry `disappeared_grains` from RunInfo.json (grains hidden
by Disappear At Bottom, 0 when the key is absent, empty without a RunInfo.json); such grains are
accounted for, not lost, also in `psd compare` (`--disappeared`, else read from the RunInfo.json
beside the results file, which counts the final pack only: for Results_poured.dat the count is not
known, and compare reports the missing grains as lost or hidden; it never reports a negative loss).
The report uses ONE measure for every seed and for both the poured and the tapped state: the core
region when it exists without a warning in all of them, otherwise the whole pack, and names it.
Density in g/cm3 is that packing fraction times the volume-weighted density of the grains in the
pack. The spread is a sample standard deviation over seeds.

`physical.py`: a physical cohesion C (pull-off force per reduced radius, N/m) becomes
C / L^2 in simulation units, with L the unit size in metres, which keeps every grain's Bond number.
