Particula - Particle Pack Generator (fork, version 1.4-fl)
=====

<div align="center">
    <img width=800 src="ReadmeFiles/TopImage.png" alt="TopImage" title="Image of particle pack">
</div>

## What this fork changes

This repository is a fork of [MosGeo/ParticlePack](https://github.com/MosGeo/ParticlePack)
version 1.3, by Mustafa Al Ibrahim and co-authors, released under the BSD 3-Clause licence (see
`LICENSE` and `NOTICE.md`). This fork is version **1.4-fl**. It is not made or endorsed by the
original author. Report problems with this fork on the fork's issue page,
https://github.com/blackmetalchefs/ParticlePack/issues, not to the original author.

The fork turns Particula into a program you can run from a script, many times, without a window,
and adds Python tools that read its output. The aim is to predict how a powder packs (poured and
tapped packing fraction) from its particle size distribution. The full reference for everything
below is [`docs/FANG_LAB_SPEC.md`](docs/FANG_LAB_SPEC.md); this section is the overview.

### Grains stay in the container

In version 1.3 an ordinary run lost 6 to 9 % of its grains, nearly all of them fine grains that
passed through the floor of the cylinder in a single physics step, and many more when the container
was shaken. In this fork, after every physics step each grain is checked against the container's
inner floor, wall and (closed) lid and put back if it has gone through; the side wall now also gets
the container's friction and bounciness settings, and it continues above the rim so nothing escapes
over the top. Any grain that still ends up outside is logged with the boundary it left through and
counted in `RunInfo.json`.

### Runs settle before saving, and taps and shaking are run from the parameter file

1.3 saved the pack as soon as the last grain was made, while grains were still moving. The fork
waits until the pack has settled (no grain has moved faster than a threshold, on average, over a
hold window) and only then saves. Taps (a tap-density tester: lift, free fall, stop) and a
sideways shake are set in the parameter file and run without anyone pressing a key.

Run order: **deposit, settle, tap** (if `Tap Count` > 0), **shake** (if asked), **settle2** (only
after taps or a shake), **save**. The container is back at its rest position before settle2.

### Command line

```
Particula.exe -batchmode -nographics -logFile run.log -params MyRun.txt -project C:/runs/run1/ -seed 12345
./Particula.x86_64 -batchmode -nographics -logFile run.log -params MyRun.txt -project /home/me/runs/run1/
```

| Option | Meaning |
|---|---|
| `-batchmode -nographics` | Run without a window (Unity options). The run is the same with or without a window. |
| `-logFile <file>` | Where the log goes (Unity option). The tools read the lines starting with `PARTICULA`. |
| `-params <file>` | The parameter file. Without it the program reads `<program name>_Data/Parameters.txt`, as 1.3 did. |
| `-project <folder>` | Replaces `Project Folder Path`. The PSD folder and the save folder are inside it. |
| `-seed <n>` | Replaces `Random Seed`. |

An option given without its value, or followed by another option, is an error (exit code 2).

| Exit code | Meaning |
|---|---|
| 0 | Ran to the end and saved every file the parameters asked for |
| 2 | Problem with the parameter file or the command line (missing file, duplicate or unknown key, a value that does not parse or is out of range, a bed or grain section the file promises but lacks) |
| 3 | Problem with a PSD file (missing, a row that does not parse, a negative proportion, a diameter of 0 or less with a positive proportion, no row with a positive proportion) |
| 4 | Any other error during the run |
| 5 | `Max Run Time` reached before the save finished |

Before any non-zero exit the log has one line `PARTICULA ERROR code=<n> msg="..."` saying what and
where. The program never stays open after an error.

### Parameter files are checked strictly

The file format is the same as in 1.3 (`Key = Value` lines; lines starting with `-` are comments),
but mistakes that 1.3 ignored are now errors (exit code 2):

- a key that appears twice (both line numbers are given), or a key the program does not know;
- a setting with named choices (`Container Type`, `Deposition Type`, `Friction Combine`, ...)
  takes only one of its names, in any letter case; a number or a list of names is refused;
- colours need four numbers, `[R G B A]` from 0 to 255; whole-number settings need a whole number;
- `Grain Count Goal` below 1, a negative proportion, proportions that add up to 0,
  `Estimated Porosity` outside [0, 1) and a negative `Max Run Time` are refused.

Without a window nobody can press a key, so two 1.3 settings change meaning there:
`Save Rock Automatically = False` is an error (nothing would ever be saved), and
`Exit Automatically = False` is treated as `True` (with one log line saying so). With a window both
behave as in 1.3.

Folders are checked before anything is created or deleted (exit code 2 otherwise):

- `Save Folder Name` and `PDF Folder Name` must each be a folder strictly inside the project folder
  (not the project folder itself, not through a symbolic link or junction), and each PSD name a
  file inside the PSD folder. A 1.3 parameter file that saves to an absolute path outside the
  project folder is refused: put the save folder inside the project, or make the project folder
  (`-project`) one that holds it.
- The save folder may not be or hold the PSD folder, the parameter file or the program's own
  folders; with `Override Output Folder = True` they would be emptied.
- A name part that ends in a dot or a space, or holds `~` and a digit (an 8.3 short name), is
  refused in these names and in the project path, on every system, because Windows would open a
  different folder than the one written. On Windows a `:` that is not a drive letter's is refused too.
- The project folder must exist (it is not created) and may not be a drive root or `/`.
- The save folder is created or emptied only after every check has passed, including reading every
  PSD file, so a run that ends with exit code 2 or 3 has changed nothing on disk. A symbolic link or
  junction inside the save folder is never followed or deleted: the run stops with exit code 4
  before deleting anything, naming the link, which you remove by hand.

Also exit code 2 at start: `Deposition Rate Per Sec`, `Time Scale` or `Fixed Delta Time` of 0 or
less; a grain size of 0 or less after `PDF Multiplier` and `PDF Offset`; a Cylinder whose
`Container Scale` x and z differ; a `Grain Count Goal` that rounds to 0 grains; without a window,
`Automatic Deposition = False`; and a test option (`-containmentOff`, `-launchGrain`, `-wallDiag`)
without `-testOptions`.

Note also: 1.3 read `Exact Vertical Creation` and `Disappear At Bottom` the wrong way round
(each key set the other's behaviour); the fork reads each key as named.

### New settings

All are optional; a 1.3 file without them runs with these defaults.

| Key | Default | Meaning |
|---|---|---|
| Random Seed | 0 | 0 picks a seed and logs it; any other value repeats grain sizes, order and spawn points. The Windows and Linux builds give different packs for one seed, alike within the spread between seeds |
| Settle Max Time | 30 | Longest wait for settling, in simulated seconds. 0 saves at once, as 1.3 did |
| Settle Speed Threshold | 0.02 | Settled when no grain has moved faster than this, on average, over one hold window (units per simulated second) |
| Settle Hold Time | 1 | Length of that window, in simulated seconds (above 0) |
| Max Run Time | 0 | Wall-clock limit in seconds; 0 means none. Reaching it before the save is exit code 5 |
| Save Poured State | False | Also save the pack after the first settle, before taps or shaking |
| Tap Count | 0 | Number of taps after the first settle |
| Tap Height | 1.0 | Lift per tap, in simulation units |
| Tap Rate | 0.8 | Taps per simulated second (too fast for the height is exit code 2) |
| Shake After Deposition | False | A sideways shake after the first settle (amplitude: `Shaking Fraction` times the container's inner width) |
| Shake Frequency | 5 | Cycles per simulated second |
| Shake Duration | 0 | Simulated seconds of shaking |
| Lid During Agitation | True | Close the lid while tapping or shaking |

`Deposition Rate Per Sec` is capped at one grain per `Fixed Delta Time` x `Time Scale` of
simulated time, which is the rate 1.3 really reached (20 grains per second with `Fixed Delta Time
= 0.01` and `Time Scale = 5`). The 1.3 keys `Shake Transversely` and `Shake Rotationally` still
shake during deposition, but now around the rest position (in 1.3 the container drifted away), and
they stop when deposition ends.

### Output files (in the save folder)

- `Results.dat`: same columns as 1.3, one grain per line. Positions are now in the container's
  rest frame (1.3 wrote world coordinates, which were off if the pack was saved while the container
  was moved or tilted). `PositionZ` is up; for spheres `ScaleX` is the diameter.
- `Results_poured.dat`: the pack after the first settle, when `Save Poured State = True`.
- `RunInfo.json` (new, written with every save): version, seed, the container's inner size, grains
  requested, saved and lost (by route), whether the pack settled, whether it is **overfilled**
  (grains at rest with their centres above the rim; treat the top of such a pack with care), the
  phases with their simulated times, and the parameters used.
- `MeshData.stl`: unchanged, when `Save Rock File = True`.

### PSD (size distribution) files

As in 1.3, a PSD file is text with one `diameter,proportion` row per line, in
`<project>/<PDF Folder Name>/<name>.txt`. Diameters are in simulation units. With
`Use Volume Proportion = False` a proportion is a share of the number of grains; with `True` it is
a share of volume. New rules: a UTF-8 byte order mark, blank lines and Windows line endings are
accepted; each line is trimmed, and a line starting with `-` is a comment unless a digit or `.`
follows the `-`; a row with proportion exactly 0 is skipped whatever its diameter. A row that does
not parse, a negative proportion, or a diameter of 0 or less with a positive proportion stops the
run with exit code 3, naming the file and line.

### Python tools

`Tools/particula/` holds Python tools that run the program and read its output:

| Module | What it does |
|---|---|
| `params.py` | Read, edit and write parameter files, keeping their layout |
| `runner.py` | Run the program with a time limit and return the exit code, the `PARTICULA` log lines and the output paths |
| `results.py` | Read `Results.dat`, `Results_poured.dat` and `RunInfo.json`; container geometry; notes about overfilled, unsettled or lost grains |
| `density.py` | Packing fraction of a sphere pack: whole pack, height slices, and a core region away from the walls |
| `psd.py` | Build PSD files from sieve-cut weight fractions and measured diameters or laser-diffraction data; compare a saved pack with its PSD |
| `card.py` | Powder cards: read a card, make every automatic choice, write the run folder, run the seeds |
| `importers.py` | Read size data: WingSALD `.dat`/`.csv` and WingSALD II Excel reports, LS 230 tables, CSV/TSV/Excel size tables, sieve analyses, lists of measured diameters |
| `library.py` | A folder of powders, each stored once with its size data, density and shape, used by name in cards |
| `report.py` | The tap-density report of a card run: poured and tapped density, Hausner ratio, spread over seeds, warnings |
| `physical.py` | Physical values (microns, g/cm3, surface energy, Hamaker constant) to simulation units and back |
| `shapes.py` | Grain shapes: settings, shape files, suggestions from SEM outline statistics, true-shape volumes |

They need Python 3.9 or newer, with **numpy** and **pandas**, **openpyxl** for Excel size tables and
**scipy** for Polyhedron grains, shape files and `shape_from` (and **pytest** for the tests). Without
openpyxl or scipy only the feature that needs it stops, with exit code 2 and the package to install:

```
python -m pip install -r Tools/requirements.txt
cd Tools
python -m particula.density ../runs/run1/Output1 --json
python -m particula.psd make cuts.json --unit-um 45 --out PDFs/Mix.txt
python -m particula.psd compare Output1/Results.dat PDFs/Mix.txt --requested 6000
```

Each module's opening comment explains its method and options. The density command prints notes
from `RunInfo.json` (overfilled, not settled, grains lost) above its table and in `--json` output.

Tests, from the repository root:

```
python -m pytest Tools/tests -q                                      # tool tests only, seconds
PARTICULA_EXE=/path/to/Particula.x86_64 python -m pytest Tools/tests  # also runs the program (over 20 minutes)
```

Tests that run the program are skipped unless `PARTICULA_EXE` names a built program. The tests that
open a window are skipped on Linux without a display and wherever `PARTICULA_NO_WINDOW=1` is set.

### Running a powder card

A powder card is a short text file (TOML) naming the powders, their weight percentages and what
to run. The tools build the size files and the parameter file, choose the unit size, container,
grain count and seeds from the size data, run the seeds and write a report. From `Tools/`:

```toml
# mix.toml
title = "Coarse with 30 % fines"
library = "powders"               # folder of powders added with `library add`, inside the card's folder

[[powder]]
name = "coarse-45"
weight_percent = 70

[[powder]]
file = "fines_laser.csv"          # or a size-data file beside the card
density_g_cm3 = 4.43
weight_percent = 30

[run]
mode = "pour+tap"                 # or "pour"
```

```
python -m particula import sample-a.dat                      # show what a size file holds
python -m particula library add sample-a.dat --library powders --name coarse-45 \
    --material "CP-Ti" --density 4.51 --density-source handbook
python -m particula card check mix.toml                      # every automatic choice, in words
python -m particula card run mix.toml --exe /path/to/Particula.x86_64
python -m particula report runs/mix-20261222-101500
```

**Files a card may name.** `file`, `shape_file` and `library` must lie inside the card's folder
or inside the folder given with `--library` (or `PARTICULA_LIBRARY`); a library entry names only
files beside it (`size_file` and `shape_file` are bare file names), and links or junctions are
followed: a link out of these folders is refused like a path. Network (UNC) and device paths
are refused before anything is opened. For a card you wrote yourself, `--allow-outside` on the
command line of `card check` and `card run` lifts this (it is never a card key). Errors and notes
about a file name the file, the line and what was expected. Text taken from a file (a size file,
a powder file, a TOML file, a shape setting) is shown only cut to 40 printable characters, and
numbers as they are; of an `.ocf` file only a `std:` value of up to three digits is shown. A size
file may be at most 20 MB, 200,000 rows and 500 columns (an Excel workbook also at most 100 MB
unpacked, 30 MB per sheet and 2 million cells per sheet, counted before it is opened); a card at most 50,000 grains, 20 seeds,
`parallel` up to 8 and the logical cores, `taps` up to 5,000, and `timeout_minutes` up to 2,880;
the time limit the tool works out for a run (from the grains, taps, time step and rates) must stay
under 2,880 minutes too, or the card names what drives it (give `timeout_minutes` to run with a
shorter limit), and the seeds of a card, batch after batch, may take at most 5,760 minutes in all.
`card check` prints
what each size reader read and assumed (unit, lines and blocks skipped, sheet and columns used, blank
sieve amounts counted as 0).

Exit codes of `python -m particula`: 0 done; 1 a run failed, a seed has no final pack, or `library
check` found problems; 2 bad input (the message names the file, key or line); 3 an unexpected
error in the tool (run again with `--traceback`); 130 stopped with Ctrl+C; 143 `card run` stopped
with SIGTERM (as `timeout`, a job runner or a CI step sends it) and 129 with SIGHUP (a signal
inherited as ignored, as under `nohup`, stays ignored). On Ctrl+C, SIGTERM or SIGHUP `card run`
starts no more seeds, stops the program runs it started (with everything they started) and writes
the report for the seeds that finished; a second stop while it does so is absorbed (the exit code
is the first one's), and a closed terminal does not stop it writing the report. On Windows the runs of `card run` also stop when its
Python process is killed, while `runner.run()` and `card.run_card()` called from your own script
tie only each run (and what it starts) to its own job, so processes your script starts stay yours.

Size files can be Shimadzu WingSALD `.dat` or `.csv` exports, WingSALD II Excel reports, CSV or Excel tables of size
channels (differential or cumulative), sieve analyses and lists of measured diameters (see
`Tools/particula/importers.py`).

**Check the size data as read.** The WingSALD readers were checked on the lab's real exports; the
readers for every other instrument and table were checked on invented files only (the corpus in
`Tools/tests/corpus`). For each powder, `card check`, `choices.txt` and the report print the volume
d10, d50 and d90 as read and the number of channels or particles on one line ("as read: ..."):
compare these three numbers with the instrument's own report before trusting a run. A WingSALD II
Excel table is checked against the Median D of its own sheet and refused when they are more than one
channel apart; a statistics sheet (a mean of several measurements) has none, so its d50 is compared
with the other sheets' Median D values and a d50 outside their range is a warning.

**Plain size files.** Every reader other than the WingSALD ones works out the layout of a file from
its headers and numbers, and says so in a warning. When a file from another instrument is not read
correctly, write it (or let `python -m particula import <file> --to-plain <out.csv>` write it, then
check and fix it by hand) as a plain size file: UTF-8, comma separated, decimal point (scientific
notation such as `4.5e1` is accepted), blank and `#` comment lines allowed above the header, then
exactly one of these five headers and only numbers below it, sizes from 1e-4 to 1e6 um. Channels may
have gaps between them and may come in any order (the order does not change the reading). A file whose first line
that is not blank or a comment is one of the five headers (letter case, spaces and trailing commas
aside) is a plain file and only the strict reader reads it: it is never handed to the guessing
readers (a `--format` or card `format` other than `plain` or `auto` is refused for it), so a file that is not UTF-8, or a header with a trailing comma, is an error naming the line.
Such a file is read with no guessing; any deviation is an error naming the line. `--to-plain` writes
any volume distribution or list of diameters the tools can read (a plain file in the layout it was
read in, a sieve table as sieve cuts, a cumulative with material below its smallest size as a
cumulative, channels given only by their centres as centres) and proves it before keeping it: it
reads the written file back and keeps it only when that gives the same channels and d10/d50/d90;
otherwise nothing is written and the message says why. It never overwrites a file, and it refuses a
number-basis distribution (no plain layout holds one) and `--pan-lower-um` (in a plain sieve file
the pan is the row with lower_um 0; edit that row of the written file instead, knowing that a row
with lower_um above 0 is read as a class whose sizes are known).

```
# channel edges and volume percent (no overlaps; sum 100 within 0.5)
lower_um,upper_um,volume_percent
20,32,15
32,45,50
45,63,35
```
```
# percent by volume below each size (non-decreasing, ends at 100 within 0.5)
size_um,cum_volume_percent_under
20,0
32,15
45,65
63,100
```
```
# one measured particle per line (number basis)
diameter_um
31.5
40.2
44.8
```
```
# sieve cuts by weight (lower 0 for the pan; sum 100 within 0.5)
lower_um,upper_um,weight_percent
0,45,5
45,63,40
63,106,55
```
```
# channel centres and volume percent (rising, at least two, sum 100 within 0.5)
center_um,volume_percent
15,30
30,50
60,20
```
Centres are used as the channel sizes, as for a table whose sizes are centres; where the d10/d50/d90
need channel edges, they are taken halfway between neighbouring centres in log size, the outer ones
half a step out.

Known limits of the size readers (each is a row of the corpus test, so a change shows). Refused
(nothing read; make a plain size file):
- side-by-side column groups of several samples (as Malvern exports them, or two tables with an
  empty column between) are refused, saying a size column repeats; export one sample per file;
- a longer block of numbers with no recognised header beside the size table (a detector table, a
  "Percentile" table) makes the file refused, naming that block's lines;
- a cumulative column whose last cell is blank is used ahead of a differential column beside it,
  and the file is refused as ending below 100 %;
- differential headers such as "Volume % in class below" or "(above background)" are read as
  cumulative and refused; rename the column (for example "Volume %");
- a list of diameters with text columns beside it (an image label or name), a "Total" row above
  it, or a title line or "n/a" inside a one-column list is refused; keep only the diameter column;
- a WingSALD Excel table whose header repeats after 30 rows is refused;
- a table split by a blank line where the sizes are not sorted is refused.

Read, with a warning besides the standing one, but not as a person would read it:
- channels that overlap are read as given (the warning names the first overlap); which share lies
  where in the overlap is not known, and `--to-plain` refuses such a reading;
- a list of diameters with a title line part way down (a second image) is read only to the title;
- a bare "Passing" column holding grams of a sample is read as percent;
- a WingSALD Excel table whose header repeats after 40 or more rows is read only to the repeat,
  the rest placed below the smallest size;
- a table split by a blank line, when its first column is the share or a constant sample number,
  is read only to the blank;
- two samples one below the other with only a text line between them (no second header) are
  merged (the warning says the shares sum to 200 %); one sample per file.

Read with only the standing warning, and wrong (seen in the reviewers' test sets): sizes that are
the upper or lower edge of each channel but are not named so are read as channel centres (the
percentiles move by half a channel; give `--sizes edges --edge-side upper` (or `lower`) to `import`, or write a plain file with the edges); a mean,
standard deviation or sum row with no label under a list of diameters is read as a particle; a
list of diameters with gaps or several columns may be read only in part. This is why every guessed
layout carries the standing warning: compare the d10/d50/d90 as read with the instrument's report.

The run folder holds `choices.txt` (each automatic choice and the
card key that overrides it), the size and parameter files, one folder per seed and
`report.txt`/`report.json`/`seeds.csv`: poured and tapped packing fraction and density in g/cm3,
the Hausner ratio, the spread over seeds and each powder's weight share in the packs per seed. As the
report says, these are comparisons between runs set up the same way, not predictions of a measured
tap density (see "What has been validated" below). Values the report and `choices.txt` state are
read back from the parameter file written, so a `[parameters]` override shows as run, and the
report lists the overrides. Cards model a pour and taps: shake keys in `[parameters]` are refused
unless they turn the shake off. The tap rate is 0.8 a second unless the tap height needs a slower
one (the program needs (1 + pi/2) sqrt(2 h / g) a tap); a `[parameters] "Tap Rate"` the program
would refuse is refused by `card check`. A powder that the program's rounding gives no grains is
refused, and `card check` warns when the pack is too short for the report's core (it then uses the
whole pack) and when `unit_um` puts the coarse diameter outside 0.7 to 1.5 units.

**Grain shape.** Each `[[powder]]` (or library powder, as a default the card can replace) may
carry a shape. `shape = "sphere"` is the default; `"polyhedron"` (angular, for milled or
fractured powder) and `"clump"` (overlapping spheres, for satellites and agglomerates) take their
settings in `shape_settings`, with the names of `docs/FANG_LAB_SPEC.md` 9.3 (Corners, Elongation,
Flatness, Variation, Shapes; Spheres, SizeRatio, Spread, Variation, Shapes; letter case and `_`
do not matter). `shape_file = "grain.csv"` takes the shape from a file instead (rows `x,y,z` for
a polyhedron, `x,y,z,r` for a clump; the tool copies it next to each run). `shape_from = { aspect =
.., circularity = .., solidity = .., outlines = .. }` takes statistics of SEM outlines (medians, or
one value per outline) and lets `shapes.suggest_settings` choose the type and settings; any
`shape_settings` given beside it override single settings. Every grain has the volume of the sphere
of its size, so size data and weight shares need no change. The tool widens the container when a
long grain would not fit twice across it (the program refuses a grain longer than the width). For
shapes made from settings the longest grain is an estimate (the largest of 1000 to 6000 shapes drawn
by the program's rule, plus 5 %, or 10 % for polyhedra of 8 corners or fewer): a rare grain the program draws can still be longer, and that seed
is refused (exit 2); the report says so. With `width_coarse` fixed in the card this is more likely.

**Contact physics.** `[contact]` takes `rolling_resistance`, a cohesion (`cohesion` in simulation
units, `surface_energy_J_m2`, or `hamaker_J`), `cohesion_range` and `max_angular_velocity`. The
program refuses cohesion with Polyhedron grains, so a card with cohesion and a polyhedron powder
fails `card check`: give that powder `shape = "clump"`, or run without cohesion. The program also
refuses cohesion too strong for its time step. Each powder is held to the limit of its grain type:
the cohesion step ratio of its smallest grain may be at most 0.5 for spheres (a Bond number of
about 20 at the default step and range) and 0.05 for clumps (about 2), and 0.005 for every type
when anything has a Bounciness above 0. Every Bond number the tool prints is for a grain on a flat
wall, twice that of an equal pair. Real fines have Bond numbers of hundreds, so the tool first
lowers `Fixed Delta Time` until every powder is at or under 0.9 of its own limit, down to
`time_step_floor` (0.0025 by default: up to 16 times more cohesion for about 4 times the run time),
and then, if that is not enough, caps the cohesion. `choices.txt` and the report name the powder
that sets the step or the cap and its limit, and give the Bond numbers asked and run
(`cohesion_over_limit = "refuse"` stops instead). Sticky clumps reach the cap much earlier than
spheres of the same size: about a tenth of the cohesion at the same step. The tool never changes
`Cohesion Range`.
Rolling resistance acts on Sphere grains only: `card check` names the Polyhedron and Clump powders
that get none, and with no Sphere powder it counts as off. With rolling resistance (on spheres) or
cohesion on the tool raises Max Angular Velocity above the prefabs' 7 rad/s so the finest grain can
roll as fast as a free fall from the top of the container. With cohesion on it also makes the
container taller, for a poured packing of 0.30 instead of 0.55 (`[run] poured_packing`), because
sticky powder pours loose.

**Tapping to a plateau.** `plateau = true` in `[run]` taps until the packing fraction stops rising,
as ASTM B527 and ISO 3953 tap until the volume no longer changes; `taps` is then the most allowed
(200 by default), and `plateau_window` (10) and `plateau_change` (0.002) set the rule. A seed that
hits the tap limit first is reported, and its tapped density is a lower bound.

**Starting-point contact settings.** Contact physics is off by default, because there is no
measured apparent (poured) density to check the poured state against: with it on, the poured
state comes out several points looser, while the tapped state barely moves. Two sets from a
calibration against published packing data are a place to start, no more:

- *Set A, free-flowing atomised powder:* `rolling_resistance = 0.1`, `surface_energy_J_m2 =
  0.0001`, `plateau = true`, `taps = 150`. On monosized and narrow-cut spheres it gives a poured
  core of 57 to 60 % and a Hausner ratio of 1.04 to 1.06, the range two published studies report for
  gas- and plasma-atomised Ti-6Al-4V. It has not been checked against a measured apparent density,
  and it does not bring the tool's tap densities closer to measured ones.
- *Set B, fine cohesive powder:* `rolling_resistance = 0.3`, `surface_energy_J_m2 = 0.00064`,
  `time_step_floor = 0.005`, `taps = 200`. The evidence is weak: the step-ratio cap leaves real
  fines far less sticky than they are, and the set is untested on clumps (where the cap bites
  ten times harder).

With cohesion on, or with more than 3000 grains, the card raises `Settle Max Time` to 60
simulated seconds, since sticky packs creep and large packs missed 30 s in tests. A value in
`[parameters]` wins. Results at different time steps agree only to about one point of packing.

`card check` prints every automatic choice, every warning and a run-time estimate before anything
runs. The estimate counts physics steps (simulated time / `Fixed Delta Time`) and multiplies them by
the measured wall cost of one step for the pack size, with factors for the grain shapes and the
contact physics (rolling resistance on spheres costs the most, about 5 times). It was measured on
one computer with each run on one job worker and can be a factor of 2 off. The batch program has no
frame-rate cap, so `Target Frame Rate` does not change it; a short time step still costs in
proportion. All seeds run at once by default (`[run] parallel`, at most 8): with one job worker per
run, runs at once barely slow each other.

#### Worked examples

The powders are invented. The library folder `lib/` holds one TOML file per powder, for example:

```toml
# lib/atomised-coarse.toml
name = "atomised-coarse"
material = "made-up alloy A"
density_g_cm3 = 4.43
density_source = "handbook"
size_source = "invented example"
date = "2026-01-15"
[size]
lower_um = [45, 53, 63, 75, 90]
upper_um = [53, 63, 75, 90, 106]
percent = [10, 25, 35, 20, 10]
basis = "volume"
```

`atomised-fine` is 15 to 45 um, `milled-angular` 20 to 90 um at 7.9 g/cm3, and `satellited` 45 to
90 um with its shape in the library file:

```toml
shape = "clump"
shape_settings = { Spheres = 4, SizeRatio = 0.3, Spread = 1.05, Variation = 0.3 }
```

**1. A two-powder sphere blend.**

```toml
# blend.toml
title = "Coarse and fine spheres, 70:30 by weight"
library = "lib"

[[powder]]
name = "atomised-coarse"
weight_percent = 70

[[powder]]
name = "atomised-fine"
weight_percent = 30

[run]
mode = "pour+tap"
plateau = true
max_grains = 1500          # a quick first look; leave it out for the default 12000
```

```
python -m particula card check blend.toml
python -m particula card run blend.toml --exe /path/to/Particula.x86_64
```

`card check` says the coarse diameter is the blend's volume D90, 82 um, which becomes one
simulation unit, and that 1500 grains fill a container only 4.5 coarse diameters wide (a warning:
leave `max_grains` out for 8). The cards and library files of these examples are in
`Tools/examples`. With one job worker per run, the three seeds at once and the computer shared with
other runs, they took 2.0 to 2.4 minutes each (`card check` said about 3). The report used the whole
pack (the narrow container leaves no core wide enough), gave a poured fraction of 59.6 % +/- 1.1 and
a tapped one of 61.7 % +/- 0.4, a Hausner ratio of 1.04 +/- 0.02; every seed settled before and
after tapping and reached the plateau (after 31 to 45 taps). Each powder's weight share in the packs
came out within 2.4 wt % of the card's in every seed.

**2. An angular milled powder as polyhedra, from SEM outline statistics.**

```toml
# milled.toml
title = "Milled angular powder as polyhedra from SEM outlines"
library = "lib"

[[powder]]
name = "milled-angular"
weight_percent = 100
shape_from = { aspect = 1.45, circularity = 0.74, solidity = 0.95, outlines = 250 }
shape_settings = { Variation = 0.3 }      # overrides the suggested Variation

[run]
mode = "pour+tap"
plateau = true
max_grains = 1500
```

No `rolling_resistance` here: it acts on Sphere grains only, so on polyhedra it would do nothing
(`card check` says so when it is given). `card check` shows the suggestion (solidity 0.95 is convex, so a Polyhedron: Corners = 8,
Elongation = 1.5), the statistics it came from and the warning that the map from outlines to 3D
shapes is rough. 1500 grains allow a container 6.6 coarse diameters wide, more than twice the
longest grain (about 3.0 units, an estimate from 6000 drawn shapes), so no widening is needed. With
one job worker per run, the three seeds at once and other runs sharing the computer, the seeds took
4.2 to 4.6 minutes each (`card check` said about 4.5). Every seed settled and reached the plateau
(after 57 to 64 taps); the report (core) gave poured 59.5 % +/- 0.7, tapped 64.4 % +/- 0.6 (whole
pack 49.2 % and 55.8 %), Hausner ratio 1.08 +/- 0.01. The packing fractions are from the
polyhedra's true volumes (`Shapes.json`). The largest outer radius the program drew was 1.18 to 1.40
per seed, against the tool's estimate of 1.51.

**3. A small demonstration: a sticky powder with satellites as clumps, beside spheres.**

```toml
# satellites_small.toml
title = "Satellited powder with atomised spheres, sticky (small demonstration)"
library = "lib"

[[powder]]
name = "satellited"              # a clump in the library file
weight_percent = 70

[[powder]]
name = "atomised-coarse"         # spheres: rolling resistance acts on these
weight_percent = 30

[run]
mode = "pour+tap"
plateau = true
taps = 60                        # a short demonstration: the plateau may not come this soon
max_grains = 400

[contact]
surface_energy_J_m2 = 0.0005     # an effective value for rough grains, far below the smooth-sphere one
rolling_resistance = 0.1
```

This card is kept small (390 grains, a narrow 45 to 106 um blend, at most 60 taps) so it
finishes in minutes; it shows the steps, not a tap density to quote. `card check` shows the
ladder, powder by powder. The 49 um grains of both powders have a cohesion step ratio of 1.06 at the
default step. For the atomised spheres (limit 0.5) a step of 0.0065 would do, but the satellited
clumps are held to 0.05, so `Fixed Delta Time` goes down to the floor, 0.0025 (about 4 times the run
time), and even there the clumps need the cohesion capped, at 67.5 % of the value asked. Bond number
(grain on a flat wall) asked -> run: 43 -> 29 for the finest class, 11 -> 7.3 for the coarsest;
every size is still sticky, only less so. `choices.txt` names the satellited powder as the one that
sets both the step and the cap. It also warns that rolling resistance reaches only the atomised
spheres, makes the container taller for a loose sticky pour (packing 0.30), and raises Max Angular
Velocity to 67 rad/s. The container is 5.5 coarse diameters wide and 20 units tall. `card check`
estimates about 13 minutes a seed; with one job worker per run, 3 seeds at once and other runs
sharing the computer, the seeds took 5.9 to 6.0 minutes. The report used the whole pack (the
narrow container leaves no core wide enough): poured 44.1 % +/- 1.0, tapped 48.9 % +/- 0.5,
Hausner ratio 1.11 +/- 0.01. Every seed hit the 60-tap limit before the
plateau, so the report marks the tapped values as lower bounds. The program's cohesion step ratio
was 0.0449 of its limit 0.05, as planned, and the largest clump it drew had an outer radius of 0.81
to 0.82 against the tool's estimate of 0.88. These numbers are the output of the cards in
`Tools/examples` on one Windows build; another computer or build gives somewhat different values.

A fine sticky powder (for example 10 % of 15 to 45 um fines) needs the time-step floor 0.0025 and a
capped cohesion, and many more taps: on an earlier build (before one job worker per run) a 1500-grain
card of spheres was still densifying after 26 taps. Read the estimate of `card check` first; at the
floor step every simulated second costs 4 times as many physics steps.

### Building

Open `Source/` in Unity **2020.3.48f1**, or build from the command line with the script in
`Source/Assets/Editor/BuildScript.cs`:

```
Unity -batchmode -quit -projectPath Source -executeMethod BuildScript.BuildWindows -buildOut out/win
Unity -batchmode -quit -projectPath Source -executeMethod BuildScript.BuildLinux -buildOut out/linux
```

The script builds the scene `Assets/Scenes/Main3D.unity` with the Mono scripting backend (no C++
toolchain needed) into `Particula.exe` (Windows, 64-bit) or `Particula.x86_64` (Linux, 64-bit). The
Linux build needs Unity's "Linux Build Support (Mono)" module. Nothing has to be switched on in the
editor: the built program reads `-params`, or `<program name>_Data/Parameters.txt` without it.

### What has been validated, and what has not

The test suite checks that grains are not lost (also under taps and shaking, and when fired at the
walls), that packs settle before they are saved, that the same seed repeats the grain sizes and
their order, that a run with a window agrees with the same run without one, and that the parameter and PSD rules and exit codes work as described. It does
not show that the packing fractions are right as absolute tap densities. Packing fractions from
these runs depend strongly on the container's width compared with the grains and on the number of
grains, and the tap motion is a simplified model of a tap-density tester. In the one comparison done
so far, tapped fractions from narrow, fines-cut whole-pack runs read low by roughly 5 to 15
percentage points against measured tap density, and no contact setting closed the gap. Treat the
values as comparisons between runs set up the same way, not as predictions of a measured value.

---

The rest of this page is the original description of Particula, corrected where it no longer
holds for this fork.

The software simulates the formation of three-dimensional packings of spherical and non-spherical (regular and irregular) particles with prescribed size distributions. An efficient approach to create multiple realizations of non-spherical irregularly shaped particles using coherent noise modification of the spherical particle surface is introduced. The simulator generates loose and dense granular packings by shaking. Complex depositional styles (fining upward, coarsening upward, random) are possible. Furthermore, multiple beds can be simulated to produce geologically realistic grading.


<div align="center">
    <img width=800 src="ReadmeFiles/Grading.png" alt="Grading" title="Image of grading particle pack">
</div>

## Download and run
This fork has no download of its own on the original project's release page: the
[Release 1.3](https://github.com/MosGeo/ParticlePack/releases/tag/v1.3) there is the original
program, without the changes above. Get this fork's program from the fork's
[releases page](https://github.com/blackmetalchefs/ParticlePack/releases) when one is published
there, or build it (see Building above).

## How does it work
Discrete element method is used to pour generated particles into a container. Shaking can be applied to produce denser packs.

<div align="center">
    <img width=800 src="ReadmeFiles/Process.png" alt="Process" title="Particle Generation Process">
</div>

## Requirements

The fork builds for Windows and Linux (64-bit). To build from source, [Unity](https://unity.com/) version 2020.3.48f1 is required. Hardware requirements depend on the desired number of particles in the packings generated. A typical laptop specification would be suitable for 5000-10000 particles.

## Getting started

The program uses a parameter file to define the simulation parameters; `Getting Started.txt` lists them, and `Source/Assets/Parameters_01_HelloWorld.txt` to `Parameters_06_Complex.txt` are examples. The source code can also be run inside the Unity editor, where the same parameters can be changed. The original project's [Wiki Page](https://github.com/MosGeo/ParticlePack/wiki) describes version 1.3; where it differs from this page, this page describes the fork.

## Post processing
To create a binary image from the output, Matlab code is provided in the "Post Processing" folder. The mesh folder is also saved as an output so it can be directly used as an input for FEM solvers or be processed for 3D printing. For packing fractions of sphere packs, see the Python tools above.

<div align="center">
    <img width=500 src="ReadmeFiles/BinaryImage.png" alt="BinaryImage" title="Binary image of a particle pack">
</div>

## Feedback

For this fork, open an issue on the fork's issue page: https://github.com/blackmetalchefs/ParticlePack/issues. Questions about the original Particula 1.3 belong on the original project's page, https://github.com/MosGeo/ParticlePack.

## Referencing

If you use Particula, cite the original paper:

Al Ibrahim, M. A., Kerimov, A., Mukerji, T., and Mavko, G., 2019, Particula: A simulator tool for computational rock physics of granular media: Geophysics, v. 84, no. 3, p. F85–F95. [Link](https://library.seg.org/doi/abs/10.1190/geo2018-0481.1)

## Published research studies using Particula

Kerimov, A., Mavko, G., Mukerji, T., Dvorkin, J., and Al Ibrahim, M. A., 2018, The Influence of Convex Particles' Irregular Shape and Varying Size on Porosity, Permeability, and Elastic Bulk Modulus of Granular Porous Media: Insights From Numerical Simulations: JGR Solid Earth, v. 123, no. 12, p. 10,563-10,582. [Link](https://agupubs.onlinelibrary.wiley.com/doi/full/10.1029/2018JB016031)

Al Ibrahim, M. A., Kerimov, A., Mukerji, T., and Mavko, G., 2018, Digital rocks with irregularly shaped grains: A simulator tool for computational rock physics: SEG Technical Program Expanded Abstracts 2018. [Link](https://library.seg.org/doi/abs/10.1190/segam2018-2993373.1)

Kerimov, A., Mavko, G., Mukerji, T., and Al Ibrahim, M. A., 2018, Mechanical trapping of particles in granular media: Physical Review E, v. 97, no. 2, 19 p. [Link](https://journals.aps.org/pre/abstract/10.1103/PhysRevE.97.022907)

## Acknowledgments (from the original authors)

We would like to thank the Stanford Rock Physics & Borehole Geophysics Project, Stanford Center for Reservoir Forecasting, and Saudi Aramco for their support and valuables discussions. We would also like to thank the Dean of School of Earth, Energy, and Environmental Sciences at Stanford University, Prof. Steve Graham, for funding.

<div align="center">
    <img width=1000 src="ReadmeFiles/PolyExample2.png" alt="Example of Grain Pack" title="Polydesperse Realistic Example">
</div>
