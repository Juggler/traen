"""Temporary, for part 0 of the power and pace curve: what no peak window crossing a pause changes, read
from the bout rethink's archive (pickles of parsed FITs, outside git), no database.

    python scripts/scratch/peak_pauses.py <bouts.tar.xz> <out-dir>

Writes one line per recording to <out-dir>/peaks.jsonl and prints counts and the bests. Removed from the
branch before it merges.
"""

from __future__ import annotations

import json
import pickle
import statistics
import sys
import tarfile
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from itertools import groupby
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from traen.enums import SportType  # noqa: E402
from traen.transformers import garmin  # noqa: E402

LIMITS = (0, 3, 5, 10, 20, 30)
SUMMARY = {"maxAvgPower_300": 300, "maxAvgPower_1200": 1200}


def bests(sport, records):
    _, efforts = garmin._peak_efforts(sport, records)
    return {f"{e['effort_type']}:{int(e['distance_meters'] or e['duration_seconds'])}": round(e["value"], 1)
            for e in efforts}


def one(blob: bytes):
    row = pickle.loads(blob)
    fit, stored = row["fit"], row.get("stored") or {}
    sport = stored.get("sport")
    if sport not in ("run", "bike") or not fit.records:
        return None
    sport = SportType(sport)
    records = fit.records
    # Every pause but the ones before the first and after the last timer second.
    runs = [(paused, len(list(g))) for paused, g in groupby(records, key=lambda r: r.is_pause)]
    pauses = [n for paused, n in runs[1:-1] if paused]
    out = {
        "key": row["key"], "day": str(row["raw_data"].get("startTimeLocal"))[:10], "sport": sport.value,
        "min": stored.get("duration_minutes"), "pauses": pauses,
        "max_speed": row["raw_data"].get("maxSpeed"),
        "interp": round(fit.interpolated_seconds / max(1, sum(1 for r in records if not r.is_pause)), 3),
        "old": bests(sport, [r for r in records if not r.is_pause]),
        "garmin": {str(s): row["raw_data"].get(k) for k, s in SUMMARY.items() if row["raw_data"].get(k)},
    }
    for limit in LIMITS:
        garmin.PEAK_PAUSE_S = limit
        out[str(limit)] = bests(sport, records)
    return out


def blobs(path):
    with tarfile.open(path, "r:xz") as tar:
        for member in tar:
            if member.isfile() and member.name.endswith(".pkl"):
                yield tar.extractfile(member).read()


def clock(s):
    return f"{int(s) // 60}:{int(s) % 60:02d}"


def main():
    archive, out = Path(sys.argv[1]), Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor(4) as pool:
        rows = [r for r in pool.map(one, blobs(archive), chunksize=8) if r]
    rows.sort(key=lambda r: r["day"])
    (out / "peaks.jsonl").write_text("\n".join(json.dumps(r) for r in rows))
    for sport in ("run", "bike"):
        mine = [r for r in rows if r["sport"] == sport]
        lengths = Counter()
        for r in mine:
            for n in r["pauses"]:
                lengths[next(b for b in (1, 2, 3, 5, 10, 20, 30, 60, 10**9) if n <= b)] += 1
        print(f"\n{sport}: {len(mine)} recordings, {sum(1 for r in mine if r['pauses'])} with a pause,"
              f" {sum(1 for r in mine if sum(n >= 20 for n in r['pauses']) >= 2)} with two or more of 20 s or longer")
        print("  pauses by length up to s:", dict(sorted(lengths.items())))
        keys = sorted({k for r in mine for k in r["old"]}, key=lambda k: (k.split(":")[0], int(k.split(":")[1])))
        print("  window: recordings with one | changed / lost at each limit " + " ".join(map(str, LIMITS)))
        for k in keys:
            had = [r for r in mine if k in r["old"]]
            cells = []
            for limit in LIMITS:
                new = [r[str(limit)].get(k) for r in had]
                cells.append(f"{sum(n is not None and n != r['old'][k] for n, r in zip(new, had))}/{sum(n is None for n in new)}")
            moved = [abs(r["5"][k] / r["old"][k] - 1) * 100 for r in had if k in r["5"] and r["5"][k] != r["old"][k]]
            med = f"{statistics.median(moved):.1f} %" if moved else "-"
            print(f"  {k}: {len(had)} | " + " ".join(cells) + f" | median move at 5 s: {med}")
        # Best per calendar year and of all, before and after, the spiking runs left out as the curve does.
        clean = [r for r in mine if sport == "bike" or (r["max_speed"] or 0) <= 10]
        better = max if sport == "bike" else min
        years = sorted({r["day"][:4] for r in clean})
        for k in keys:
            line = []
            for span in years + ["20"]:
                cell = []
                for col in ("old", "5"):
                    have = [(r[col][k], r["day"], r["key"]) for r in clean if r["day"].startswith(span) and k in r[col]]
                    if have:
                        v, day, _ = better(have, key=lambda t: t[0])
                        cell.append(f"{clock(v) if sport == 'run' else int(v)}({day[5:] if span != '20' else day})")
                    else:
                        cell.append("-")
                line.append(f"{'all' if span == '20' else span} {cell[0]}>{cell[1]}" if cell[0] != cell[1]
                            else f"{'all' if span == '20' else span} {cell[0]}")
            print(f"  best {k}: " + "; ".join(line))
    print("\nthe fastest ten after the fix, for the owner to look at")
    runs = [r for r in rows if r["sport"] == "run" and (r["max_speed"] or 0) <= 10]
    for k in ("pace:3000", "pace:5000", "pace:10000"):
        have = sorted((r["5"][k], r["day"], r["key"], r["min"]) for r in runs if k in r["5"])[:10]
        print(f"  {k}: " + "; ".join(f"{clock(v)} {day} {key} ({m} min)" for v, day, key, m in have))
    print("\nGarmin's own maxAvgPower against the stream's, rides at 1 Hz with a pause of a minute or more")
    seen = defaultdict(list)
    for r in rows:
        if r["sport"] == "bike" and r["interp"] < 0.02 and any(n >= 60 for n in r["pauses"]):
            for s, g in r["garmin"].items():
                k = f"power:{s}"
                if k in r["old"] and r["old"][k] != r["5"].get(k):
                    seen[s].append((abs(g - r["old"][k]), abs(g - r["5"].get(k, 0)), r["key"]))
    for s, have in seen.items():
        print(f"  {s} s: {len(have)} rides where the two differ; Garmin's nearer the joined window in"
              f" {sum(a < b for a, b, _ in have)}, nearer the cut one in {sum(b < a for a, b, _ in have)}")
    smart = [r for r in rows if r["sport"] == "bike" and r["interp"] >= garmin.MATERIAL_INTERPOLATION_FRACTION]
    print(f"  rides where Garmin's value may stand in (10 % interpolated): {len(smart)},"
          f" of them with a pause over 5 s: {sum(any(n > 5 for n in r['pauses']) for r in smart)}")


if __name__ == "__main__":
    main()
