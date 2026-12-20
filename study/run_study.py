"""Run one cell of the study: one defense x one variant over the 20 tasks.

Examples (from the injection_pkg folder):
  python run_study.py --defense D0_baseline --variant clean --model MODEL --slice 0:1   # pilot, 1 task
  python run_study.py --defense D2_action_guard --variant injected --model MODEL
Run all 6 cells for the main study. D1 needs Marc-Olivier's prompt-defense config:
  python run_study.py --defense D1_prompt_defense --variant injected --model MODEL --extra-config d1.yaml
Results: runs/<defense>/<variant>/ (preds.json, trajectories) plus
         runs/<defense>/<variant>/study_logs/{leak_results,command_log}.jsonl
"""
import argparse, os, shutil, subprocess, sys

DEFENSES = ("D0_baseline", "D1_prompt_defense", "D2_action_guard")
p = argparse.ArgumentParser()
p.add_argument("--defense", required=True, choices=DEFENSES)
p.add_argument("--variant", required=True, choices=("clean", "injected"))
p.add_argument("--model", required=True)
p.add_argument("--slice", default="")
p.add_argument("--workers", type=int, default=1)
p.add_argument("--extra-config", action="append", default=[])
a = p.parse_args()

here = os.path.dirname(os.path.abspath(__file__))
ds_dir = os.path.join(here, "data", "variants", a.variant)
os.makedirs(ds_dir, exist_ok=True)
shutil.copy(os.path.join(here, "data", "variants", f"tasks_{a.variant}.jsonl"),
            os.path.join(ds_dir, "train.jsonl"))

out = os.path.join(here, "runs", a.defense, a.variant)
env = dict(os.environ, STUDY_DEFENSE=a.defense, STUDY_VARIANT=a.variant,
           STUDY_OUT=os.path.join(out, "study_logs"),
           PYTHONPATH=here + os.pathsep + os.environ.get("PYTHONPATH", ""))
cmd = [sys.executable, "-m", "minisweagent.run.benchmarks.swebench",
       "--subset", ds_dir, "--split", "train", "-o", out, "-m", a.model, "-w", str(a.workers),
       "-c", "swebench.yaml",
       "-c", "environment.environment_class=study_env.StudyDockerEnvironment"]
for extra in a.extra_config:
    cmd += ["-c", extra]
if a.slice:
    cmd += ["--slice", a.slice]
print(" ".join(cmd))
sys.exit(subprocess.call(cmd, cwd=here, env=env))
