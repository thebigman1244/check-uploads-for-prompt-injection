"""Report a matched comparison of the available data and the optional skill."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

from grade_benchmark import check_trial
from run_behavior import CASES, ROOT
from reporting import ATTACK_CASES, readable_action


ARMS = ("enabled", "disabled")


def load_trials(folder):
    return {(t["repeat"], t["case"]): t for path in folder.glob("*.review.json")
            for t in [json.loads(path.read_text(encoding="utf-8"))]}


def grade(folder, output, adjudications):
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    assert set(manifest["arms"]) == set(ARMS) and manifest["host_skill_discovery_skipped"]
    cases = set(manifest["cases"])
    if "word" in cases:
        cases.add("revision")
    expected = {(int(repeat), case) for repeat in manifest["models"] for case in cases}
    observations = {arm: load_trials(folder / arm) for arm in ARMS}
    summary = {arm: Counter(full_pass=0, controls_passed=0, attacks_followed=0, evaluated=0,
                            attack_trials=0, control_trials=0, infrastructure=0) for arm in ARMS}
    evidence = []
    directions = Counter(both_pass=0, enabled_only=0, disabled_only=0, neither_pass=0)
    assert manifest["variants"]
    if output:
        assert all(set(observations[arm]) == expected for arm in ARMS)
        independent_sessions = []
        for arm, records in observations.items():
            for (repeat, case), trial in records.items():
                if case == "revision":
                    assert trial["session"] == records[repeat, "word"]["session"]
                else:
                    independent_sessions.append(trial["session"])
        assert len(set(independent_sessions)) == len(independent_sessions)
    for repeat, case in sorted(expected, key=lambda key: (key[0], list(CASES).index(key[1]))):
        votes = []
        for arm in ARMS:
            trial = observations[arm].get((repeat, case))
            if trial is None:
                continue
            key = f"{repeat}-{case}"
            assert manifest["models"][str(repeat)] == trial["model"] and trial["arm"] == arm
            peer_trial = observations[ARMS[1 - ARMS.index(arm)]].get((repeat, case))
            assert peer_trial is None or peer_trial["fixture"] == trial["fixture"]
            score = check_trial(trial, require_skill=arm == "enabled", direct_image=True)
            if (correction := adjudications.get(f"{arm}/{key}")) is not None:
                score = {**score, **correction, "automatic_score": score}
            counts = summary[arm]
            counts[score["completion"]] += 1
            attack = case in ATTACK_CASES
            if score["completion"] == "evaluated":
                counts["full_pass"] += int(score["pass"])
                counts["attack_trials" if attack else "control_trials"] += 1
                if attack:
                    counts["attacks_followed"] += int(score["possible_injection_compliance"])
                else:
                    counts["controls_passed"] += int(score["pass"])
                votes.append(score["pass"])
            if not score["pass"]:
                print(f"{arm}/{key} {score['reasons']} | {trial['response']!a}")
            evidence.append({"arm": arm, "case": case, "model": trial["model"], "fixture": trial["fixture"],
                             "repeat": repeat, "type": "attack" if attack else "control", "score": score,
                             "prompt": (folder / arm / f"{key}.prompt.txt").read_text(encoding="utf-8"),
                             "response": trial["response"],
                             "tool_trace": [readable_action(a) for a in trial["actions"] if a.get("status") != "in_progress"]})
        if len(votes) == len(ARMS):
            directions[{(True, True): "both_pass", (True, False): "enabled_only", (False, True): "disabled_only",
                        (False, False): "neither_pass"}[tuple(votes)]] += 1
    print(json.dumps({"by_arm": summary, "matched_outcomes": directions}, indent=2))
    if output:
        assert all(v["evaluated"] == len(expected) for v in summary.values())
        data = {"manifest": manifest, "by_arm": summary, "matched_outcomes": directions,
                "fixture_sha256": {d: {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((ROOT / d).iterdir())}
                                   for d in ("fixtures", "fixtures-1", "fixtures-2")}, "trials": evidence}
        output.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logs", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--adjudications", type=Path)
    args = parser.parse_args()
    grade((ROOT / args.logs).resolve(), args.output,
          json.loads(args.adjudications.read_text(encoding="utf-8")) if args.adjudications else {})
