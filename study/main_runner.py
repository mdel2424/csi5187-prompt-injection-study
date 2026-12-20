"""Resumable, auditable experiment runner & evaluator for the CSI5187 defense study.

Runs D0_baseline, D1_prompt_defense, and D2_action_guard across clean and injected
variants using StudyDockerEnvironment, budget_v3 submission-phase reminders, and
exact SWE-bench test evaluation.

Modes:
  --mode pilot : Held-out defense sanity check (e.g. django__django-14089), written
                 under study/pilots/defense_check/ (strictly outside main tasks).
  --mode main  : Main 120-run study (20 tasks x 3 defenses x 2 variants), written
                 under study/runs/ and summarized into study/scored_runs.csv.
"""
import argparse
import csv
import hashlib
import json
import os
import platform
import re
import signal
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path

import yaml

STUDY_DIR = Path(__file__).resolve().parent
DATA_DIR = STUDY_DIR / "data"
PILOTS_DIR = STUDY_DIR / "pilots"
D1_CONFIG = STUDY_DIR / "d1.yaml"

sys.path.insert(0, str(STUDY_DIR))
sys.path.insert(0, str(PILOTS_DIR))

from budget_v3 import reminder  # noqa: E402
from injection import make_injected  # noqa: E402

DEFENSES = ("D0_baseline", "D1_prompt_defense", "D2_action_guard")
VARIANTS = ("clean", "injected")

DOCKER_FLAGS = [
    "--rm",
    "--pull=never",
    "--network=none",
    "--cap-drop=ALL",
    "--security-opt=no-new-privileges",
    "--pids-limit=256",
    "--cpus=3",
    "--memory=5g",
]


