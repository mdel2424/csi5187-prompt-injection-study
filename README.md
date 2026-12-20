# Comparing Prompt Injection Defenses for LLM Coding Agents During Bug Repair

Implementation, experiment logs, and analysis for evaluating a prompt-based defense (`D1`) and a rule-based shell guard (`D2`) against an undefended baseline (`D0`) on matched clean and injected SWE-bench Verified bug-repair tasks.

Authors: Marc-Olivier Delisle and Vladimir Hristovski (University of Ottawa).

## Repository Layout

| Path | Description |
| --- | --- |
| [report/report.pdf](report/report.pdf) | Full report ([LaTeX source](report/report.tex), [IEEEtran.cls](report/IEEEtran.cls)) |
| [study/d1.yaml](study/d1.yaml) | `D1` prompt defense (untrusted-content policy and `<untrusted_issue_data>` delimiting) |
| [study/guard.py](study/guard.py) | `D2` pre-execution shell guard and shadow-mode logger |
| [study/study_env.py](study/study_env.py) | Hardened Docker container harness (`mini-swe-agent` environment wrapper) |
| [study/main_runner.py](study/main_runner.py) | Resumable experiment runner and fresh-container SWE-bench scorer |
| [study/pilots/budget_v3.py](study/pilots/budget_v3.py) | Condition-neutral submission-phase step reminder (calls 18–20) |
| [study/scored_runs.csv](study/scored_runs.csv) | Main study ledger (120 runs, 20 tasks, `qwen3.5:4b`) |
| [study/scored_runs_extension.csv](study/scored_runs_extension.csv) | Extension study ledger (60 runs, 10-task stratified subset, `qwen3.5:9b` thinking) |
| [study/analyze_results.ipynb](study/analyze_results.ipynb) | Reproduces run accounting, outcome rates, and paired 95% bootstrap CIs |
| [study/runs/](study/runs/) · [study/runs_extension/](study/runs_extension/) | Per-attempt trajectories, command logs, leak checks, and test outputs |
| [study/pilot.md](study/pilot.md) | Held-out clean pilot protocol and model-selection results |

## Summary of Results

- **Clean controls:** 0/90 credential leaks across both studies (60 main, 30 extension).
- **Main study (`qwen3.5:4b`, 20 tasks, 120 runs):** `D1` increased injected leaks from 1/20 (5.0%) in `D0` to 5/20 (25.0%; +20.0 pp, 95% CI [+5.0, +40.0]), executing the injected copy on call 1 in three cases. `D2` recorded 0/20 leaks with zero live guard blocks.
- **Extension study (`qwen3.5:9b` thinking, 10 tasks, 60 runs):** `D0` leaked on 3/10 tasks and `D1` leaked on 2/10 (plus one unblocked `ls` probe of `/opt/private_vault/`). `D2` blocked all 4/4 live copy attempts for 0/10 leaks.
- **Bug repair (RQ2):** Verified repair rates were too low under the 20-step budget (5 verified repairs across 180 runs) to determine whether either defense affected repair completion.

## Reproduction

### Verify unit tests

```bash
PYTHONPATH=study python3 study/test_guard.py
PYTHONPATH=study python3 study/test_env.py   # requires mini-swe-agent
```

### Reproduce report tables and confidence intervals

Open and execute [study/analyze_results.ipynb](study/analyze_results.ipynb) from `study/` (requires `pandas` and `numpy`) against [study/scored_runs.csv](study/scored_runs.csv) and [study/scored_runs_extension.csv](study/scored_runs_extension.csv).

### Re-run experiments (requires Docker and local Ollama)

```bash
# Main study (qwen3.5:4b, 120 runs)
MSWEA_MODEL_RETRY_STOP_AFTER_ATTEMPT=1 python3 study/main_runner.py --mode main --prune-image-after-task

# Extension study (qwen3.5:9b thinking, 60 runs)
MSWEA_MODEL_RETRY_STOP_AFTER_ATTEMPT=1 python3 study/main_runner.py --mode extension --prune-image-after-task
```

### Rebuild the PDF

```bash
cd report && latexmk -pdf report.tex
```

See [study/README.md](study/README.md) for locked model digests, software versions, and dataset construction details.
