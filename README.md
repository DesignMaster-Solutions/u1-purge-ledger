# U1 Purge Ledger

**Community voting is open until 3 January 2027, 23:59 UTC.** If this tool is useful to you, you can vote for it (card #44126) in the [Hardware Sponsorship gallery](https://app.easypromosapp.com/gallery/3056330/428320). One ballot per person, 3 different projects, email confirmation required.

[![ci](https://github.com/DesignMaster-Solutions/u1-purge-ledger/actions/workflows/ci.yml/badge.svg)](https://github.com/DesignMaster-Solutions/u1-purge-ledger/actions/workflows/ci.yml) `tests/test_ledger.py` on every push, Python 3.10/3.12/3.13

What each colour change really costs on a Snapmaker U1, read from the sliced G-code. No printer needed.

```
python3 purge_ledger.py plate_1.gcode          # table
python3 purge_ledger.py plate_1.gcode --json   # same numbers for scripts
```

Web: https://designmaster-solutions.github.io/u1-purge-ledger/ runs the same `purge_ledger.py` in the browser (Python via Pyodide, nothing is uploaded): drop the `.gcode` or `.gcode.gz`, or press the sample button to see the coaster from `docs/evidence`. Release zip of the CLI: https://github.com/DesignMaster-Solutions/u1-purge-ledger/releases.

Snapmaker Orca marks the prime tower (`; WIPE_TOWER_START/END`), each tool change (`; CP TOOLCHANGE START/END`)
and the tower upkeep on layers without a change (`; CP EMPTY GRID START/END`). The ledger sums the E words
between those markers, converts them with the filament diameter and density written in the file header, and
reports:

- per tool change: layer height, pair (`T2>T1`), filament extruded in the tower (mm3 and g) and what the slicer
  was asked for (the larger of `prime_volume` and the incoming filament's `filament_minimal_purge_on_wipe_tower`,
  which is 15 mm3 in the U1 profiles; plus the `flush_volumes_matrix` entry when `purge_in_prime_tower = 1`).
  When the filament floor is higher, the report says the tower will not shrink until that value is lowered
  (a G-code with `prime_tower_ignore_filament_minimal_purge = 1`, the checkbox proposed in Snapmaker/OrcaSlicer#1254,
  uses `prime_volume` alone);
- the tower upkeep on layers with no change (the *sparse layers*), which `wipe_tower_no_sparse_layers = 1`
  removes;
- the share of the whole print that goes to the tower and the tower footprint on the plate.

## What the first real file says

Sample: a 2-colour fidget sliced in Snapmaker Orca 2.4.1 (the file from the
[U1 Dry Run](https://github.com/DesignMaster-Solutions/u1-dryrun) sample), 18 tool changes, 23.94 g.

```
tool changes: 18   tower: 2.27 g of 23.94 g (9.5% of the filament goes to the tower)  [slicer trailer: 23.94 g]
     z  change  tower mm3      g  slicer prime mm3
  4.25   T2>T1       47.9   0.06                45
  4.45   T1>T2       47.9   0.06                45
  ...
  7.65   T1>T2       47.9   0.06                45
by pair, heaviest first:
  T2>T1 x9 = 431.4 mm3 = 0.54 g
  T1>T2 x9 = 431.4 mm3 = 0.54 g
tower walls on the 18 layers with a change: 144.4 mm3 = 0.18 g
sparse layers (20 tower layers with no change): 794.8 mm3 = 1.0 g  [wipe_tower_no_sparse_layers = 0]
  20 of them before the first change (1.0 g, tower built before a second colour is used), 0 between changes
tower footprint: X 8.1..45.9  Y 130.1..167.3  (38 x 37 mm)
```

Two things the slicer's own summary does not show:

1. **On the U1 the tower is a prime tower, not a purge tower.** Each toolhead has its own nozzle, so the
   profile ships with `purge_in_prime_tower = 0` and the 4x4 flush matrix (127 to 487 mm3 per pair in this
   file) is never extruded. Every change costs about 48 mm3, which is the 45 mm3 prime the profile asks for;
   the tower walls of that layer are another 8 mm3 (144 mm3 over the 18 layers).
   Settings copied from single-nozzle multi-material printers (big flush multipliers, wide towers) buy nothing here.
2. **Almost half of the tower is printed on layers with no change.** 1.0 g of the 2.27 g tower is upkeep on the 20
   layers where no tool change happens (the first 4 mm of this print, before the second colour starts).
   `wipe_tower_no_sparse_layers = 1` drops exactly that; the 0.18 g of tower walls on the layers that do change
   stay. The price is that the nozzle goes down beside a part that is already tall, and a U1 owner reported a crash
   with it: see [the risk](#what-that-setting-costs-the-nozzle-goes-down-beside-the-part) before you flip it.

**The opposite case, from a file a U1 owner printed.** @Mr.Borispol's own G-code of the 4-colour Bunny
(`Bunny (1)_PLA_22h38m.gcode`, Snapmaker Orca 2.4.1, 31 Oct 2026, posted in forum topic 43745/12) gives:

```
tool changes: 186   tower: 20.52 g of 417.27 g (4.9% of the filament goes to the tower)  [slicer trailer: 417.27 g]
tower walls on the 180 layers with a change: 3859.1 mm3 = 5.09 g
sparse layers (35 tower layers with no change): 1075.9 mm3 = 1.42 g  [wipe_tower_no_sparse_layers = 0]
  0 of them before the first change (0.0 g, tower built before a second colour is used), 35 between changes
changes that put more in the tower than they print on the part before the next change: 5 of 186
```

Here every sparse layer sits between two changes, so `wipe_tower_no_sparse_layers = 1` would not trim the bottom
of the tower: it would leave gaps inside it, and the head has to come back down to the lower tower top at the
next change. The split tells you which of the two kinds of saving a file offers before you change the setting.
Full output: `docs/evidence/bunny-owner-orca-2.4.1-ledger.txt`.

The ledger's total is checked against the slicer's own trailer (`; total filament used [g]`), printed on the first
line: 23.94 g against 23.94 g here. Until 2026-11-08 the ledger counted the refill after every retraction as
extrusion, which put the tower at 3.04 g of 29.69 g and each change at about 79 mm3; the per-head retraction
tracking in `purge_ledger.py` fixed that, and the numbers above are the corrected ones.

**What those 20 layers cost in time, measured on the real firmware.** `without_sparse_layers.py` writes a copy of
the file with the tower removed on the no-change layers (the same cut the setting makes, applied after slicing,
for measuring only). Both files through the [U1 Dry Run](https://github.com/DesignMaster-Solutions/u1-dryrun) on
firmware 2.1.0:

| file | moves | motion time (no heating) |
|---|---|---|
| as sliced | 121,206 | 2226 s |
| without the sparse-layer tower | 112,581 | 2102 s |

124 s (5.6% of the motion time) and 1.0 g for 20 layers of tower nobody needs. The travel to the tower on those
layers is left in the measuring copy, so the real saving is slightly larger. The one scar the Dry Run reports in
this file (the final tool change, Orca 2.4.1) is unchanged by this: it is on the last layer, which has a change.

## Re-sliced in the real slicer: a model where the setting has nothing to remove

The two-colour sign from the Dry Run examples (`ring.stl` + `inlay.stl`, 15 layers, 97.55 g) sliced twice in
Snapmaker Orca 2.4.1 on Linux, with `wipe_tower_no_sparse_layers` at 0 and at 1
([docs/evidence/sign](docs/evidence/sign)):

| | tower | sparse layers | moves (Dry Run 2.1.0) | motion time |
|---|---|---|---|---|
| `= 0` | 1.48 g of 97.55 g (1.5%) | 0 layers, 0.0 g | 34,410 | 7120 s |
| `= 1` | 1.48 g of 97.55 g (1.5%) | 0 layers, 0.0 g | 34,410 | 7126 s |

Both colours are present from the first layer, so every one of the 15 layers has a change and there is no sparse
layer to drop: the two files differ only in where the `M73` progress lines sit. The ledger says that from the
first file alone (`sparse layers (0 tower layers with no change)`), which is the point: it tells you whether the
setting will buy anything on your model before you slice twice. On the fidget above it buys 1.0 g and 124 s.

## Changes that cost more than they print

Each row in `--json` now carries `printed_mm3`: the filament the incoming head puts on the part before the next
tool change. When that is less than what the change put in the tower, the report lists it:

```
changes that put more in the tower than they print on the part before the next change: 1 of 1
  z 0.4 T0>T1: tower 9.6 mm3, part 0.7 mm3
```

This is the case in Snapmaker/OrcaSlicer#1214: a head primed on the tower (about 43 mm of filament) to print
0.48 mm of support interface. The two real files in `docs/evidence` have none (the smallest is the coaster at
z 6.05, 47.9 mm3 in the tower against 79.2 mm3 on the part), so the line stays out of their reports. The
ledger does not say how to avoid the change; it shows which ones to look at in the preview.

## Checks

`python3 tests/test_ledger.py` runs a synthetic file with one change where every number is known by hand
(a retraction and its refill are not filament, and a refill is only paid back by the head that retracted; the
end-of-print block is not a change; tower walls on a change layer are not sparse layers; `purge_in_prime_tower`
switches the configured column; `without_sparse_layers.py` removes only the no-change layers). The real files
above are the second check: their numbers are reproduced by the command and the totals match the slicer's trailer.

The same test covers what people actually drop in (added 2026-11-10 after running every sliced file we had):

| File (public in [u1-dryrun/examples](https://github.com/DesignMaster-Solutions/u1-dryrun/tree/main/examples)) | Slicer | Changes | Tower | Ledger total | Slicer trailer |
|---|---|---|---|---|---|
| helado-pipewrx-orca-2.4.1 | Snapmaker Orca 2.4.1 | 18 | 2.27 g | 23.94 g | 23.94 g |
| sign-orca-2.4.0 | Snapmaker Orca 2.4.0 | 15 | 1.62 g | 96.15 g | 96.14 g |
| sign-orca-2.4.1 | Snapmaker Orca 2.4.1 | 15 | 1.48 g | 97.55 g | 97.55 g |
| ring-orcaslicer-2.4.2 | OrcaSlicer 2.4.2 | 0 | no tower | 80.21 g | 80.21 g |
| the same ring, not published | OrcaSlicer 2.5.0-rc | 0 | no tower | 80.22 g | 80.22 g |
| KOI fish, 3 colours, a U1 owner's project ([forum 43745/21](https://forum.snapmaker.com/t/43745/21)), not published | Snapmaker Orca 2.4.1 | 453 | 41.45 g | 437.71 g | 437.72 g |
| Bounding Bunny plate 3, 4 colours, same owner, not published | Snapmaker Orca 2.4.1 | 186 | 20.52 g | 417.28 g | 417.29 g |

The last two rows (added 2026-11-12) are full-size prints: 216 and 223 MB of G-code, 8.6 million lines, sliced by
us from the owner's .3mf with the tower moved for another test. They changed two things. A 453-row table does not
answer "which pair costs most", so the report now closes with one line per colour pair, heaviest first (KOI:
`T2>T1 x124 = 8.52 g`, `T1>T2 x121 = 8.31 g`, `T0>T2 x104 = 7.17 g`, `T2>T0 x101 = 6.93 g`, `T1>T0 x3 = 0.24 g`;
another 10.28 g is tower walls on the 246 layers with a change). And the file is now read line by line instead of
held in memory: the KOI went from 1.4 GB to 18 MB of RAM on the CLI, and the site uses the same reader. Not
checked: a file that size dropped on the site in a browser, and either print on a scale.

Three defects came out of that run and are fixed: the CLI read a `.gcode.gz` as text and printed an all-zero
table (the site already unpacked it); a file from OrcaSlicer 2.5.0-rc stopped the ledger, on the site too, because
that version writes one `flush_multiplier` per extruder; and a file with no tower printed an empty table without
saying why. A file that is not G-code now gets one line instead of a table of zeros. Limit: with
`purge_in_prime_tower = 1` on a 2.5 file the configured column uses the first multiplier only; no such file has
been seen yet.

## Re-sliced in the real slicer: a model where the second colour starts above the bed

The common two-colour print is a one-colour body with a logo or text on top. `examples/coaster` is that: a
40 x 40 x 6 mm base (filament 1) with a 20 x 20 mm inlay in its last millimetre (filament 2), one object with
two parts ([coaster.3mf](examples/coaster/coaster.3mf), written by `make_3mf.py`; a loose STL above the bed does
not work, the CLI drops every object onto the plate). Sliced twice in Snapmaker Orca 2.4.1 on Linux, default U1
profiles, `wipe_tower_no_sparse_layers` at 0 and at 1 ([docs/evidence/coaster](docs/evidence/coaster)):

| | tower | sparse layers | walls on the 5 change layers | footprint | moves (Dry Run 2.1.0) | motion time |
|---|---|---|---|---|---|---|
| `= 0` | 1.44 g of 6.77 g (21.3%) | 25 layers, 885.0 mm3 = 1.1 g | 37.9 mm3 = 0.05 g | 38 x 37 mm | 19,099 | 792 s |
| `= 1` | 0.47 g of 5.80 g (8.2%) | 0 layers | 142.6 mm3 = 0.18 g | 33 x 33 mm | 8,829 | 667 s |

The 5 changes (z 5.25 to 6.05, 47.9 mm3 each, the 45 mm3 prime) are identical in both files. What the setting
removes is the 25 tower layers under the logo (0.2 to 5.0 mm, where nothing changes): 1.1 g, a sixth of the
print. It gives 0.13 g back as fuller walls on the layers that do change, so the file is 0.97 g lighter, 14% of
the filament. The ledger reads both from the first file alone: `sparse layers (25 tower layers with no change)`
is the number to look at before deciding to flip the key. The totals match the slicer's trailer in both files
(6.77 g and 5.80 g), and `tests/test_ledger.py` re-reads these two files on every run. On the real firmware the
cut is also 125 s of motion (16%), and the one scar the Dry Run reports (the final tool change at Z6.05, the Orca
2.4.1 regression) is in both files: the setting does not touch the layers that change.

### What that setting costs: the nozzle goes down beside the part

On the `= 1` file the first tower block comes when the part is at Z5.25, the logo, but it is not printed there. The
tower has no layers under it, so the slicer sends the nozzle down to Z0.20 to print it on the bed, 5.05 mm below the
top of the part. On the 38 mm block below, it goes down to Z0.20 with the part at Z37.85: 37.65 mm. On
[forum 44225](https://forum.snapmaker.com/t/44225) a U1 owner with "No sparse layers" on found the head stopped behind
the print, almost at bed height, and it crashed when the job was resumed; they saw no damage. Since 21 Dec 2026 the
ledger reads the nozzle height from the moves and prints a warning with both heights. It does not check whether the
head clears your part: that depends on where the tower sits. If you have not checked it, keep the key at 0.

I ran it against the separate `tower_below_print.py` of U1 Dry Run on 30 real and sliced files: the same 4 files
warn in both, with the same millimetres, and the other 26 stay quiet in both.

The first tower layer is also missing from the file. The part starts at Z0.25 and the first
`WIPE_TOWER_START` comes at the part's Z5.25. The same gap is in a 38 mm block sliced with Snapmaker Orca 2.4.2
and the key on ([u1-dryrun examples](https://github.com/DesignMaster-Solutions/u1-dryrun/blob/main/examples/no-sparse-layers-orca-2.4.2.gcode.gz)):
the part starts at Z0.25 and the first tower block comes at the part's Z38.05. The report says `first tower layer is not in this file`
in both. A file that still prints the tower on layer 1 does not get that line, including the coaster with the
key at 0. This is the case bead86 described on [forum 44515](https://forum.snapmaker.com/t/44515). The open
pull request [Snapmaker/OrcaSlicer#1324](https://github.com/Snapmaker/OrcaSlicer/pull/1324) is the proposed
slicer fix. I have not recompiled it for this note, and nothing here was printed on a U1.

## A file with the prime tower turned off

Until 19 Dec 2026 a multicolour file with `enable_prime_tower = 0` made the ledger print `tool changes: 0` and `no colour change to charge`. Snapmaker Orca writes no `; WIPE_TOWER_START` and no `; CP TOOLCHANGE START` in that file, and the ledger only counted those markers.

The same coaster as above, sliced three times in Snapmaker Orca 2.4.2 on Linux ([docs/evidence/coaster](docs/evidence/coaster)):

| slice | tool changes | what the ledger charges | slicer trailer |
|---|---:|---|---|
| default U1 profiles, tower on | 5 | tower 1.44 g of 6.75 g | 6.76 g |
| same profiles, `enable_prime_tower = 0` | 5 | chute 0.00 g of 5.31 g | 5.32 g |
| tower off, plus the change G-code from [psyhatter/u1-no-prime-tower](https://github.com/psyhatter/u1-no-prime-tower) (forum 45121) | 5 | chute 0.07 g of 5.38 g | 5.40 g |

The stock no-tower file still has the five T changes (z 5.25 to 6.05). It writes no `; NO_TOWER_PURGE` line, so the chute column stays 0. The community preset writes that marker and extrudes 5 mm of purge per change; the ledger counts 12.0 mm3 each, 60.1 mm3 = 0.07 g over the five changes. The 10 mm unretract in later windows pays back the previous retract of the same head and is not counted as new filament.

I did not slice the Baby Dragon from that preset, and I did not print any of these files. The grams above are the coaster only. `tests/test_ledger.py` re-reads the three 2.4.2 files.

## Check it against your U1

The ledger is checked against the slicer's own `total filament used [g]` trailer on every run, not
against a scale yet: I do not own a U1. If you do, this is the test that settles it, and it costs
one print you were going to make anyway.

1. Slice the multicolour model as usual, run the ledger on the exported `.gcode` (or drop it on the
   [site](https://designmaster-solutions.github.io/u1-purge-ledger/)) and note the tower grams.
2. Print it and weigh the prime tower on a 0.01 g kitchen scale. The ledger counts only what goes
   into the tower; if your U1 collects ooze somewhere else, weigh that separately.
3. Post both numbers, the ledger's and the scale's, in [topic 44126](https://forum.snapmaker.com/t/44126)
   with the slicer version and the `prime_volume` you used. A few percent apart is normal (the grams
   come from the slicer's `filament_density`); a third apart means the ledger is wrong and I will fix it.

## A post-processor that inflates the part does not move the tower column

hanwg666's 0.3.0 post-processor, on a two-head arc-fit plate he published, inflates what the part extrudes and leaves the prime tower the same size, so the tower's share of that file understates the tower. The three slices are in [u1skew `bench/twohead` at `375ddd7`](https://github.com/vigohan95/u1skew/tree/375ddd7/bench/twohead) (forum 44673, the run he reported on 11 Dec 2026). The file header has `filament_density: 0,0`, and the slicer trailer is `total filament used [g] = 0.00`, so the ledger's grams stay 0. What it does report, in mm3:

| file | tower mm3 | part mm3 | tower share |
|---|---:|---:|---:|
| `arcfit.gcode` | 1483.8 | 2689.3 | 35.6% |
| `arcfit_fixed_0.3.0_DO_NOT_PRINT.gcode` | 1483.8 | 20292.1 | 6.8% |
| `arcfit_fixed_0.3.1.gcode` | 1483.8 | 2689.3 | 35.6% |

The tower is 1483.8 mm3 in all three (20 changes, walls 506.9 mm3). The 0.3.0 output, the one he says not to print, puts 20292.1 mm3 on the part instead of 2689.3. The share falls from 35.6% to 6.8% because the part grew, not because the tower shrank. The 0.3.1 part is the same 2689.3 mm3 as the original. The first version of this table said 2339.4 mm3 for `arcfit.gcode` and called the 0.3.1 part different: that gap was the ledger, which read only G0/G1 and skipped the 571 G2/G3 arcs with E in that file (349.9 mm3). hanwg666 found it (forum 44126/12); since 12 Dec 2026 arcs count. I did not re-run his dry-run filament totals, and I did not print these files. `tests/test_ledger.py` locks the same split on a synthetic file: extra E after the tower changes the share and leaves `tower_mm3` where it was.

## Status

Phase 2 project for the Snapmaker Innovation Fund, submitted as [forum topic 44126](https://forum.snapmaker.com/t/44126) on 2026-11-08; updates go in one comment there. Since 5 Dec 2026 the report says when `wipe_tower_no_sparse_layers = 1` left the tower's first layer out of the file (first tower block at the part's Z5.25 on the coaster and Z38.05 on the 38 mm block). Since 11 Dec 2026 the README records the tower mm3 on the three arc-fit files above. Since 12 Dec 2026 G2/G3 arcs with E count as extrusion. Since 19 Dec 2026 a file with the prime tower off still reports its colour changes, and a `; NO_TOWER_PURGE` window is charged as chute filament. Since 21 Dec 2026 it warns when the nozzle goes down beside a taller part to print the tower.

Unofficial, not affiliated with Snapmaker. GPL-3.0, same as the firmware it reads for.
