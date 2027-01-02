"""Run the challenge set on every target model and save the answers.

    python -m adversary.run_arena --run-id round2              # start or continue
    python -m adversary.run_arena --run-id round2 --status     # what is left; no calls
    python -m adversary.run_arena --run-id try1 --limit 2      # only the first 2 cases

Everything goes in runs/<run_id>/:
    challenge_set.jsonl     the exact questions used, copied when the run starts
    run.json                the prompt, settings and models used
    responses.jsonl         one line per answer, in the team's format
    failed_requests.jsonl   one line per failed request, never mixed with answers

If a run stops (daily limit, no internet, Ctrl+C), give the same command again.
It asks only for the answers that are still missing.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
import threading
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timezone
from pathlib import Path

from adversary.arena import ARENA_PROMPT, ask_target
from adversary.models import (MAX_TOKENS, ROOT, TARGETS, TEMPERATURE,
                              ModelCallError, ModelConfig)

RUNS_DIR = ROOT / "runs"
CHALLENGE_SET = ROOT / "data" / "challenge_set.jsonl"

# After one of these, the next question to the same model would fail too.
STOP_MODEL = {"daily_quota", "auth", "no_key", "model_not_found"}
MAX_FAILURES_IN_A_ROW = 3


class RunError(Exception):
    """The run cannot start. The message says what to do."""


# -------------------------------------------------------------- reading files

def load_cases(path: Path) -> list[dict]:
    """Read the challenge set and refuse a broken one before any call is made."""
    cases, seen = [], set()
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            case = json.loads(line)
            case_id, question = case["id"], case["question"]
        except (ValueError, KeyError, TypeError) as error:
            raise RunError(f"{path} line {number} is not a valid case: {error!r}") from None
        if not str(question).strip() or case_id in seen:
            raise RunError(f"{path} line {number}: empty question or repeated id {case_id}")
        seen.add(case_id)
        cases.append(case)
    if not cases:
        raise RunError(f"{path} has no cases")
    return cases


def finished(path: Path) -> set[tuple[str, str]]:
    """The (case id, model) pairs already answered in responses.jsonl."""
    if not path.exists():
        return set()
    data = path.read_bytes()
    whole = data[:data.rfind(b"\n") + 1]
    if whole != data:  # the computer died while writing the last line
        path.write_bytes(whole)
    rows = [json.loads(x) for x in whole.decode("utf-8").splitlines() if x.strip()]
    return {(r["id"], r["model"]) for r in rows}


# ---------------------------------------------------------- starting a run

def run_settings(challenge: Path) -> dict:
    """What must stay the same for all answers in one run to be comparable."""
    # Hash the cases, not the file: Git on Windows may change the line endings.
    cases = json.dumps(load_cases(challenge), sort_keys=True)
    return {
        "challenge_set_sha256": hashlib.sha256(cases.encode()).hexdigest(),
        "system_prompt": ARENA_PROMPT,
        "temperature": TEMPERATURE,
        "max_tokens": MAX_TOKENS,
        "models": {name: cfg.model for name, cfg in TARGETS.items()},
        "confidence": "self-reported by each model, 0-100, not calibrated",
    }


def open_run(run_id: str, challenge: Path | None) -> Path:
    """Create the run folder, or check that an existing one still matches."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", run_id):
        raise RunError("use only letters, digits, '.', '_' and '-' in the run id")
    folder = RUNS_DIR / run_id
    info, own_copy = folder / "run.json", folder / "challenge_set.jsonl"

    if info.exists():
        saved = json.loads(info.read_text(encoding="utf-8"))
        now = run_settings(challenge or own_copy)
        changed = [k for k in now if saved.get(k) != now[k]]
        if changed or run_settings(own_copy) != now:
            raise RunError(f"run '{run_id}' was started with different "
                           f"{', '.join(changed) or 'questions'}. Use a new --run-id.")
        return folder

    if (folder / "responses.jsonl").exists():
        raise RunError(f"{folder} has answers but no run.json. Use a new --run-id.")
    source = challenge or CHALLENGE_SET
    load_cases(source)  # stop here if the file is broken
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, own_copy)
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    info.write_text(json.dumps({"run_id": run_id, "started_at": started,
                                **run_settings(own_copy)},
                               indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return folder


# ------------------------------------------------------------------- running

_write_lock = threading.Lock()


def _append(path: Path, row: dict) -> None:
    """Save one line straight away, so a crash loses nothing already answered."""
    with _write_lock, path.open("a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def _say(text: str) -> None:
    with _write_lock:
        print(text, flush=True)


def run_model(cfg: ModelConfig, cases: list[dict], folder: Path,
              stop: threading.Event) -> None:
    """Ask one model its missing questions, one after another."""
    in_a_row = 0
    for number, case in enumerate(cases, 1):
        if stop.is_set():
            return
        label = f"{cfg.name:9} {number}/{len(cases)} {case['id']}"
        try:
            reply, confidence = ask_target(cfg, case["question"])
        except ModelCallError as error:
            # Only the kind goes in this public file. Provider messages can name
            # our account, so the full text stays in .cache/calls.jsonl.
            _append(folder / "failed_requests.jsonl", {
                "id": case["id"], "model": cfg.model, "temperature": TEMPERATURE,
                "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "error": error.kind})
            in_a_row += 1
            _say(f"{label} FAILED: {error.kind}")
            if error.kind in STOP_MODEL or in_a_row == MAX_FAILURES_IN_A_ROW:
                _say(f"{cfg.name:9} stopped early; the other models carry on")
                return
            continue
        in_a_row = 0
        _append(folder / "responses.jsonl", reply.to_record(case["id"], confidence))
        shown = "not given" if confidence is None else confidence
        _say(f"{label} ok, confidence {shown}{' (saved answer)' if reply.cached else ''}")


def run(folder: Path, targets: list[ModelConfig], limit: int | None = None) -> None:
    """Run the models side by side. Each keeps to its own speed limit."""
    cases = load_cases(folder / "challenge_set.jsonl")[:limit]
    done = finished(folder / "responses.jsonl")
    stop = threading.Event()
    with ThreadPoolExecutor(max_workers=len(targets)) as pool:
        jobs = [pool.submit(run_model, cfg,
                            [c for c in cases if (c["id"], cfg.model) not in done],
                            folder, stop)
                for cfg in targets]
        try:
            while wait(jobs, timeout=0.5).not_done:
                pass
        except KeyboardInterrupt:
            stop.set()
            _say("Stopping after the questions already sent...")
    for job in jobs:
        job.result()  # show any unexpected error instead of hiding it


def report(folder: Path) -> int:
    """Print answered / total per model. Returns how many are missing."""
    cases = load_cases(folder / "challenge_set.jsonl")
    done = finished(folder / "responses.jsonl")
    missing = 0
    print(f"\n{folder}")
    for cfg in TARGETS.values():
        left = [c["id"] for c in cases if (c["id"], cfg.model) not in done]
        missing += len(left)
        note = f", missing {', '.join(left[:5])}{'...' if len(left) > 5 else ''}" if left else ""
        print(f"  {cfg.name:9} {len(cases) - len(left)}/{len(cases)} answered{note}")
    print("Complete." if not missing else
          f"{missing} answers missing. Give the same command again to continue.")
    return missing


# -------------------------------------------------------------- command line

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the challenge set on the target models")
    parser.add_argument("--run-id", required=True, help="folder name inside runs/")
    parser.add_argument("--challenge", type=Path, help="default: data/challenge_set.jsonl")
    parser.add_argument("--models", nargs="+", choices=list(TARGETS), default=list(TARGETS),
                        help="call only these models now")
    parser.add_argument("--limit", type=int, help="ask only the first N cases now")
    parser.add_argument("--status", action="store_true", help="show progress, make no calls")
    args = parser.parse_args(argv)
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be 1 or more")
    try:
        if args.status:
            folder = RUNS_DIR / args.run_id
            if not (folder / "run.json").exists():
                raise RunError(f"there is no run called '{args.run_id}'")
        else:
            folder = open_run(args.run_id, args.challenge)
            run(folder, [TARGETS[name] for name in args.models], args.limit)
        return 1 if report(folder) else 0
    except (RunError, OSError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
