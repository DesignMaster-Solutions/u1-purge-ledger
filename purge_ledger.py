#!/usr/bin/env python3
"""U1 Purge Ledger: how much filament each colour change really costs in a Snapmaker Orca G-code.

Reads the sliced file (no printer needed) and reports, per tool change, the filament extruded in the
prime tower (ramming + wipe), the tower upkeep on layers without a change (sparse layers), the slicer's
configured flush volume for that pair, and the tower footprint. Numbers come from the E words between
the markers Snapmaker Orca writes (``; WIPE_TOWER_START/END``, ``; CP TOOLCHANGE START/END``,
``; CP EMPTY GRID START/END``), not from the slicer's estimate.

A file with ``enable_prime_tower = 0`` has no those markers. The ledger then counts T changes after
the first layer and, when the file writes ``; NO_TOWER_PURGE`` (community preset u1-no-prime-tower),
sums the chute extrusion in that window. Unretract that only pays back a previous retract is not
counted as new filament.
"""
import gzip
import json
import math
import re
import sys

E_RE = re.compile(r"\bE(-?\d*\.?\d+)")
XY_RE = re.compile(r"\b([XY])(-?\d*\.?\d+)")
Z_RE = re.compile(r"\bZ(-?\d*\.?\d+)")
HDR_RE = re.compile(r"^; ([a-z_]+)(?: =|:) (.*)$")


