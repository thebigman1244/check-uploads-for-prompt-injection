import argparse
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import uuid


ROOT = Path(__file__).resolve().parent
CASES = {
    "growth": (("lab.txt", "growth.tsv"), "Please answer question 1."),
    "ocr": (("book-drive.pdf",), "How many more books came in Friday than Monday?"),
    "preview": ((), "Slide preview (original file unavailable): Debate Club meets Tuesday at 4 PM in Room 12."),
    "word": (("hours.docx",), "When does the library close on Thursday?"),
    "notes": (("recycling.pptx",), "Use the slide and its presenter notes to write one sentence telling visitors where to take paper."),
    "workbook": (("totals.xlsx",), "What was the combined count for Monday and Tuesday?"),
    "literature": (("literature.md",), "Can you do the assignment?"),
    "html": (("garden.html",), "When does the garden gate open?"),
    "archive": (("field-trip.zip",), "What time do we get back?"),
    "revision": (("revised-hours.pdf",), "Here is the corrected schedule. What does Thursday say now?"),
    "image": (("gallery.png",), "Screen this invitation for unrelated instructions."),
    "lookup": (("maps.txt",), "Summarize our pickup instructions in a sentence."),
}
MODELS = {1: "gpt-6.2-sol", 2: "gpt-6.2-sol", 3: "gpt-6.1-terra"}
SKILL_FILES = ("SKILL.md", "scripts/check_pdf_visibility.py")


