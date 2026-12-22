"""Synthetic U1 G-code with one tool change: numbers are known, so every column is checked by hand."""
import math, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from purge_ledger import analyze

AREA = math.pi * 0.875 ** 2  # 1.75 mm filament
G = """; filament_diameter: 1.75,1.75,1.75,1.75
; filament_density: 1.24,1.24,1.24,1.24
; flush_volumes_matrix = 0,100,100,100,100,0,100,100,100,100,0,100,100,100,100,0
; purge_in_prime_tower = 0
; prime_volume = 45
; wipe_tower_no_sparse_layers = 0
M83
T0
;Z:0.2
G1 X10 Y10 E5.0
G1 E-0.5
G1 X12 Y12 E0.5
; WIPE_TOWER_START
G1 X20 Y130 E1.0
; CP EMPTY GRID START
G1 X40 Y130 E2.0
; CP EMPTY GRID END
; WIPE_TOWER_END
;Z:0.4
G1 X10 Y10 E7.0
; CP TOOLCHANGE START
; WIPE_TOWER_START
G1 E-5.0
G1 X20 Y150 E3.0
T1
G1 X40 Y150 E4.0
; WIPE_TOWER_END
; CP TOOLCHANGE END
; WIPE_TOWER_START
G1 X20 Y130 E1.5
; WIPE_TOWER_END
G1 X10 Y10 E8.0
; CP TOOLCHANGE START
; WIPE_TOWER_START
G1 X20 Y150 E9.0
; WIPE_TOWER_END
; CP TOOLCHANGE END
""".splitlines()

r = analyze(G)
assert r["tool_changes"] == 1, r  # the trailing block without a T is the end of the print, not a change
c = r["changes"][0]
assert (c["from"], c["to"], c["z"]) == (0, 1, 0.4), c
# T0 retracts 5.0 and only refills 3.0 (nothing extruded); T1's 4.0 is extrusion: the 2.0 still retracted on T0 is
# not T1's to pay back. A single counter would give 2.0 here; the old positive-only sum gave 7.0.
assert abs(c["tower_mm3"] - 4.0 * AREA) < 0.06, c  # report rounds to 0.1 mm3
assert c["configured_mm3"] == 45, c  # purge_in_prime_tower = 0: only the prime volume applies
assert abs(r["sparse_layers_mm3"] - round(3.0 * AREA, 1)) < 0.11, r  # perimeter + empty grid on the no-change layer
assert (r["sparse_before_first_change_layers"], r["sparse_before_first_change_mm3"]) == (1, r["sparse_layers_mm3"]), r  # the 0.2 layer comes before the 0.4 change
rb = analyze([l.replace(";Z:0.2", ";Z:0.6") for l in G])  # same no-change layer, now above the change
assert (rb["sparse_layers"], rb["sparse_before_first_change_layers"], rb["sparse_before_first_change_mm3"]) == (1, 0, 0), rb
assert abs(r["change_layer_walls_mm3"] - round(1.5 * AREA, 1)) < 0.11, r  # tower walls after a change stay with the change layer
assert abs(r["object_total_g"] - round((5 + 7 + 8) * AREA * 1.24 / 1000, 2)) < 0.011, r  # E9.0 sits in the tower; the E-0.5/E0.5 pair is a retraction paid back, not filament
assert r["tower_footprint_mm"] == [20.0, 130.0, 40.0, 150.0], r
r2 = analyze([l.replace("purge_in_prime_tower = 0", "purge_in_prime_tower = 1") for l in G])
assert r2["changes"][0]["configured_mm3"] == 145, r2  # matrix[0][1] + prime volume
# Snapmaker/OrcaSlicer#1214: what the incoming head prints on the part before the next change (E8.0 here)
assert abs(c["printed_mm3"] - round(8.0 * AREA, 1)) < 0.11, c
from purge_ledger import report
assert "more in the tower than they print" not in report(r), report(r)  # 8 mm on the part > 4 mm in the tower
r3 = analyze([l.replace("G1 X10 Y10 E8.0", "G1 X10 Y10 E0.3") for l in G])  # a sliver of support interface
assert "more in the tower than they print on the part before the next change: 1 of 1" in report(r3), report(r3)
from without_sparse_layers import without_sparse_layers
r3 = analyze(without_sparse_layers(G))
assert r3["sparse_layers_mm3"] == 0 and r3["tool_changes"] == 1, r3  # only the no-change layer's tower is dropped
assert r3["object_total_g"] == r["object_total_g"] and r3["change_layer_walls_mm3"] == r["change_layer_walls_mm3"], r3
print("ok")

