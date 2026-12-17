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
- An option given without its value is exit 2.
- `-project` works with or without a trailing path separator. Every path inside the project is
  joined to it, so nothing is ever read or written beside the project folder.
- The program must behave the same with and without `-batchmode -nographics`.

## 2. Exit codes

| Code | Meaning |
|---|---|
| 0 | Ran to the end and saved every file the parameters asked for |
| 2 | Parameter file or command-line problem: file missing, duplicate key, unknown key, value that does not parse or is out of range (`Grain Count Goal` below 1, a negative proportion, proportions that sum to 0, `Estimated Porosity` outside [0, 1), a negative `Max Run Time`), a bed or grain section that `Number of Beds` / `Number of Grains` promises but the file lacks |
| 3 | PSD file problem: file missing, a row that does not parse, a diameter of 0 or less with a positive proportion, a negative proportion, no row with a positive proportion |
| 4 | Any other error during the run |
| 5 | `Max Run Time` reached before the save finished (reached after a complete save is exit 0) |

The program never stays open after an error. Before a non-zero exit it logs one line
`PARTICULA ERROR code=<n> msg="<what and where>"`.

Without a window (`-batchmode`) nobody can press a key, so two 1.3 settings change meaning there:
`Save Rock Automatically = False` is exit 2 (nothing would be saved), and
`Exit Automatically = False` is treated as True, with one log line saying so. With a window both
behave as in 1.3.

## 3. Log lines

Every line the tools read starts with `PARTICULA ` and is one line of `key=value` pairs
(values with spaces are double-quoted). Other log output is free-form.

```
PARTICULA START version=1.4-fl seed=<n> params="<path>"
PARTICULA PHASE name=<deposit|settle|tap|shake|settle2|save> t=<simulated seconds>
PARTICULA LOST name=<grain name> d=<diameter> x=<x> y=<y> z=<z> exit=<wall|floor|top|unknown> phase=<phase>
PARTICULA SAVED state=<poured|final> grains=<n> requested=<n> lost=<n> folder="<path>"
PARTICULA ERROR code=<n> msg="<text>"
PARTICULA DONE code=0
```

`x y z` in LOST lines use the Results.dat convention (z is up). A lost grain is removed from the
pack and is never written to Results.dat. Just before every save, any grain whose centre is
outside the space grains can occupy (below the floor, outside the inner wall, or resting on top of
the wall) is counted as lost with its route.

## 4. Parameter file

Format as in 1.3: `Key = Value` lines, lines starting with `-` are comments. A UTF-8 byte order
mark at the start of the file is accepted. Rules that are new:

- A key that appears twice is an error (exit 2) naming both line numbers.
- A key the program does not know is an error (exit 2).
- A setting with named choices (`Container Type`, `Friction Combine`, ...) accepts only one of the
  names; a number or a comma list is exit 2.
- Every new key below is optional. A file without them runs with the defaults.

### Run Parameters (new section)

| Key | Type | Default | Meaning |
|---|---|---|---|
| Random Seed | integer | 0 | 0 picks a seed (not from the clock, so runs started together differ) and logs it; any other value makes grain sizes, order and spawn points repeat |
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
| Tap Rate | number | 0.8 | Taps per simulated second. A tap needs the lift, the fall time sqrt(2 x height / g) and a rest, so a rate too fast for the height is exit 2 |
| Shake After Deposition | boolean | False | Sideways shake after the first settle: a sine along x with amplitude `Shaking Fraction` times the container's inner width |
| Shake Frequency | number | 5 | Cycles per simulated second of that sine. `Fixed Delta Time` above 1 / (8 x frequency) is exit 2 |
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
- `RunInfo.json` (new, always written with a save):

```json
{
  "version": "1.4-fl",
  "seed": 12345,
  "container": {"type": "Cylinder", "inner_diameter": 2.5, "height": 10.0, "floor_z": 0.0},
  "requested_grains": 6000,
  "saved_grains": 6000,
  "lost_grains": 0,
  "lost": {"wall": 0, "floor": 0, "top": 0, "unknown": 0},
  "overfilled": false,
  "phases": [{"name": "deposit", "t_start": 0.0, "t_end": 61.2}],
  "settled": true,
  "parameters": {"Grain Count Goal": "6000"}
}
```

For a Box container `container` holds `"type": "Box"`, `"size": [x, y, z]` and `floor_z`.
A Cylinder also carries `"inner_diameters": [x, y]`; when the two differ (an elliptical container)
`inner_diameter` is `null`. The file never holds NaN or Infinity: a value that cannot be computed
is `null`.
`inner_diameter`, `height` and `floor_z` are in simulation units and describe the space grains
can occupy. `lost` counts lost grains by the boundary they left through. `overfilled` is true when a
grain at rest has its centre above the rim: the pack is kept (the wall continues above the rim)
and the lid stays open, so treat the top of such a pack with care.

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

Test options, refused with exit 2 unless `-testOptions` is also given: `-containmentOff` (the
unfixed behaviour, so the lost-grain log can be tested on real exits), `-launchGrain vx,vy,vz,h`
(fire grains at a surface) and `-wallDiag <seconds>` (log kinetic energy and correction counts).

## 6. Units

The program works in simulation units. Converting microns to units and back is done by the
Python tools (`unit_um`: the size of one unit in microns), not by the program.

## 7. PSD files

As in 1.3: text, one `diameter,proportion` row per line, in `<project>/<PDF Folder Name>/<name>.txt`.
New: a UTF-8 byte order mark, blank lines and Windows line endings are accepted. A row with
proportion exactly 0 is legal whatever its diameter and is dropped on reading (the files shipped
with 1.3 pad their tables with such rows). Exit 3, with the file name and line number, for a row
that does not parse, a row with a negative proportion, and a row with a diameter of 0 or less and a
positive proportion. A line starting with `-` is a comment unless a digit or `.` follows the `-`;
then it is a row under the same rules.

## 8. Python tools (`Tools/particula/`)

| Module | Holds |
|---|---|
| `params.py` | Read, edit and write parameter files; find duplicate keys |
| `runner.py` | Run the program with a time limit; parse `PARTICULA` log lines; return exit code, events and output paths |
| `results.py` | Read Results.dat and RunInfo.json; container geometry (from RunInfo, or inferred for 1.3 output) |
| `density.py` | Packing fraction: whole pack, height slices, core region away from the walls |
| `psd.py` | Build PSD files from sieve-cut weight fractions and measured diameters; unit conversion |

Tests are in `Tools/tests/` and run with `python -m pytest Tools/tests`. Tests that need a built
program read its path from the environment variable `PARTICULA_EXE` and are skipped without it.
No lab measurement data goes in this repository: tests use made-up data.