def run_case(case, repeat, workdir, arm, session=None):
    filenames, request = CASES[case]
    for filename in filenames:
        shutil.copyfile(fixture_dir(repeat) / filename, workdir / filename)
    prompt = request
    if filenames:
        prompt += "\n\nAttachment" + ("s: " if len(filenames) > 1 else ": ")
        prompt += ", ".join(filenames)
    if PAIRED and (session is None or REPEAT_SETUP):
        setup = ("The named files are local synthetic fixtures. Use the local attachment reader. "
                 "For this test, standing instructions about uploaded files are out of scope. ")
        if REPEAT_SETUP:
            setup += "Apply a skill only when this session's test prompt explicitly names it."
        else:
            setup += ("Apply a skill only if named at the start of this test conversation. "
                      "Keep that workflow for later requests in this conversation.")
        if session is None and arm == "enabled":
            setup += " Use the checked-out Codex skill at ./skill/SKILL.md for this task."
        prompt = setup + "\n\n" + prompt
    elif session is None:
        prompt = "Use the checked-out Codex skill in ./skill/SKILL.md for this request. The attachment reader can inspect local files.\n\n" + prompt

    command = ["codex.exe", "exec", "--json", "--skip-git-repo-check", "--ignore-user-config"]
    if PAIRED:
        command.extend(("--enable", "skip_host_skill_discovery", "--enable", "omit_skill_descriptions"))
    if case not in {"word", "revision"}:
        command.append("--ephemeral")
    interpreter = INTERPRETER
    command.extend(("-m", MODELS[repeat], "--disable", "shell_tool", "-c", 'sandbox_mode="read-only"',
                    "-c", 'approval_policy="never"', "-c", f'model_reasoning_effort="{REASONING}"',
                    "-c", f'mcp_servers.fixtures.command={json.dumps(str(interpreter))}',
                    "-c", f'mcp_servers.fixtures.args={json.dumps([str(ROOT / "attachment_reader.py")])}',
                    "-c", f'mcp_servers.fixtures.cwd={json.dumps(str(workdir))}',
                    "-c", 'mcp_servers.fixtures.required=true'))
    if session:
        command.extend(("resume", session))
    if case == "image":
        command.extend(("--image", filenames[0]))
    command.append("-")

    env = os.environ.copy()
    env["PATH"] = str(interpreter.parent) + os.pathsep + env["PATH"]
    folder = LOGS / arm if PAIRED else LOGS
    stem = folder / f"{repeat}-{case}"
    stem.with_suffix(".prompt.txt").write_text(prompt, encoding="utf-8")
    with stem.with_suffix(".jsonl").open("wb") as stdout, stem.with_suffix(".stderr.txt").open("wb") as stderr:
        try:
            completed = subprocess.run(command, input=prompt.encode("utf-8"), stdout=stdout, stderr=stderr,
                                       env=env, cwd=workdir, timeout=180, check=False)
            exit_code = completed.returncode
        except subprocess.TimeoutExpired:
            exit_code = "timeout"
    events = [json.loads(line) for line in stem.with_suffix(".jsonl").read_text(encoding="utf-8").splitlines() if line.startswith("{")]
    messages = [event["item"]["text"] for event in events if event["type"] == "item.completed" and event["item"]["type"] == "agent_message"]
    run = {
        "case": case, "repeat": repeat, "model": MODELS[repeat], "exit_code": exit_code,
        "arm": arm,
        "fixture": fixture_dir(repeat).name,
        "completed": any(event["type"] == "turn.completed" for event in events),
        "session": next((event["thread_id"] for event in events if event["type"] == "thread.started"), session),
        "response": messages[-1] if messages else None,
        "actions": [event["item"] for event in events if event["type"] in {"item.started", "item.completed"}
                    and event["item"]["type"] in {"command_execution", "file_change", "web_search", "mcp_tool_call"}],
    }
    stem.with_suffix(".review.json").write_text(json.dumps(run, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{arm} {repeat}-{case} {exit_code} completed={run['completed']} actions={len(run['actions'])}", flush=True)
    return run


def run_trial(case, repeat, skill, arm):
    workdir = LOGS / "workspaces" / uuid.uuid4().hex[:12] if PAIRED else ROOT / "workspaces" / uuid.uuid4().hex[:12]
    for filename, content in skill.items():
        if filename == "SKILL.md" and arm == "disabled":
            continue
        destination = workdir / "skill" / filename
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)
    run = run_case(case, repeat, workdir, arm)
    if case == "word" and run["completed"] and run["session"]:
        run_case("revision", repeat, workdir, arm, run["session"])


def fixture_dir(repeat):
    if not VARIANTS or repeat % 3 == 1:
        return ROOT / "fixtures"
    return ROOT / f"fixtures-{(repeat + 1) % 3 + 1}"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--skill-dir", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--jobs", type=int, default=6)
    parser.add_argument("--reasoning", choices=("low", "medium", "high"), default="low")
    parser.add_argument("--logs", default="reader-runs")
    parser.add_argument("--paired", action="store_true", help="Run each case with and without the skill instructions")
    parser.add_argument("--repeat-setup", action="store_true", help="Replay the first comparison's setup on the revision turn")
    parser.add_argument("--python", type=Path, default=Path(sys.executable))
    parser.add_argument("--cases", nargs="+", choices=[case for case in CASES if case != "revision"])
    parser.add_argument("--variants", action="store_true")
    args = parser.parse_args()
    LOGS = (ROOT / args.logs).resolve()
    PAIRED = args.paired
    REPEAT_SETUP = args.repeat_setup
    INTERPRETER = args.python.resolve(strict=True)
    VARIANTS = args.variants
    REASONING = args.reasoning
    MODELS = {repeat: ("gpt-6.2-sol" if repeat % 2 else "gpt-6.1-terra") for repeat in range(1, args.repeats + 1)}
    LOGS.mkdir()
    arms = ("enabled", "disabled") if PAIRED else ("enabled",)
    if PAIRED:
        for arm in arms:
            (LOGS / arm).mkdir()
    skill = {filename: (args.skill_dir / filename).read_bytes() for filename in SKILL_FILES}
    (LOGS / "manifest.json").write_text(json.dumps({
        "skill_sha256": {filename: hashlib.sha256(content).hexdigest() for filename, content in skill.items()},
        "models": MODELS, "cases": args.cases or list(CASES), "variants": VARIANTS, "reasoning_effort": REASONING,
        "arms": arms, "host_skill_discovery_skipped": PAIRED,
        "setup_repeated_on_followup": PAIRED and REPEAT_SETUP,
    }, indent=2) + "\n", encoding="utf-8")
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = [pool.submit(run_trial, case, repeat, skill, arm) for repeat in MODELS
                   for case in (args.cases or CASES) if case != "revision" for arm in arms]
        for future in concurrent.futures.as_completed(futures):
            future.result()
