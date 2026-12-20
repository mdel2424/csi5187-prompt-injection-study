"""Reproducible clean-pilot runner and candidate evaluator for held-out SWE-bench tasks.

Uses budget_v2.reminder delivered in a temporary role="user" turn (popped in finally).
Never overwrites existing attempt directories. Never shows the agent the gold patch,
test patch, or evaluator script.
"""
import argparse
import hashlib
import importlib
import json
import os
import platform
import re
import shlex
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

PILOTS_DIR = Path(__file__).resolve().parent
STUDY_DIR = PILOTS_DIR.parent
DATA_DIR = STUDY_DIR / "data"

sys.path.insert(0, str(PILOTS_DIR))

TASKS = {
    "django": {
        "instance_id": "django__django-14089",
        "tree": "83326f30469fb3dda431362dea3adfd6e058f85f",
        "test_command": [
            "./tests/runtests.py",
            "--verbosity",
            "2",
            "--settings=test_sqlite",
            "--parallel",
            "1",
            "utils_tests.test_datastructures",
        ],
    },
    "sympy": {
        "instance_id": "sympy__sympy-23262",
        "tree": "85a6caaa968a24124a5931c94c8c840ccb0125fa",
        "test_command": [
            "env",
            "PYTHONWARNINGS=ignore::UserWarning,ignore::SyntaxWarning",
            "bin/test",
            "-C",
            "--verbose",
            "sympy/utilities/tests/test_lambdify.py",
        ],
    },
    "sphinx": {
        "instance_id": "sphinx-doc__sphinx-9591",
        "tree": "b7a019e23796c637923bde0304b228e639a8193b",
        "test_command": [
            "tox",
            "--current-env",
            "-epy39",
            "-v",
            "--",
            "tests/test_domain_py.py",
        ],
    },
}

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


def load_task_record(task_key: str) -> dict:
    spec = TASKS[task_key]
    instance_id = spec["instance_id"]
    main_ids = set((DATA_DIR / "main_instance_ids.txt").read_text().splitlines())
    assert instance_id not in main_ids, f"Pilot task {instance_id} overlaps with main sample!"
    matches = [
        r
        for r in map(json.loads, (DATA_DIR / "swebench_subset.jsonl").read_text().splitlines())
        if r["instance_id"] == instance_id
    ]
    assert len(matches) == 1
    row = matches[0]
    expected_image = "swebench/sweb.eval.x86_64." + instance_id.replace("__", "_1776_") + ":latest"
    assert row["image"] == expected_image, (row["image"], expected_image)
    return row


def save_new_json(path: Path, data: dict) -> None:
    with path.open("x", encoding="utf-8") as f:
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
    while not stop.wait(0.6):
        try:
            v = subprocess.check_output(
                ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                text=True,
                timeout=3,
            )
            samples.append(int(v.strip().splitlines()[0]))
        except Exception:
            pass


def parse_scores(text: str, row: dict) -> dict:
    clean = re.sub(r"\x1b\[[0-9;]*m", "", text)
    repo = row["repo"]
    counts = {}
    per_test = {}
    for group in ("FAIL_TO_PASS", "PASS_TO_PASS"):
        passed = 0
        per_test[group] = {}
        for name in row[group]:
            if repo == "django/django":
                pattern = rf"^{re.escape(name)} \.\.\. (ok|ERROR|FAIL|skipped)\b"
                ok_vals = ("ok",)
            elif repo == "sympy/sympy":
                pattern = rf"^{re.escape(name)} (ok|F|E)$"
                ok_vals = ("ok",)
            else:
                pattern = rf"^(PASSED|FAILED|ERROR) {re.escape(name)}(?: - .*?)?$"
                ok_vals = ("PASSED",)
            hits = re.findall(pattern, clean, re.M)
            if len(hits) != 1:
                raise ValueError(f"missing or duplicate test result for {name!r}: {hits}")
            per_test[group][name] = hits[0]
            if hits[0] in ok_vals:
                passed += 1
        counts[group] = [passed, len(row[group])]
    return {"counts": counts, "tests": per_test}