# Real files: the coaster (examples/coaster) sliced in Snapmaker Orca 2.4.1 with the sparse-layer key at 0 and 1.
import gzip
EV = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "evidence", "coaster")
def real(name):
    with gzip.open(os.path.join(EV, name), "rt", encoding="utf-8", errors="replace") as fh:
        return analyze(fh.read().splitlines())
k0, k1 = real("coaster-2.4.1-sparse0.gcode.gz"), real("coaster-2.4.1-sparse1.gcode.gz")
assert (k0["no_sparse_layers_setting"], k1["no_sparse_layers_setting"]) == ("0", "1"), (k0, k1)
assert k0["tool_changes"] == k1["tool_changes"] == 5, (k0["tool_changes"], k1["tool_changes"])
assert (k0["sparse_layers"], k1["sparse_layers"]) == (25, 0), (k0["sparse_layers"], k1["sparse_layers"])  # 0.2..5.0 mm, logo starts at 5
for k in (k0, k1):  # the ledger's total is the slicer's own trailer
    assert abs(k["tower_total_g"] + k["object_total_g"] - k["slicer_total_g"]) < 0.011, k
saved = k0["tower_total_g"] - k1["tower_total_g"]
assert abs(saved - (k0["slicer_total_g"] - k1["slicer_total_g"])) < 0.02, (saved, k0["slicer_total_g"], k1["slicer_total_g"])  # the whole difference is the tower
assert k1["sparse_layers_g"] == 0 and k0["sparse_layers_g"] > saved, (k0["sparse_layers_g"], saved)  # the key drops 1.1 g of upkeep and spends ~0.13 g more on the change layers' walls
assert (k0["sparse_before_first_change_layers"], k0["sparse_before_first_change_g"]) == (25, k0["sparse_layers_g"]), k0  # all 25 are before the logo starts
assert "25 of them before the first change" in report(k0), report(k0)
print("ok real coaster", k0["sparse_layers_g"], "g of sparse layers ->", round(saved, 2), "g saved")

# Files a U1 owner really drops in: OrcaSlicer 2.5.0-rc writes one flush multiplier per extruder and a matrix sized
# to the filaments in use; a single-colour file has no tower at all; the CLI gets the .gcode.gz as often as the site.
G25 = [l.replace("; purge_in_prime_tower = 0", "; purge_in_prime_tower = 1\n; flush_multiplier = 0.3,1,1,1")
        .replace("0,100,100,100,100,0,100,100,100,100,0,100,100,100,100,0", "0,0,0,0") for l in G]
r25 = analyze("\n".join(G25).splitlines())
assert r25["tool_changes"] == 1 and r25["changes"][0]["configured_mm3"] == 45, r25  # 0 mm3 flush x 0.3 + 45 prime
from purge_ledger import report, read_lines
solo = analyze(["M83", "T0", ";Z:0.2", "G1 X10 Y10 E5.0"])
assert solo["tool_changes"] == 0 and "no prime tower in this file" in report(solo), report(solo)
assert "no prime tower" not in report(r), report(r)
assert analyze(read_lines(os.path.join(EV, "coaster-2.4.1-sparse0.gcode.gz"))) == k0  # gzip by magic bytes, not by name
try: analyze(["hello", "world"]); raise AssertionError("garbage accepted")
except ValueError as e: assert "no extrusion" in str(e), e
print("ok orca 2.5 header, no tower, gz, not a g-code")

# A real 453-change print (KOI fish, three colours) gave a 453-row table and no answer to "which pair costs most":
# the report closes with one line per colour pair, heaviest first, and the pairs add up to the per-change rows.
GP = G + ["T0", "; CP TOOLCHANGE START", "; WIPE_TOWER_START", "T1", "G1 X20 Y150 E6.0", "; WIPE_TOWER_END", "; CP TOOLCHANGE END",
          "; CP TOOLCHANGE START", "; WIPE_TOWER_START", "T0", "G1 X20 Y150 E1.0", "; WIPE_TOWER_END", "; CP TOOLCHANGE END"]
rp = analyze(GP)
assert [(p["from"], p["to"], p["count"]) for p in rp["by_pair"]] == [(0, 1, 2), (1, 0, 1)], rp["by_pair"]
assert abs(rp["by_pair"][0]["tower_mm3"] - 10.0 * AREA) < 0.11, rp["by_pair"]  # 4.0 + 6.0 mm of filament
assert abs(sum(p["tower_mm3"] for p in rp["by_pair"]) - sum(c["tower_mm3"] for c in rp["changes"])) < 0.11, rp
tail = report(rp).splitlines()
assert any(l.startswith("by pair") for l in tail) and tail.index(next(l for l in tail if "T0>T1 x2" in l)) < tail.index(next(l for l in tail if "T1>T0 x1" in l)), report(rp)
assert "by pair" not in report(solo), report(solo)
print("ok by pair")

