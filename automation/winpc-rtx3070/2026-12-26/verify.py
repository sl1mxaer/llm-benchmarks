"""Recompute the published CLEAN v1 aggregates offline. Python 3.11+."""
import csv
import json
from collections import Counter
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parent


def read(name):
    with (ROOT / name).open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def check(ok, label):
    if not ok:
        raise ValueError(f"Mismatch: {label}")


def verify():
    models = json.loads((ROOT / "models.json").read_text(encoding="utf-8"))["models"]
    rows, totals = read("runs.csv"), read("summary.csv")
    check(len(models) == len(totals) == 16 and len(rows) == 480, "counts")
    check(set(models) == {s["model"] for s in totals}, "model IDs")
    check(Counter(x["origin"] for x in rows) == {"clean90": 90, "night": 330, "heavy60": 60}, "batches")
    for s in totals:
        key = s["model"]
        group = [r for r in rows if r["model"] == key]
        check(len(group) == 30, key)
        for r in group:
            sc = [int(r[k]) for k in ("fidelity", "cleanup", "normalization", "restraint")]
            check(all(0 <= n <= 2 for n in sc) and sum(sc) == int(r["points"]), key + " score")
            check(r["profile"] == s["profile"] == models[key]["profile"], key + " profile")
            check(r["hard_fail"] in ("0", "1") and r["output"] in ("text","no_final","partial"), key + " flags")
        for i in ("1", "2", "3"):
            part = [r for r in group if r["run"] == i]
            check(sorted(int(r["case"]) for r in part) == list(range(1,11)), key + " cases")
            check(sum(int(r["points"]) for r in part) == int(s["pass"+i]), key + " pass")
            check(abs(sum(float(r["wall_s"]) for r in part) - float(s["pass"+i+"_s"])) <= .0501, key + " time")
        check(round(sum(int(r["points"]) for r in group)/3, 2) == float(s["mean80"]), key + " mean")
        check(sum(int(r["hard_fail"]) for r in group) == int(s["hard_fails"]), key + " errors")
        for kind in ("no_final", "partial"):
            check(sum(r["output"] == kind for r in group) == int(s[kind]), key + " " + kind)
        check(round(median(float(r["tg_tps"]) for r in group),2) == float(s["median_tg_tps"]), key + " speed")
    check(len(read("llama-bench.csv")) == 3, "bench")
    print("PASS CLEAN 480 = 90 + 330 + 60, 16 models, 3 passes, 10 cases")
    return rows


if __name__ == "__main__":
    verify()