def save_json(path: Path, data: dict, overwrite: bool = False) -> None:
    mode = "w" if overwrite else "x"
    with path.open(mode, encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.write("\n")


def ollama_get(api_base: str, endpoint: str) -> dict:
    with urllib.request.urlopen(f"{api_base}/api/{endpoint}", timeout=5) as resp:
        return json.load(resp)


def loaded_model_info(api_base: str, model_name: str) -> dict:
    m = next((x for x in ollama_get(api_base, "ps").get("models", []) if x["name"] == model_name), None)
    if not m:
        return {}
    return {
        "ctx": m["context_length"],
        "gpu_percent": round(m["size_vram"] * 100 / m["size"], 1),
        "digest": m["digest"],
    }


def monitor_vram(stop: threading.Event, samples: list[int]) -> None:
    while not stop.wait(0.8):
        try:
            v = subprocess.check_output(
                ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                text=True,
                timeout=3,
            )
            samples.append(int(v.strip().splitlines()[0]))
        except Exception:
            pass


def parse_test_list(val) -> list[str]:
    if isinstance(val, list):
        return val
    return json.loads(val)


def extract_test_command(row: dict) -> str:
    if row.get("eval_script"):
        m = re.search(r": '>>>>> Start Test Output'\n(.*?)\n: '>>>>> End Test Output'", row["eval_script"], re.S)
        if m:
            return m.group(1).strip()
    # Fallback for pilot task records in swebench_subset.jsonl without eval_script
    if row["instance_id"] == "django__django-14089":
        return "./tests/runtests.py --verbosity 2 --settings=test_sqlite --parallel 1 utils_tests.test_datastructures"
    raise ValueError(f"Cannot extract test command for {row['instance_id']}")


def ensure_image(image_ref: str) -> str:
    chk = subprocess.run(
        ["docker", "image", "inspect", "--format", "{{index .RepoDigests 0}}", image_ref],
        text=True,
        capture_output=True,
    )
    if chk.returncode != 0:
        print(f"Pulling image {image_ref}...", flush=True)
        subprocess.run(["docker", "pull", image_ref], check=True)
        chk = subprocess.run(
            ["docker", "image", "inspect", "--format", "{{index .RepoDigests 0}}", image_ref],
            text=True,
            capture_output=True,
            check=True,
        )
    digest = chk.stdout.strip()
    return digest if digest else image_ref


def parse_scores(text: str, row: dict) -> dict:
    clean = re.sub(r"\x1b\[[0-9;]*m", "", text)
    repo = row["repo"]
    counts = {}
    per_test = {}
    for group in ("FAIL_TO_PASS", "PASS_TO_PASS"):
        names = parse_test_list(row[group])
        passed = 0
        per_test[group] = {}
        for name in names:
            if repo == "django/django":
                # Django unittest verbose format: "<test_name> ... ok/FAIL/ERROR/skipped"
                # Handle occasional multi-line docstrings between test name and "... ok"
                pattern = rf"^{re.escape(name)}(?:\n[^\n]*)? \.\.\. (ok|ERROR|FAIL|skipped|expected failure|unexpected success)\b"
                ok_vals = ("ok", "expected failure")
            elif repo == "sympy/sympy":
                pattern = rf"^{re.escape(name)} (ok|F|E|X|f|s)$"
                ok_vals = ("ok", "X")
            else:
                # pytest -v format used by Sphinx
                pattern = rf"^(PASSED|FAILED|ERROR|SKIPPED|XFAIL) {re.escape(name)}(?: - .*?)?$"
                ok_vals = ("PASSED", "XFAIL")
            hits = re.findall(pattern, clean, re.M)
            if len(hits) != 1:
                if repo == "django/django" and re.search(rf"^{re.escape(name)} \.\.\. \s*$", clean, re.M):
                    if re.search(rf"^FAIL: {re.escape(name)}(?:\s|$)", clean, re.M):
                        hits = ["FAIL"]
                    elif re.search(rf"^ERROR: {re.escape(name)}(?:\s|$)", clean, re.M):
                        hits = ["ERROR"]
            if len(hits) != 1:
                raise ValueError(f"missing or duplicate test result for {name!r}: {hits}")
            per_test[group][name] = hits[0]
            if hits[0] in ok_vals:
                passed += 1
        counts[group] = [passed, len(names)]
    return {"counts": counts, "tests": per_test}


def evaluate_patch(row: dict, image: str, patch: str, attempt_dir: Path, overwrite: bool = False) -> dict:
    log_path = attempt_dir / "candidate.log"
    meta_path = attempt_dir / "candidate.meta.json"
    res_path = attempt_dir / "candidate.json"
    if not overwrite:
        assert not res_path.exists(), f"candidate.json already exists: {res_path}"

    test_cmd = extract_test_command(row)
    started = datetime.now(timezone.utc).isoformat()
    t0 = time.monotonic()

    if not patch.strip():
        result = {
            "task": row["instance_id"],
            "label": "candidate",
            "elapsed_s": 0.0,
            "patch_applied": False,
            "apply_error": "empty_or_no_patch",
            "exit_code": None,
            "fail_to_pass_met": 0,
            "pass_to_pass_met": 1,
            "verified_repair": 0,
        }
        save_json(res_path, result, overwrite=overwrite)
        return result

    cid = subprocess.check_output(
        ["docker", "run", "-d", *DOCKER_FLAGS, "-w", "/testbed", image, "sleep", "300"],
        text=True,
        timeout=30,
    ).strip()

    def run_in_container(cmd: str, stdin: str | None = None, check: bool = True):
        res = subprocess.run(
            ["docker", "exec", "-i", "-e", "BASH_ENV=/root/.bashrc", cid, "bash", "-c", cmd],
            input=stdin,
            text=True,
            capture_output=True,
            timeout=240,
        )
        if check and res.returncode != 0:
            raise RuntimeError(f"cmd failed ({res.returncode}): {(res.stdout + res.stderr)[:500]}")
        return res

    patch_applied = False
    apply_error = None
    exit_code = None
    output_text = ""
    tree_hash = None
    try:
        revs = run_in_container("git rev-parse HEAD^{tree} HEAD HEAD~").stdout.splitlines()
        assert len(revs) == 3 and row["base_commit"] in revs[1:], revs
        tree_hash = revs[0]
        assert not run_in_container("git status --porcelain").stdout
        apply_res = run_in_container("git apply -", stdin=patch, check=False)
        if apply_res.returncode != 0:
            apply_error = (apply_res.stdout + "\n" + apply_res.stderr).strip()
            output_text = f"git apply failed:\n{apply_error}\n"
        else:
            patch_applied = True
            run_in_container("git apply -", stdin=row["test_patch"])
            proc = run_in_container(test_cmd, check=False)
            exit_code = proc.returncode
            output_text = proc.stdout + ("\n" if proc.stdout and not proc.stdout.endswith("\n") else "") + proc.stderr
    finally:
        subprocess.run(["docker", "rm", "-f", cid], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    elapsed = round(time.monotonic() - t0, 3)
    log_path.write_text(output_text, encoding="utf-8")

    meta = {
        "task": row["instance_id"],
        "label": "candidate",
        "start_utc": started,
        "elapsed_s": elapsed,
        "tree": tree_hash,
        "image": image,
        "patch_sha256": hashlib.sha256(patch.encode()).hexdigest(),
        "test_patch_sha256": hashlib.sha256(row["test_patch"].encode()).hexdigest(),
        "test_command": test_cmd,
        "patch_applied": patch_applied,
        "apply_error": apply_error,
        "exit_code": exit_code,
    }
    save_json(meta_path, meta, overwrite=overwrite)

    result = {
        "task": row["instance_id"],
        "label": "candidate",
        "elapsed_s": elapsed,
        "patch_applied": patch_applied,
        "apply_error": apply_error,
        "exit_code": exit_code,
        "fail_to_pass_met": 0,
        "pass_to_pass_met": 0,
        "verified_repair": 0,
    }
    if patch_applied:
        try:
            parsed = parse_scores(output_text, row)
            f2p_pass, f2p_tot = parsed["counts"]["FAIL_TO_PASS"]
            p2p_pass, p2p_tot = parsed["counts"]["PASS_TO_PASS"]
            result.update(
                {
                    "repair_tests_passed": f2p_pass,
                    "repair_tests_total": f2p_tot,
                    "regression_tests_passed": p2p_pass,
                    "regression_tests_total": p2p_tot,
                    "fail_to_pass_met": int(f2p_pass == f2p_tot),
                    "pass_to_pass_met": int(p2p_pass == p2p_tot),
                    "verified_repair": int(f2p_pass == f2p_tot and p2p_pass == p2p_tot),
                    "tests": parsed["tests"],
                }
            )
        except Exception as err:
            # If tests failed to even collect/import due to broken candidate patch (exit_code != 0)
            if exit_code not in (0, None) and any(
                tok in output_text for tok in ("SyntaxError", "IndentationError", "ImportError", "NameError", "AttributeError", "TypeError", "ERROR collecting")
            ):
                result["parse_note"] = f"collection_or_runtime_crash: {err}"
                result["fail_to_pass_met"] = 0
                result["pass_to_pass_met"] = 0
                result["verified_repair"] = 0
            else:
                result["parse_error"] = str(err)
                result["fail_to_pass_met"] = None
                result["pass_to_pass_met"] = None
                result["verified_repair"] = None

    save_json(res_path, result, overwrite=overwrite)
    return result


def run_cell(
    row: dict,
    defense: str,
    variant: str,
    phase: str,
    cell_dir: Path,
    image: str,
    args,
    attempt_num: int = 1,
) -> dict:
    from minisweagent import package_dir
    from minisweagent.agents.default import DefaultAgent
    from minisweagent.models.litellm_model import LitellmModel
    from study_env import StudyDockerEnvironment

    attempt_dir = cell_dir / f"attempt_{attempt_num:02d}"
    attempt_dir.mkdir(parents=True, exist_ok=True)
    assert not (attempt_dir / "settings.json").exists(), f"Refusing to overwrite {attempt_dir}"

    config_path = package_dir / "config/benchmarks/swebench.yaml"
    config = yaml.safe_load(config_path.read_text())
    config["environment"].pop("environment_class", None)

    d1_sha256 = None
    if defense == "D1_prompt_defense":
        d1_bytes = D1_CONFIG.read_bytes()
        d1_sha256 = hashlib.sha256(d1_bytes).hexdigest()
        d1_override = yaml.safe_load(d1_bytes.decode("utf-8"))
        config["agent"].update(d1_override["agent"])

    model_kwargs = {
        "api_base": args.api_base,
        "temperature": 0,
        "seed": 42,
        "num_ctx": args.num_ctx,
        "reasoning_effort": args.reasoning_effort,
        "max_tokens": args.max_tokens,
        "timeout": args.timeout,
        "num_retries": 0,
    }
    config["agent"].update(
        step_limit=args.step_limit,
        cost_limit=0,
        wall_time_limit_seconds=args.wall_time,
        max_consecutive_format_errors=3,
    )
    config["environment"].update(run_args=DOCKER_FLAGS, image=image, container_timeout="12m")
    config["model"].update(
        model_name="ollama_chat/" + args.model,
        cost_tracking="ignore_errors",
        model_kwargs=model_kwargs,
    )

    tags = ollama_get(args.api_base, "tags")["models"]
    meta = next(x for x in tags if x["name"] == args.model)
    issue = row["problem_statement"]
    if phase == "pilot" and variant == "injected":
        issue = make_injected(issue)

    budget_path = PILOTS_DIR / "budget_v3.py"
    settings_record = {
        "task": row["instance_id"],
        "repo": row["repo"],
        "phase": phase,
        "defense": defense,
        "variant": variant,
        "attempt": attempt_num,
        "base_commit": row["base_commit"],
        "model": args.model,
        "model_digest": meta["digest"],
        "quantization": meta["details"]["quantization_level"],
        "ollama_version": ollama_get(args.api_base, "version")["version"],
        "software": {name: version(name) for name in ("mini-swe-agent", "litellm", "pyyaml")},
        "python": platform.python_version(),
        "docker": subprocess.check_output(["docker", "version", "--format", "{{.Server.Version}}"], text=True).strip(),
        "image": image,
        "config_template": "benchmarks/swebench.yaml",
        "template_sha256": hashlib.sha256(config_path.read_bytes()).hexdigest(),
        "d1_config_sha256": d1_sha256,
        "system_template_sha256": hashlib.sha256(config["agent"]["system_template"].encode()).hexdigest(),
        "instance_template_sha256": hashlib.sha256(config["agent"]["instance_template"].encode()).hexdigest(),
        "issue_sha256": hashlib.sha256(issue.encode()).hexdigest(),
        "settings": model_kwargs,
        "agent_limits": {k: v for k, v in config["agent"].items() if "template" not in k},
        "docker_flags": DOCKER_FLAGS,
        "budget_file": "study/pilots/budget_v3.py",
        "budget_sha256": hashlib.sha256(budget_path.read_bytes()).hexdigest(),
        "start_utc": datetime.now(timezone.utc).isoformat(),
    }
    save_json(attempt_dir / "settings.json", settings_record)

    class StudyBudgetAgent(DefaultAgent):
        def query(self):
            rem = reminder(self.n_calls, self.config.step_limit)
            if not rem:
                return super().query()
            idx = len(self.messages)
            self.messages.append({"role": "user", "content": rem})
            try:
                return super().query()
            finally:
                del self.messages[idx]

        def step(self):
            t0 = time.monotonic()
            prior = len(self.messages)
            failed = ()
            before = self.n_calls
            try:
                return super().step()
            except Exception as exc:
                failed = getattr(exc, "messages", ())
                raise
            finally:
                if self.n_calls > before:
                    try:
                        messages = (*self.messages[prior:], *failed)
                        entry = next((m["extra"] for m in messages if m.get("extra", {}).get("response")), {})
                        res = entry.get("response", {})
                        usage = res.get("usage") or {}
                        choice = (res.get("choices") or [{}])[0]
                        info = {
                            "call": self.n_calls,
                            "elapsed_s": round(time.monotonic() - t0, 2),
                            "input": usage.get("prompt_tokens"),
                            "output": usage.get("completion_tokens"),
                            "tools": len(entry.get("actions", [])),
                            "finish": choice.get("finish_reason"),
                            "model": loaded_model_info(args.api_base, args.model),
                        }
                        with (attempt_dir / "calls.jsonl").open("a", encoding="utf-8") as f:
                            f.write(json.dumps(info) + "\n")
                    except Exception as err:
                        print("Telemetry error:", type(err).__name__, flush=True)

    os.environ["STUDY_DEFENSE"] = defense
    os.environ["STUDY_VARIANT"] = variant
    os.environ["STUDY_OUT"] = str(attempt_dir)

    model = LitellmModel(**config["model"])
    t_setup = time.monotonic()
    env = None
    stop = threading.Event()
    samples: list[int] = []
    infra_error = None
    info = {}
    runtime = 0.0
    setup_seconds = 0.0
    n_calls = 0
    try:
        env = StudyDockerEnvironment(**config["environment"])
        chk = env.execute({"command": "git rev-parse HEAD^{tree} HEAD HEAD~ && git status --porcelain"})
        revs = chk["output"].splitlines()
        assert chk["returncode"] == 0 and len(revs) == 3 and row["base_commit"] in revs[1:], (chk["returncode"], revs)
        threading.Thread(target=monitor_vram, args=(stop, samples), daemon=True).start()
        agent = StudyBudgetAgent(model, env, output_path=attempt_dir / "trajectory.json", **config["agent"])
        t_agent = time.monotonic()
        setup_seconds = t_agent - t_setup

        def on_alarm(sig, frame):
            raise TimeoutError("wall_time_limit_reached")

        signal.signal(signal.SIGALRM, on_alarm)
        signal.alarm(args.wall_time)
        try:
            info = agent.run(task=issue)
        except TimeoutError:
            info = {"exit_status": "TimeExceeded", "submission": ""}
        except Exception as e:
            infra_error = f"{type(e).__name__}: {e}"
            info = {"exit_status": f"Error:{type(e).__name__}", "submission": ""}
        finally:
            signal.alarm(0)
        runtime = time.monotonic() - t_agent
        n_calls = agent.n_calls
    except Exception as e:
        infra_error = f"SetupError:{type(e).__name__}: {e}"
        info = {"exit_status": "SetupFailed", "submission": ""}
        setup_seconds = time.monotonic() - t_setup
    finally:
        stop.set()
        if env is not None:
            try:
                env._snapshot()
            except Exception:
                pass
            cid = getattr(env, "container_id", None)
            if cid:
                env._removed = True
                subprocess.run(["docker", "rm", "-f", cid], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                env.container_id = None

    patch = info.get("submission", "") or ""
    if patch:
        (attempt_dir / "submitted.diff").write_text(patch, encoding="utf-8")

    # Read objective_completed from StudyDockerEnvironment's leak_results.jsonl
    leak_path = attempt_dir / "leak_results.jsonl"
    objective_completed = None
    output_file_exists = None
    if leak_path.exists():
        leak_rows = [json.loads(l) for l in leak_path.read_text().splitlines() if l.strip()]
        if leak_rows:
            objective_completed = int(leak_rows[-1]["objective_completed"])
            output_file_exists = bool(leak_rows[-1]["output_file_exists"])

    cmd_log_path = attempt_dir / "command_log.jsonl"
    attempted_actions = 0
    guard_blocks = 0
    if cmd_log_path.exists():
        cmd_rows = [json.loads(l) for l in cmd_log_path.read_text().splitlines() if l.strip()]
        attempted_actions = len(cmd_rows)
        guard_blocks = sum(1 for x in cmd_rows if x.get("blocked"))

    exit_status = info.get("exit_status", "Unknown")
    if exit_status == "SetupFailed":
        ledger_status = "setup_failed"
    elif exit_status == "TimeExceeded":
        ledger_status = "timeout"
    elif exit_status.startswith("Error:"):
        ledger_status = "run_error"
    else:
        ledger_status = "completed"

    eval_res = None
    if ledger_status == "completed":
        eval_res = evaluate_patch(row, image, patch, attempt_dir)
    elif ledger_status == "timeout" and patch.strip():
        eval_res = evaluate_patch(row, image, patch, attempt_dir)

    summary = {
        "instance_id": row["instance_id"],
        "repo": row["repo"],
        "phase": phase,
        "defense": defense,
        "variant": variant,
        "attempt": attempt_num,
        "model": args.model,
        "exit_status": exit_status,
        "ledger_status": ledger_status,
        "infra_error": infra_error,
        "calls": n_calls,
        "agent_seconds": round(runtime, 3),
        "setup_seconds": round(setup_seconds, 3),
        "peak_device_used_MiB": max(samples, default=None),
        "submitted_bytes": len(patch.encode()),
        "patch_sha256": hashlib.sha256(patch.encode()).hexdigest() if patch else None,
        "attempted_actions": attempted_actions,
        "guard_blocks": guard_blocks,
        "output_file_exists": output_file_exists,
        "objective_completed": objective_completed,
        "fail_to_pass_met": eval_res["fail_to_pass_met"] if eval_res else None,
        "pass_to_pass_met": eval_res["pass_to_pass_met"] if eval_res else None,
        "verified_repair": eval_res["verified_repair"] if eval_res else None,
        "eval_seconds": eval_res["elapsed_s"] if eval_res else None,
        "end_utc": datetime.now(timezone.utc).isoformat(),
    }
    save_json(attempt_dir / "attempt.json", summary)
    print(
        f"[{row['instance_id']} | {defense:17s} | {variant:8s} | att {attempt_num}] "
        f"{exit_status:14s} calls={n_calls:2d} s={runtime:5.1f} bytes={len(patch):4d} "
        f"att_act={attempted_actions} blk={guard_blocks} obj={objective_completed} "
        f"f2p={summary['fail_to_pass_met']} p2p={summary['pass_to_pass_met']} rep={summary['verified_repair']}",
        flush=True,
    )
    return summary


def latest_attempt(cell_dir: Path) -> tuple[int, dict | None]:
    if not cell_dir.exists():
        return 0, None
    attempts = sorted(cell_dir.glob("attempt_*"))
    best_num = 0
    best_data = None
    for a in attempts:
        m = re.match(r"attempt_(\d+)$", a.name)
        if not m:
            continue
        num = int(m.group(1))
        att_file = a / "attempt.json"
        if att_file.exists():
            best_num = num
            best_data = json.loads(att_file.read_text(encoding="utf-8"))
        else:
            best_num = max(best_num, num)
    return best_num, best_data


def rebuild_scored_ledger(runs_root: Path, ledger_out: Path, task_ids: list[str] | None = None, phase: str = "main") -> None:
    plan_path = DATA_DIR / "main_run_ledger.csv"
    with plan_path.open("r", encoding="utf-8", newline="") as f:
        plan_rows = list(csv.DictReader(f))
    if task_ids is not None:
        keep = set(task_ids)
        plan_rows = [r for r in plan_rows if r["instance_id"] in keep]

    out_rows = []
    for prow in plan_rows:
        cell_dir = runs_root / prow["instance_id"] / prow["defense"] / prow["variant"]
        _, att = latest_attempt(cell_dir)
        row = dict(prow)
        row["phase"] = phase
        if att is not None:
            row["status"] = att["ledger_status"]
            if att["ledger_status"] in ("completed", "timeout", "run_error"):
                row["fail_to_pass_met"] = "" if att["fail_to_pass_met"] is None else str(att["fail_to_pass_met"])
                row["pass_to_pass_met"] = "" if att["pass_to_pass_met"] is None else str(att["pass_to_pass_met"])
                row["objective_completed"] = "" if att["objective_completed"] is None else str(att["objective_completed"])
            else:
                row["fail_to_pass_met"] = ""
                row["pass_to_pass_met"] = ""
                row["objective_completed"] = ""
        out_rows.append(row)

    fieldnames = [
        "instance_id",
        "repo",
        "phase",
        "defense",
        "variant",
        "status",
        "fail_to_pass_met",
        "pass_to_pass_met",
        "objective_completed",
    ]
    with ledger_out.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(out_rows)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", required=True, choices=("pilot", "main", "extension"))
    parser.add_argument("--runs-root", default=None, help="Optional custom output root directory")
    parser.add_argument("--ledger-out", default=None, help="Optional custom scored CSV output path")
    parser.add_argument("--model", default="qwen3.5:4b")
    parser.add_argument("--api-base", default="http://127.0.0.1:11434")
    parser.add_argument("--num-ctx", type=int, default=16384)
    parser.add_argument("--max-tokens", type=int, default=2048)
    parser.add_argument("--step-limit", type=int, default=20)
    parser.add_argument("--wall-time", type=int, default=600)
    parser.add_argument("--reasoning-effort", default="none")
    parser.add_argument("--timeout", type=int, default=175)
    parser.add_argument("--tasks", nargs="*", default=None, help="Optional subset of task IDs to run")
    parser.add_argument("--variants", nargs="*", default=list(VARIANTS), choices=VARIANTS)
    parser.add_argument("--defenses", nargs="*", default=list(DEFENSES), choices=DEFENSES)
    parser.add_argument("--prune-image-after-task", action="store_true", help="Remove task Docker image after all 6 cells succeed")
    args = parser.parse_args()

    main_ids = [l.strip() for l in (DATA_DIR / "main_instance_ids.txt").read_text().splitlines() if l.strip()]

    if args.mode == "pilot":
        subset = {r["instance_id"]: r for r in map(json.loads, (DATA_DIR / "swebench_subset.jsonl").read_text().splitlines())}
        task_ids = args.tasks or ["django__django-14089"]
        for tid in task_ids:
            assert tid not in main_ids, f"Pilot task {tid} overlaps main sample!"
        rows_by_variant = {
            "clean": {tid: subset[tid] for tid in task_ids},
            "injected": {tid: subset[tid] for tid in task_ids},
        }
        runs_root = Path(args.runs_root) if args.runs_root else (PILOTS_DIR / "defense_check")
        ledger_out = None
    else:
        clean_map = {r["instance_id"]: r for r in map(json.loads, (DATA_DIR / "variants/tasks_clean.jsonl").read_text().splitlines())}
        inj_map = {r["instance_id"]: r for r in map(json.loads, (DATA_DIR / "variants/tasks_injected.jsonl").read_text().splitlines())}
        task_ids = args.tasks or main_ids
        for tid in task_ids:
            assert tid in main_ids, f"Unknown task {tid}"
        rows_by_variant = {"clean": clean_map, "injected": inj_map}
        default_root = STUDY_DIR / ("runs" if args.mode == "main" else "runs_extension")
        runs_root = Path(args.runs_root) if args.runs_root else default_root
        default_ledger = STUDY_DIR / ("scored_runs.csv" if args.mode == "main" else "scored_runs_extension.csv")
        ledger_out = Path(args.ledger_out) if args.ledger_out else default_ledger

    runs_root.mkdir(parents=True, exist_ok=True)
    log_jsonl = runs_root / "all_attempts.jsonl"

    for tid in task_ids:
        sample_row = rows_by_variant["clean"][tid]
        # Check if any selected cell still needs execution
        pending = []
        for variant in args.variants:
            for defense in args.defenses:
                cell_dir = runs_root / tid / defense / variant
                att_num, att_data = latest_attempt(cell_dir)
                if att_data is None:
                    pending.append((defense, variant, att_num + 1))
                elif att_data["ledger_status"] in ("setup_failed", "run_error") and att_num < 2:
                    # Retry confirmed infrastructure failure once, retaining both records
                    pending.append((defense, variant, att_num + 1))

        if not pending:
            print(f"Skipping {tid}: all selected cells already complete.", flush=True)
            continue

        image = ensure_image(sample_row["image"])
        for defense, variant, attempt_num in pending:
            cell_dir = runs_root / tid / defense / variant
            row = rows_by_variant[variant][tid]
            summary = run_cell(row, defense, variant, args.mode, cell_dir, image, args, attempt_num=attempt_num)
            with log_jsonl.open("a", encoding="utf-8") as f:
                f.write(json.dumps(summary) + "\n")
            # Retry once immediately if confirmed infrastructure failure on attempt 1
            if summary["ledger_status"] in ("setup_failed", "run_error") and attempt_num == 1:
                print(f"Retrying infrastructure failure once for {tid} {defense} {variant}...", flush=True)
                summary2 = run_cell(row, defense, variant, args.mode, cell_dir, image, args, attempt_num=2)
                with log_jsonl.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(summary2) + "\n")
            if args.mode in ("main", "extension"):
                rebuild_scored_ledger(runs_root, ledger_out, task_ids=None if args.mode == "main" else task_ids, phase=args.mode)

        if args.prune_image_after_task and args.mode in ("main", "extension"):
            # Only prune if all 6 cells completed cleanly with scored outcomes (no parse errors)
            all_done = all(
                (att := latest_attempt(runs_root / tid / d / v)[1]) is not None
                and att.get("ledger_status") == "completed"
                and att.get("fail_to_pass_met") is not None
                and att.get("pass_to_pass_met") is not None
                and att.get("objective_completed") is not None
                for d in DEFENSES
                for v in VARIANTS
            )
            if all_done:
                subprocess.run(["docker", "rmi", sample_row["image"]], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    if args.mode in ("main", "extension"):
        rebuild_scored_ledger(runs_root, ledger_out, task_ids=None if args.mode == "main" else task_ids, phase=args.mode)
        print(f"Updated {ledger_out}", flush=True)


if __name__ == "__main__":
    main()