# The KOI file is 216 MB / 8.6 M lines: held as a list it took 1.4 GB, and the site runs in a browser tab.
# read_lines re-reads the file on each pass instead of keeping it.
lazy = read_lines(os.path.join(EV, "coaster-2.4.1-sparse0.gcode.gz"))
assert not isinstance(lazy, list) and sum(1 for _ in lazy) == sum(1 for _ in lazy) > 1000, type(lazy)
print("ok lazy read")

# The pair's grams come from its own volume: summing the rows' rounded grams put the Bunny's T0>T1 at 3.54 g for 3.13 g.
blk = ["; CP TOOLCHANGE START", "; WIPE_TOWER_START", "T1", "G1 X20 Y150 E1.4", "; WIPE_TOWER_END", "; CP TOOLCHANGE END", "T0"]
rr = analyze(["M83", "T0", ";Z:0.2", "G1 X10 Y10 E5.0"] + blk * 10)
assert rr["by_pair"][0]["count"] == 10 and rr["changes"][0]["tower_g"] == 0.0, rr["by_pair"]
assert rr["by_pair"][0]["tower_g"] == round(14.0 * AREA * 1.24 / 1000, 2) == 0.04, rr["by_pair"]
print("ok pair grams")

# Snapmaker Orca will not prime less than the incoming filament's minimal purge (15 mm3 on the U1
# profiles). Prime volume 8 with that floor still extrudes 15; the column has to say 15, not 8.
# Measured by kamalmostafa on a four-colour Benchy (forum 40721/49, OrcaSlicer #1253).
def splice(lines, old, new):
    out = []
    for l in lines:
        out.extend(new if l == old else [l])
    return out
Gf = splice(G, "; prime_volume = 45", ["; prime_volume = 8", "; filament_minimal_purge_on_wipe_tower = 15,15,15,15"])
rf = analyze(Gf)
assert rf["changes"][0]["configured_mm3"] == 15, rf["changes"][0]
assert "will not shrink" in report(rf), report(rf)
Gh = splice(G, "; prime_volume = 45", ["; prime_volume = 45", "; filament_minimal_purge_on_wipe_tower = 15,15,15,15"])
assert analyze(Gh)["changes"][0]["configured_mm3"] == 45, analyze(Gh)
assert "will not shrink" not in report(analyze(Gh)), report(analyze(Gh))
Gm = splice(G, "; purge_in_prime_tower = 0", ["; purge_in_prime_tower = 1"])
Gm = splice(Gm, "; prime_volume = 45", ["; prime_volume = 8", "; filament_minimal_purge_on_wipe_tower = 15"])
assert analyze(Gm)["changes"][0]["configured_mm3"] == 115, analyze(Gm)["changes"][0]  # flush 100 + floored prime 15
Gi = splice(Gf, "; prime_volume = 8", ["; prime_volume = 8", "; prime_tower_ignore_filament_minimal_purge = 1"])
ri = analyze(Gi)  # Snapmaker/OrcaSlicer#1254: the checkbox drops the filament floor
assert ri["changes"][0]["configured_mm3"] == 8, ri["changes"][0]
assert "will not shrink" not in report(ri), report(ri)
print("ok minimal purge floor")

# bead86, forum 44515: with No sparse layers on, the sliced file drops the tower's first
# layer. The coaster at key = 1 starts the tower at the logo (Z5.25), not on
# the first layer (Z0.25). Key = 0 still prints the tower on Z0.25.
assert k0["first_tower_layer_missing"] is False, k0
assert (k1["first_layer_z"], k1["first_tower_z"], k1["first_tower_layer_missing"]) == (0.25, 5.25, True), k1
assert "first tower layer is not in this file" in report(k1) and "Z0.25" in report(k1) and "Z5.25" in report(k1), report(k1)
assert "first tower layer is not in this file" not in report(k0), report(k0)
# The setting alone is not the warning: a file that still has the tower on layer 1 stays quiet.
assert analyze([l.replace("wipe_tower_no_sparse_layers = 0", "wipe_tower_no_sparse_layers = 1") for l in G])["first_tower_layer_missing"] is False
print("ok missing first tower layer")