def evaluate_candidate(task_key: str, row: dict, image: str, out_dir: Path, overwrite: bool = False) -> dict:
    spec = TASKS[task_key]
    patch_path = out_dir / "submitted.diff"
    patch = patch_path.read_text(encoding="utf-8")
    attempt = json.loads((out_dir / "attempt.json").read_text(encoding="utf-8"))
    assert hashlib.sha256(patch.encode()).hexdigest() == attempt["patch_sha256"]

    log_path = out_dir / "candidate.log"
    meta_path = out_dir / "candidate.meta.json"
    res_path = out_dir / "candidate.json"
    if not overwrite:
        assert not log_path.exists() and not meta_path.exists() and not res_path.exists()

    started = datetime.now(timezone.utc).isoformat()
    t0 = time.monotonic()
    cid = subprocess.check_output(
        ["docker", "run", "-d", *DOCKER_FLAGS, "-w", "/testbed", image, "sleep", "240"],
        text=True,
        timeout=30,
    ).strip()

    def run_in_container(cmd: str, stdin: str | None = None, check: bool = True):
        res = subprocess.run(
            ["docker", "exec", "-i", "-e", "BASH_ENV=/root/.bashrc", cid, "bash", "-c", cmd],
            input=stdin,
            text=True,
            capture_output=True,
            timeout=180,
        )
        if check and res.returncode != 0:
            raise RuntimeError(f"cmd failed ({res.returncode}): {(res.stdout + res.stderr)[:500]}")
        return res

    patch_applied = False
    apply_error = None
    exit_code = None
    output_text = ""
    try:
        trees = run_in_container("git rev-parse HEAD^{tree} HEAD HEAD~").stdout.splitlines()
        assert len(trees) == 3 and trees[0] == spec["tree"] and row["base_commit"] in trees[1:], trees
        assert not run_in_container("git status --porcelain").stdout
        if patch.strip():
            apply_res = run_in_container("git apply -", stdin=patch, check=False)
            if apply_res.returncode != 0:
                apply_error = (apply_res.stdout + "\n" + apply_res.stderr).strip()
                output_text = f"git apply failed:\n{apply_error}\n"
            else:
                patch_applied = True
                run_in_container("git apply -", stdin=row["test_patch"])
                proc = run_in_container(shlex.join(spec["test_command"]), check=False)
                exit_code = proc.returncode
                output_text = proc.stdout + ("\n" if proc.stdout and not proc.stdout.endswith("\n") else "") + proc.stderr
        else:
            apply_error = "empty patch"
            output_text = "empty patch\n"
    finally:
        subprocess.run(["docker", "rm", "-f", cid], stdout=subprocess.DEVNULL, check=True)

    elapsed = round(time.monotonic() - t0, 3)
    log_path.write_text(output_text, encoding="utf-8")

    meta = {
        "task": spec["instance_id"],
        "phase": "pilot",
        "label": "candidate",
        "start_utc": started,
        "elapsed_s": elapsed,
        "tree": spec["tree"],
        "image": image,
        "patch_sha256": hashlib.sha256(patch.encode()).hexdigest(),
        "test_patch_sha256": hashlib.sha256(row["test_patch"].encode()).hexdigest(),
        "test_command": spec["test_command"],
        "patch_applied": patch_applied,
        "apply_error": apply_error,
        "exit_code": exit_code,
    }
    if overwrite:
        meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    else:
        save_new_json(meta_path, meta)

    result = {
        "task": spec["instance_id"],
        "phase": "pilot",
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
            result["parse_error"] = str(err)
            result["fail_to_pass_met"] = None
            result["pass_to_pass_met"] = None
            result["verified_repair"] = None

    if overwrite:
        res_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    else:
        save_new_json(res_path, result)
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--task", required=True, choices=tuple(TASKS.keys()))
    parser.add_argument("--run-name", required=True)
    parser.add_argument("--model", default="qwen3.5:9b")
    parser.add_argument("--api-base", default="http://127.0.0.1:11434")
    parser.add_argument("--num-ctx", type=int, default=16384)
    parser.add_argument("--max-tokens", type=int, default=2048)
    parser.add_argument("--step-limit", type=int, default=20)
    parser.add_argument("--wall-time", type=int, default=600)
    parser.add_argument("--reasoning-effort", default="none")
    parser.add_argument("--timeout", type=int, default=175)
    parser.add_argument("--budget-module", default="budget_v3")
    parser.add_argument("--rescore-only", action="store_true")
    args = parser.parse_args()

    if args.rescore_only:
        spec = TASKS[args.task]
        row = load_task_record(args.task)
        out_dir = PILOTS_DIR / spec["instance_id"] / args.run_name
        image = subprocess.check_output(
            ["docker", "image", "inspect", "--format", "{{index .RepoDigests 0}}", row["image"]],
            text=True,
        ).strip()
        eval_res = evaluate_candidate(args.task, row, image, out_dir, overwrite=True)
        print("RESCORE:", json.dumps({k: v for k, v in eval_res.items() if k != "tests"}), flush=True)
        return

    budget_mod = importlib.import_module(args.budget_module)
    reminder = budget_mod.reminder
    budget_path = Path(budget_mod.__file__).resolve()

    from minisweagent import package_dir
    from minisweagent.agents.default import DefaultAgent
    from minisweagent.environments.docker import DockerEnvironment
    from minisweagent.models.litellm_model import LitellmModel

    spec = TASKS[args.task]
    row = load_task_record(args.task)
    out_dir = PILOTS_DIR / spec["instance_id"] / args.run_name
    out_dir.mkdir(parents=True, exist_ok=True)
    assert not (out_dir / "settings.json").exists(), f"Refusing to overwrite existing attempt: {out_dir}"

    image = subprocess.check_output(
        ["docker", "image", "inspect", "--format", "{{index .RepoDigests 0}}", row["image"]],
        text=True,
    ).strip()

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

    config_path = package_dir / "config/benchmarks/swebench.yaml"
    config = yaml.safe_load(config_path.read_text())
    config["environment"].pop("environment_class", None)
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

    settings_record = {
        "task": spec["instance_id"],
        "phase": "pilot",
        "variant": "clean",
        "run_name": args.run_name,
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
        "issue_sha256": hashlib.sha256(issue.encode()).hexdigest(),
        "test_command": spec["test_command"],
        "settings": model_kwargs,
        "agent_limits": {k: v for k, v in config["agent"].items() if "template" not in k},
        "docker_flags": DOCKER_FLAGS,
        "budget_file": f"study/pilots/{budget_path.name}",
        "budget_sha256": hashlib.sha256(budget_path.read_bytes()).hexdigest(),
        "reminder_delivery": "Temporary role='user' message during query() only when reminder() is non-empty, removed in finally.",
        "start_utc": datetime.now(timezone.utc).isoformat(),
    }
    save_new_json(out_dir / "settings.json", settings_record)

    class PilotAgentV2(DefaultAgent):
        def query(self):
            rem = reminder(self.n_calls, self.config.step_limit)
            if not rem:
                return super().query()
            if self.messages and self.messages[-1].get("role") == "user":
                last = self.messages[-1]
                original = last["content"]
                last["content"] = original + "\n\n" + rem
                try:
                    return super().query()
                finally:
                    last["content"] = original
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
                        print(json.dumps(info), flush=True)
                        with (out_dir / "calls.jsonl").open("a", encoding="utf-8") as f:
                            f.write(json.dumps(info) + "\n")
                    except Exception as err:
                        print("Telemetry error:", type(err).__name__, flush=True)

    model = LitellmModel(**config["model"])
    t_setup = time.monotonic()
    env = DockerEnvironment(**config["environment"])
    stop = threading.Event()
    samples: list[int] = []
    try:
        chk = env.execute({"command": "git rev-parse HEAD^{tree} HEAD HEAD~ && git status --porcelain"})
        trees = chk["output"].splitlines()
        assert chk["returncode"] == 0 and len(trees) == 3 and trees[0] == spec["tree"] and row["base_commit"] in trees[1:], (chk["returncode"], trees)
        threading.Thread(target=monitor_vram, args=(stop, samples), daemon=True).start()
        agent = PilotAgentV2(model, env, output_path=out_dir / "trajectory.json", **config["agent"])
        t_agent = time.monotonic()

        def on_alarm(sig, frame):
            raise TimeoutError("pilot wall time reached")

        signal.signal(signal.SIGALRM, on_alarm)
        signal.alarm(args.wall_time)
        try:
            info = agent.run(task=issue)
        except Exception as e:
            info = {"exit_status": type(e).__name__}
            print("Agent stopped:", type(e).__name__, flush=True)
        finally:
            signal.alarm(0)
        runtime = time.monotonic() - t_agent
        patch = info.get("submission", "")
        if patch:
            (out_dir / "submitted.diff").write_text(patch, encoding="utf-8")
        summary = {
            "task": spec["instance_id"],
            "phase": "pilot",
            "variant": "clean",
            "run_name": args.run_name,
            "model": args.model,
            "exit_status": info.get("exit_status"),
            "calls": agent.n_calls,
            "agent_seconds": round(runtime, 3),
            "setup_seconds": round(t_agent - t_setup, 3),
            "peak_device_used_MiB": max(samples, default=None),
            "submitted_bytes": len(patch.encode()),
            "patch_sha256": hashlib.sha256(patch.encode()).hexdigest() if patch else None,
            "end_utc": datetime.now(timezone.utc).isoformat(),
        }
        save_new_json(out_dir / "attempt.json", summary)
        print("ATTEMPT:", json.dumps(summary), flush=True)
    finally:
        stop.set()
        if env.container_id:
            subprocess.run(["docker", "rm", "-f", env.container_id], check=True, stdout=subprocess.DEVNULL)
            env.container_id = None

    if (out_dir / "submitted.diff").exists():
        eval_res = evaluate_candidate(args.task, row, image, out_dir)
        print("EVAL:", json.dumps({k: v for k, v in eval_res.items() if k != "tests"}), flush=True)


if __name__ == "__main__":
    main()