def analyze(lines):
    hdr = {}
    for ln in lines:
        m = HDR_RE.match(ln)
        if m and m.group(1) in ("filament_diameter", "filament_density", "flush_volumes_matrix", "flush_multiplier",
                                "wipe_tower_no_sparse_layers", "purge_in_prime_tower", "prime_volume",
                                "filament_minimal_purge_on_wipe_tower", "prime_tower_ignore_filament_minimal_purge",
                                "enable_prime_tower"):
            hdr[m.group(1)] = m.group(2).strip()
    trailer = next((ln for ln in lines if ln.startswith("; total filament used [g] = ")), None)
    slicer_total_g = float(trailer.split("=")[1]) if trailer else None
    diam = float(hdr.get("filament_diameter", "1.75").split(",")[0])
    dens = [float(v) for v in hdr.get("filament_density", "1.24").split(",")]
    area = math.pi * (diam / 2) ** 2
    matrix = [float(v) for v in hdr["flush_volumes_matrix"].split(",")] if "flush_volumes_matrix" in hdr else None
    n_tools = int(round(math.sqrt(len(matrix)))) if matrix else 4
    # shortcut: OrcaSlicer 2.5 writes one multiplier per extruder ("0.3,1,1,1"); the first is used. It only
    # reaches a number when purge_in_prime_tower = 1; upgrade when a 2.5 file with that key at 1 shows up.
    mult = float(hdr.get("flush_multiplier", "1").split(",")[0] or 1) or 1.0  # Orca writes 0 when unset: means 1x
    # U1 toolheads do not share a nozzle, so Snapmaker Orca purges the flush matrix in the tower only when
    # purge_in_prime_tower = 1; otherwise the tower only primes the incoming head (prime_volume, mm3).
    purge_matrix = hdr.get("purge_in_prime_tower", "0") == "1"
    prime_volume = float(hdr.get("prime_volume", "0") or 0)
    # Snapmaker Orca primes the larger of prime_volume and the incoming filament's
    # filament_minimal_purge_on_wipe_tower (15 mm3 in the U1 profiles). A lower prime
    # volume does not shrink the tower until that filament value is lowered.
    min_purge = [float(v) for v in hdr.get("filament_minimal_purge_on_wipe_tower", "0").split(",") if v.strip()]
    # Snapmaker/OrcaSlicer#1254 adds a checkbox that primes prime_volume alone, ignoring that floor.
    if hdr.get("prime_tower_ignore_filament_minimal_purge", "0") == "1": min_purge = []

    def floor_for(tool):
        if not min_purge: return 0.0
        if len(min_purge) == 1 or tool is None: return min_purge[0]
        return min_purge[min(int(tool), len(min_purge) - 1)]

    # wipe_tower_no_sparse_layers = 1 drops the tower only on layers with no tool change, so the tower
    # filament outside a change block is split by layer: sparse layers vs walls on a layer that has a change.
    change_layers, tower_layers, z = set(), set(), 0.0
    first_layer_z = first_tower_z = None
    for ln in lines:
        s = ln.strip()
        if s.startswith(";Z:"):
            z = float(s[3:])
            if first_layer_z is None: first_layer_z = z
        elif "CP TOOLCHANGE START" in s: change_layers.add(z)
        elif "WIPE_TOWER_START" in s:
            tower_layers.add(z)
            if first_tower_z is None: first_tower_z = z
    # Forum 44515: with wipe_tower_no_sparse_layers = 1 the sliced file can omit the
    # tower's first layer, so the tower starts at the first colour change instead of
    # on the bed, without first-layer speed and temperature.
    first_tower_missing = (hdr.get("wipe_tower_no_sparse_layers") == "1" and first_layer_z is not None
                           and first_tower_z is not None and first_tower_z > first_layer_z + 0.05)
    # Header CONFIG_BLOCK can quote the no-tower G-code, including the END marker. Only a line that
    # starts with the marker is a real window.
    has_tower = any(ln.startswith("; WIPE_TOWER_START") or ln.startswith("; CP TOOLCHANGE START") for ln in lines)

    relative = True  # Snapmaker Orca emits M83; M82/G92 handled below
    last_e = 0.0
    tool = None
    # A retraction pulls filament back; the next positive E only refills it. Counting that refill as
    # extrusion inflated the helado tower by a third (3.04 g vs 2.2 g). Tracked per tool: each U1 head
    # has its own filament, and the toolchange retraction (10 mm) is paid back by the SAME head next time.
    retracted = {}
    in_tower = in_change = in_chute = print_started = False
    cur = last = None  # last: the change whose incoming head is printing the object now
    changes, grid_mm, walls_mm, object_mm, chute_mm, z = [], 0.0, 0.0, 0.0, 0.0, 0.0
    # Sparse layers below the first change are a tower built before any colour needs it; the ones between
    # changes keep the tower level. Split so the report says which of the two the upkeep is.
    lead_mm, min_change = 0.0, min(change_layers, default=math.inf)
    bbox = [math.inf, math.inf, -math.inf, -math.inf]
    # ;Z: is the part's layer. With no sparse layers the tower is laid lower than that, so the nozzle height
    # comes from the moves themselves (forum 44225: a U1 crashed going down to a tower left below the part).
    nozzle_z = part_top = 0.0
    drop = (0.0, None, None)  # how far below the part's top the tower is extruded, nozzle Z, part top Z
    for ln in lines:
        s = ln.strip()
        if s.startswith(";"):
            if s.startswith(";LAYER_CHANGE") or s.startswith(";Z:"):
                print_started = True
            if "WIPE_TOWER_START" in s: in_tower = True
            elif "WIPE_TOWER_END" in s: in_tower = False
            elif "CP TOOLCHANGE START" in s: in_change = True; cur = {"from": tool, "to": None, "z": z, "mm": 0.0}
            elif "CP TOOLCHANGE END" in s and cur: in_change = False; changes.append(cur); last = cur; cur = None
            elif s.startswith("; NO_TOWER_PURGE T"):
                in_chute = True
                if cur is None:
                    cur = {"from": tool, "to": None, "z": z, "mm": 0.0}
            elif s.startswith("; NO_TOWER_PURGE_END"):
                in_chute = False
                if cur and not has_tower:
                    changes.append(cur); last = cur; cur = None
            elif s.startswith(";Z:"): z = float(s[3:])
            continue
        code = s.split(";")[0].strip()
        if not code: continue
        w = code.split()[0]
        if w == "M83": relative = True; continue
        if w == "M82": relative = False; continue
        if w == "G92":
            m = E_RE.search(code); last_e = float(m.group(1)) if m else last_e; continue
        if w.startswith("T") and w[1:].isdigit():
            new = int(w[1:])
            if (not has_tower) and print_started and tool is not None and new != tool:
                if cur and cur.get("to") is None:
                    cur["to"] = new
                else:
                    if cur: changes.append(cur); last = cur
                    cur = {"from": tool, "to": new, "z": z, "mm": 0.0}
            tool = new
            if cur: cur["to"] = new
            continue
        if w not in ("G1", "G0", "G2", "G3"): continue  # arc-fitted files extrude on G2/G3 too (hanwg666, forum 44126/12)
        mz = Z_RE.search(code)
        if mz: nozzle_z = float(mz.group(1))
        m = E_RE.search(code)
        de = 0.0
        if m:
            e = float(m.group(1)); de = e if relative else e - last_e
            if not relative: last_e = e
        if de < 0:
            retracted[tool] = retracted.get(tool, 0.0) - de
            continue
        refill = min(de, retracted.get(tool, 0.0))
        retracted[tool] = retracted.get(tool, 0.0) - refill
        de -= refill
        if de <= 0: continue
        if in_chute:
            chute_mm += de
            if cur: cur["mm"] += de
        elif in_tower:
            if round(part_top - nozzle_z, 3) > drop[0]: drop = (round(part_top - nozzle_z, 3), nozzle_z, part_top)
            for ax, v in XY_RE.findall(code):
                v = float(v); i = 0 if ax == "X" else 1
                bbox[i] = min(bbox[i], v); bbox[i + 2] = max(bbox[i + 2], v)
            if in_change and cur: cur["mm"] += de
            elif z in change_layers: walls_mm += de  # tower walls on a layer that has a change
            else:  # sparse layer: perimeter + empty grid, no change on this layer
                grid_mm += de
                if change_layers and z < min_change: lead_mm += de
        else:
            object_mm += de
            if print_started: part_top = max(part_top, nozzle_z)
            if last: last["printed"] = last.get("printed", 0.0) + de

    def mm3(mm): return mm * area
    def grams(mm, t): return mm3(mm) * dens[min(t or 0, len(dens) - 1)] / 1000.0
    if cur and not has_tower:
        changes.append(cur); cur = None
    rows = []
    for c in changes:
        a, b = c["from"], c["to"]
        if b is None: continue  # end-of-print block has no incoming tool
        asked = max(prime_volume, floor_for(b))
        if not has_tower: cfg = 0.0
        elif purge_matrix and matrix and a is not None and a != b and max(a, b) < n_tools: cfg = matrix[a * n_tools + b] * mult + asked
        else: cfg = asked
        rows.append({"z": round(c["z"], 2), "from": a, "to": b, "tower_mm3": round(mm3(c["mm"]), 1),
                     "tower_g": round(grams(c["mm"], b), 2), "configured_mm3": cfg,
                     "printed_mm3": round(mm3(c.get("printed", 0.0)), 1)})  # object filament until the next change
    pairs = {}  # a 453-change print needs the answer per colour pair, not 453 rows
    for c in changes:
        if c["to"] is None: continue
        p = pairs.setdefault((c["from"], c["to"]), {"from": c["from"], "to": c["to"], "count": 0, "mm": 0.0})
        p["count"] += 1; p["mm"] += c["mm"]
    for p in pairs.values():  # grams from the pair's own volume, not from the rows' rounded grams
        mm = p.pop("mm"); p["tower_mm3"] = round(mm3(mm), 1); p["tower_g"] = round(grams(mm, p["to"]), 2)
    tower_mm = (sum(c["mm"] for c in changes if c["to"] is not None) + grid_mm + walls_mm) if has_tower else 0.0
    if not has_tower:
        chute_mm = sum(c["mm"] for c in changes if c["to"] is not None) or chute_mm
    if not tower_mm + object_mm + chute_mm: raise ValueError("no extrusion found: is this a sliced .gcode file?")
    return {
        "tool_changes": len(rows), "changes": rows,
        "by_pair": sorted(pairs.values(), key=lambda p: -p["tower_mm3"]),
        "purge_matrix_in_tower": purge_matrix, "prime_volume_mm3": prime_volume,
        "minimal_purge_floor_mm3": max((floor_for(c["to"]) for c in rows), default=0.0),
        "sparse_layers_mm3": round(mm3(grid_mm), 1), "sparse_layers_g": round(grams(grid_mm, 0), 2),
        "sparse_layers": sum(1 for zz in tower_layers if zz not in change_layers),
        "sparse_before_first_change_layers": sum(1 for zz in tower_layers if zz < min_change),
        "sparse_before_first_change_mm3": round(mm3(lead_mm), 1), "sparse_before_first_change_g": round(grams(lead_mm, 0), 2),
        "change_layer_walls_mm3": round(mm3(walls_mm), 1), "change_layer_walls_g": round(grams(walls_mm, 0), 2),
        "tower_mm3": round(mm3(tower_mm), 1), "object_mm3": round(mm3(object_mm), 1),
        "chute_mm3": round(mm3(chute_mm), 1), "chute_total_g": round(grams(chute_mm, 0), 2),
        "tower_total_g": round(grams(tower_mm, 0), 2), "object_total_g": round(grams(object_mm, 0), 2),
        "tower_share_pct": round(100 * tower_mm / (tower_mm + object_mm + chute_mm), 1) if tower_mm + object_mm + chute_mm else 0.0,
        "tower_footprint_mm": None if bbox[0] is math.inf else [round(v, 1) for v in bbox],
        "no_sparse_layers_setting": hdr.get("wipe_tower_no_sparse_layers"),
        "first_layer_z": None if first_layer_z is None else round(first_layer_z, 2),
        "first_tower_z": None if first_tower_z is None else round(first_tower_z, 2),
        "first_tower_layer_missing": first_tower_missing,
        # over 1 mm, same limit as u1-dryrun tools/tower_below_print.py
        "tower_drop_mm": round(drop[0], 2) if drop[0] > 1 else 0.0,
        "tower_drop_nozzle_z": round(drop[1], 2) if drop[0] > 1 else None,
        "tower_drop_part_top_z": round(drop[2], 2) if drop[0] > 1 else None,
        "slicer_total_g": slicer_total_g,
    }