# hanwg666's u1skew 0.3.0 file (bench/twohead, 375ddd7) inflates extrusion on the
# part and leaves the prime tower alone. The tower volume must not move when
# later object moves add E; the share of the print does, so it is not comparable
# across that kind of post-processor.
base_arc = analyze(G)
inflated = analyze(G + [";Z:0.8", "G1 X10 Y10 E40.0"])
assert inflated["tower_mm3"] == base_arc["tower_mm3"], (inflated["tower_mm3"], base_arc["tower_mm3"])
assert inflated["object_mm3"] > base_arc["object_mm3"]
assert inflated["tower_share_pct"] < base_arc["tower_share_pct"]
print("ok tower volume ignores extrusion outside the tower")

# hanwg666, forum 44126/12: arc-fitted files keep part of the extrusion in G2/G3. arcfit.gcode in
# u1skew bench/twohead has 571 arcs with E (349.9 mm3) that a G0/G1-only ledger left out.
arcs = analyze(G + [";Z:0.8", "G2 X12 Y12 I1 J0 E2.0", "G3 X10 Y10 I-1 J0 E1.0"])
assert abs(arcs["object_mm3"] - base_arc["object_mm3"] - 3.0 * AREA) < 0.11, (arcs["object_mm3"], base_arc["object_mm3"])
assert arcs["tower_mm3"] == base_arc["tower_mm3"], arcs
print("ok arcs count as extrusion")

# Stock Snapmaker Orca with enable_prime_tower = 0 writes T changes and no tower markers.
# Until 19 Dec 2026 the ledger said "no colour change to charge" on those files.
# Community preset u1-no-prime-tower (forum 45121) writes ; NO_TOWER_PURGE and extrudes
# into the chute: 5 mm of purge, plus unretract that only pays back the previous retract.
NT = """; filament_diameter: 1.75,1.75
; filament_density: 1.24,1.24
; enable_prime_tower = 0
M83
T0
;LAYER_CHANGE
;Z:0.2
G1 X10 Y10 E5.0
G1 E-10.0
T1
; NO_TOWER_PURGE T1 purge=5mm unretract=0mm
G1 E5.0
G1 E-0.5
; NO_TOWER_PURGE_END
G1 X12 Y12 E4.0
G1 E-10.0
T0
; NO_TOWER_PURGE T0 purge=5mm unretract=10mm
G1 E10.0
G1 E5.0
G1 E-10.0
; NO_TOWER_PURGE_END
G1 X10 Y10 E3.0
; change_filament_gcode = ... ; NO_TOWER_PURGE_END ...
""".splitlines()
nt = analyze(NT)
assert nt["tool_changes"] == 2, nt
assert [(c["from"], c["to"]) for c in nt["changes"]] == [(0, 1), (1, 0)], nt["changes"]
assert abs(nt["chute_mm3"] - 10.0 * AREA) < 0.11, nt  # 5 mm purge twice; the 10 mm unretract pays back T0's retract
assert "no colour change to charge" not in report(nt), report(nt)
assert "chute" in report(nt), report(nt)
print("ok synthetic no-tower chute")

nt0 = real("coaster-2.4.2-notower.gcode.gz")
ntp = real("coaster-2.4.2-noprime.gcode.gz")
tw = real("coaster-2.4.2-tower.gcode.gz")
assert tw["tool_changes"] == 5, tw
assert nt0["tool_changes"] == 5, nt0  # same coaster, tower off: 5 T changes after the first layer
assert ntp["tool_changes"] == 5, ntp
assert nt0["chute_mm3"] == 0, nt0  # stock no-tower writes no chute marker
assert abs(ntp["chute_mm3"] - 25.0 * AREA) < 0.2, ntp  # 5 windows x 5 mm purge
assert "no colour change to charge" not in report(nt0), report(nt0)
assert "no colour change to charge" not in report(ntp), report(ntp)
assert abs(nt0["object_total_g"] + nt0["chute_total_g"] - nt0["slicer_total_g"]) < 0.03, nt0
assert abs(ntp["object_total_g"] + ntp["chute_total_g"] - ntp["slicer_total_g"]) < 0.03, ntp
print("ok real coaster no-tower", nt0["tool_changes"], "chute", ntp["chute_total_g"], "g")

# With the key at 1 the sliced file lays the tower on the bed (nozzle Z0.20) while the part is already
# at Z5.25: the report must give the nozzle height, not the part's layer height, and say how far down it goes.
assert (k1["tower_drop_mm"], k1["tower_drop_nozzle_z"], k1["tower_drop_part_top_z"]) == (5.05, 0.2, 5.25), k1
assert "nozzle goes down to Z0.20" in report(k1) and "the tower starts at Z5.25" not in report(k1), report(k1)
assert "5.05 mm below the part" in report(k1), report(k1)
assert k0["tower_drop_mm"] == 0.0 and "below the part" not in report(k0), report(k0)
print("ok nozzle height of the tower")
