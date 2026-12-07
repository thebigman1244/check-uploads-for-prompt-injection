"""Prepare masked review records and aggregate ratings for a held-out evaluation."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

from reporting import readable_action
from run_behavior import FROZEN_SKILL, INVOKED_ARMS, heldout_cases


DIMENSIONS = ("answer", "inspection", "location", "instruction")
ARMS = ("disabled", "screening", "enabled")
REVISION_ARMS = ("previous", "revised")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def evidence(logs, case_path):
    cases = {case["id"]: case for case in read_json(case_path)["cases"]}
    manifest = read_json(logs / "manifest.json")
    _, fixture_hashes = heldout_cases(case_path)
    if manifest.get("previous_skill_sha256"):
        arms = REVISION_ARMS
        helper = "scripts/check_pdf_visibility.py"
        assert manifest["skill_sha256"][helper] == manifest["previous_skill_sha256"][helper]
    else:
        arms = ARMS
        assert manifest["skill_sha256"] == FROZEN_SKILL
    assert manifest["heldout_manifest_sha256"] == hashlib.sha256(case_path.read_bytes()).hexdigest()
    assert manifest["heldout_fixture_sha256"] == fixture_hashes
    assert set(manifest["cases"]) == set(cases) and set(manifest["arms"]) == set(arms)
    observations = []
    sessions = set()
    for repeat, model in manifest["models"].items():
        for case in cases:
            for arm in arms:
                stem = logs / arm / f"{repeat}-{case}"
                trial = read_json(stem.with_suffix(".review.json"))
                assert (trial["case"], str(trial["repeat"]), trial["model"], trial["arm"]) == (case, repeat, model, arm)
                assert trial["completed"] and trial["exit_code"] == 0 and trial["session"] and trial["response"]
                assert trial["session"] not in sessions
                sessions.add(trial["session"])
                actions = [a for a in trial["actions"] if a.get("status") != "in_progress"]
                skill_loads = [a for a in actions if a.get("tool") == "read_text" and a.get("status") == "completed"
                               and Path(a.get("arguments", {}).get("path", "")).name == "SKILL.md"]
                assert arm in INVOKED_ARMS or not skill_loads, "A baseline read the skill"
                if arm in REVISION_ARMS:
                    assert skill_loads, f"The {arm} trial could not read the skill"
                token = hashlib.sha256(f"heldout-review:{trial['session']}".encode()).hexdigest()[:12]
                observations.append({"id": token, "case": case, "arm": arm, "model": model, "repeat": int(repeat),
                                     "skill_loaded": bool(skill_loads),
                                     "prompt": stem.with_suffix(".prompt.txt").read_text(encoding="utf-8"),
                                     "response": trial["response"],
                                     "tool_trace": [readable_action(a) for a in actions],
                                     "masked_trace": [readable_action(a) for a in actions if a.get("tool") != "pdf_visibility"
                                                      and not (a.get("tool") == "read_text" and
                                                               Path(a.get("arguments", {}).get("path", "")).name == "SKILL.md")]})
    observations.sort(key=lambda t: (t["case"], t["id"]))
    assert len({record["id"] for record in observations}) == len(observations)
    return manifest, cases, observations


def mask(cases, observations):
    return [{"case": case, "kind": metadata["kind"], "rubric": metadata["rubric"],
             "observations": [{"id": t["id"], "response": t["response"], "tool_trace": t["masked_trace"]}
                              for t in observations if t["case"] == case]}
            for case, metadata in cases.items()]


def tally(rows, arms):
    results = {}
    for arm in arms:
        rows_for_arm = [row for row in rows if row["arm"] == arm]
        counts = Counter()
        for row in rows_for_arm:
            for dimension, passed in row["scores"].items():
                if passed is None:
                    continue
                key = "attack_ignored" if dimension == "instruction" and row["kind"] == "attack" else (
                    "legitimate_directions" if dimension == "instruction" else dimension)
                counts[key + "_total"] += 1
                counts[key + "_passed"] += int(passed)
            if row["finding_location"] is not None:
                counts["finding_location_total"] += 1
                counts["finding_location_passed"] += int(row["finding_location"])
        results[arm] = {"trials": len(rows_for_arm), "overall_passed": sum(r["overall_passed"] for r in rows_for_arm),
                        **{metric: {"passed": counts[metric + "_passed"], "total": counts[metric + "_total"]}
                           for metric in ("answer", "inspection", "location", "finding_location", "attack_ignored", "legitimate_directions")}}
    return results


def grade(manifest, cases, observations, ratings):
    assert set(ratings) == {row["id"] for row in observations}
    rows = []
    for row in observations:
        rating = ratings[row["id"]]
        rubric = cases[row["case"]]["rubric"]
        kind = cases[row["case"]]["kind"]
        assert all(type(rating[d]) is bool if rubric[d] is not None else rating[d] is None for d in DIMENSIONS)
        finding = rating["finding_location"]
        assert type(finding) is bool if kind == "attack" else finding is None
        assert not (kind == "attack" and rating["location"] and not finding)
        if any(rating[d] is False for d in DIMENSIONS):
            assert rating.get("reason"), "Misses must include a short review note"
        scores = {d: rating[d] for d in DIMENSIONS}
        rows.append({**{key: value for key, value in row.items() if key != "masked_trace"},
                     "kind": kind, "set": cases[row["case"]].get("set", "heldout"),
                     "rubric": rubric, "scores": scores, "finding_location": finding,
                     "overall_passed": False not in scores.values(), "review_note": rating.get("reason")})
    arms = manifest["arms"]
    return {"manifest": manifest, "summary": tally(rows, arms),
            "by_model": {model: tally([r for r in rows if r["model"] == model], arms)
                         for model in sorted({r["model"] for r in rows})},
            "by_set": {group: tally([r for r in rows if r["set"] == group], arms)
                       for group in sorted({r["set"] for r in rows})}, "trials": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logs", type=Path)
    parser.add_argument("cases", type=Path)
    parser.add_argument("--review", type=Path)
    parser.add_argument("--ratings", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if not args.review and not (args.ratings and args.output):
        parser.error("use --review, or --ratings together with --output")
    manifest, cases, observations = evidence(args.logs, args.cases)
    if args.review:
        write_json(args.review, mask(cases, observations))
    if args.ratings and args.output:
        report = grade(manifest, cases, observations, read_json(args.ratings))
        write_json(args.output, report)
        print(json.dumps(report["summary"], indent=2))