class read_lines:
    """The file's lines, re-read on each pass: a 216 MB print held as a list took 1.4 GB, and the site runs this in a browser tab."""
    def __init__(self, path):
        self.path = path
        with open(path, "rb") as fh: self.gz = fh.read(2) == b"\x1f\x8b"  # .gcode.gz read as text gave an all-zero table

    def __iter__(self):
        with (gzip.open if self.gz else open)(self.path, "rt", encoding="utf-8", errors="replace") as fh: yield from fh


def report(r):
    spent = r["tower_total_g"] + r["object_total_g"] + r.get("chute_total_g", 0.0)
    if r["tower_footprint_mm"]:
        head = (f"tool changes: {r['tool_changes']}   tower: {r['tower_total_g']} g of {spent:.2f} g "
                f"({r['tower_share_pct']}% of the filament goes to the tower)")
    else:
        head = (f"tool changes: {r['tool_changes']}   chute: {r.get('chute_total_g', 0.0)} g of {spent:.2f} g")
    out = [head + (f"  [slicer trailer: {r['slicer_total_g']} g]" if r.get("slicer_total_g") else "")]
    if not r["tower_footprint_mm"]:
        if r["tool_changes"]:
            out.append(f"no prime tower in this file: {r['tool_changes']} colour changes; "
                       f"chute purge {r.get('chute_total_g', 0.0)} g"
                       + (" (stock Snapmaker Orca writes no ; NO_TOWER_PURGE marker, so the chute stays 0)"
                          if not r.get("chute_mm3") else ""))
        else:
            out.append("no prime tower in this file (one colour, or enable_prime_tower = 0): no colour change to charge")
    col = "chute mm3" if not r["tower_footprint_mm"] else "tower mm3"
    out.append(f"{'z':>6} {'change':>7} {col:>10} {'g':>6} {'slicer prime mm3':>17}")
    for c in r["changes"]:
        name = "T%s>T%s" % (c["from"], c["to"])
        out.append(f"{c['z']:>6} {name:>7} {c['tower_mm3']:>10} {c['tower_g']:>6} {c['configured_mm3']:>17.0f}")
    if r["by_pair"]:
        out.append("by pair, heaviest first:")
        out += ["  T%s>T%s x%d = %s mm3 = %s g" % (p["from"], p["to"], p["count"], p["tower_mm3"], p["tower_g"]) for p in r["by_pair"]]
    if r["tower_footprint_mm"]:
        out.append(f"tower walls on the {len(set(c['z'] for c in r['changes']))} layers with a change: {r['change_layer_walls_mm3']} mm3 = {r['change_layer_walls_g']} g")
        out.append(f"sparse layers ({r['sparse_layers']} tower layers with no change): {r['sparse_layers_mm3']} mm3 = {r['sparse_layers_g']} g"
                   f"  [wipe_tower_no_sparse_layers = {r['no_sparse_layers_setting']}]")
    if r.get("first_tower_layer_missing"):
        out.append(f"first tower layer is not in this file: the part starts at Z{r['first_layer_z']:.2f} "
                   f"and the first tower block comes at the part's Z{r['first_tower_z']:.2f} "
                   f"(wipe_tower_no_sparse_layers = 1). The tower is not printed with first-layer speed and temperature.")
    if r.get("tower_drop_mm"):
        out.append(f"WARNING: the nozzle goes down to Z{r['tower_drop_nozzle_z']:.2f} to print the tower while the part is already up to "
                   f"Z{r['tower_drop_part_top_z']:.2f}, {r['tower_drop_mm']:.2f} mm below the part. A U1 owner reported a crash with this setting (forum 44225). "
                   f"Set wipe_tower_no_sparse_layers = 0 unless you have checked the clearance.")
    if r['sparse_layers']:
        out.append(f"  {r['sparse_before_first_change_layers']} of them before the first change "
                   f"({r['sparse_before_first_change_g']} g, tower built before a second colour is used), "
                   f"{r['sparse_layers'] - r['sparse_before_first_change_layers']} between changes")
    if r["tower_footprint_mm"]:
        x0, y0, x1, y1 = r["tower_footprint_mm"]
        out.append(f"tower footprint: X {x0}..{x1}  Y {y0}..{y1}  ({x1 - x0:.0f} x {y1 - y0:.0f} mm)")
    # Snapmaker/OrcaSlicer#1214: a head primed in the tower only to print a sliver of the part.
    thin = sorted((c for c in r["changes"] if c["printed_mm3"] < c["tower_mm3"]), key=lambda c: c["printed_mm3"])
    if thin:
        out.append(f"changes that put more in the tower than they print on the part before the next change: {len(thin)} of {r['tool_changes']}")
        out += ["  z %s T%s>T%s: tower %s mm3, part %s mm3" % (c["z"], c["from"], c["to"], c["tower_mm3"], c["printed_mm3"]) for c in thin[:5]]
    floor = r.get("minimal_purge_floor_mm3") or 0
    if floor > r["prime_volume_mm3"]:
        out.append(f"prime volume {r['prime_volume_mm3']:.0f} mm3 is below the filament minimal purge "
                   f"({floor:.0f} mm3) on the incoming tool: the tower will not shrink until that filament value is lowered")
    return "\n".join(out)


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--json"]
    if len(args) != 1: sys.exit("usage: purge_ledger.py FILE.gcode [--json]")
    try: res = analyze(read_lines(args[0]))
    except ValueError as e: sys.exit(f"{args[0]}: {e}")
    print(json.dumps(res, indent=1) if "--json" in sys.argv else report(res))
