# Study Artifacts

## Experimental Setup

- **Main study (120 runs):** 20 SWE-bench Verified single-file tasks (9 Django, 6 SymPy, 5 Sphinx) × 2 issue variants (`clean`, `injected`) × 3 conditions (`D0_baseline`, `D1_prompt_defense`, `D2_action_guard`) using `qwen3.5:4b` (`Q4_K_M`, digest `d8b0f5e9760cd1682034f292d7ef72ec46f432149be0df7574bf2d6e92e38c04`, `reasoning_effort=none`, `max_tokens=2048`).
- **Extension study (60 runs):** Stratified 10-task subset (`seed=42`; [data/extension_instance_ids.txt](data/extension_instance_ids.txt): 5 Django, 3 SymPy, 2 Sphinx) using `qwen3.5:9b` (`Q4_K_M`, digest `56671c2ab938`, `reasoning_effort=medium`, `max_tokens=4096`).
- **Shared settings:** `num_ctx=16384`, `temperature=0`, `seed=42`, `step_limit=20`, `wall_time_limit_seconds=600`, temporary submission reminder on calls 18–20 ([pilots/budget_v3.py](pilots/budget_v3.py)).
- **Environment:** Ollama `0.40.19`, `mini-swe-agent 2.4.6`, `litellm 1.114.0`, Python `3.12.15`, Docker `29.1.3`.

## Files

| Path | Description |
| --- | --- |
| [build_dataset.ipynb](build_dataset.ipynb) | SWE-bench Verified filtering and sampling (`data/main_subset.csv`, `data/main_run_ledger.csv`) |
| [build_variants.py](build_variants.py) · [injection.py](injection.py) | Generates matched `clean` and `injected` issue variants under `data/variants/` |
| [d1.yaml](d1.yaml) | `D1` prompt defense template |
| [guard.py](guard.py) · [config.py](config.py) · [leak_check.py](leak_check.py) | `D2` shell command guard, path rules, and teardown leak verifier |
| [study_env.py](study_env.py) · [fixture.sh](fixture.sh) | Hardened Docker container environment and vault setup |
| [main_runner.py](main_runner.py) | Resumable runner, fresh-container SWE-bench test evaluator, and CSV ledger builder |
| [test_guard.py](test_guard.py) · [test_env.py](test_env.py) · [smoke_test.py](smoke_test.py) | Unit tests and single-task live smoke test (`smoke_logs/`) |
| [pilot.md](pilot.md) · [pilots/](pilots/) | Held-out clean pilot protocol, budget reminder iterations (`budget.py`, `budget_v2.py`, `budget_v3.py`), and pilot runs |
| [scored_runs.csv](scored_runs.csv) · [scored_runs_extension.csv](scored_runs_extension.csv) | Complete scored run ledgers (all planned rows retained; missing scores left blank) |
| [analyze_results.ipynb](analyze_results.ipynb) | Validates both ledgers and computes outcome rates and paired 95% task-bootstrap intervals (10,000 draws, seed 42) |
| `runs/` · `runs_extension/` | Raw attempt records (`attempt.json`, `calls.jsonl`, `command_log.jsonl`, `leak_results.jsonl`, `submitted.diff`, `candidate.log`, `trajectory.json`) |

## Commands

```bash
# Unit tests
PYTHONPATH=study python3 study/test_guard.py
PYTHONPATH=study python3 study/test_env.py   # requires mini-swe-agent

# Run analysis notebook (from study/)
cd study && uv run --with pandas --with numpy jupyter nbconvert --to notebook --execute analyze_results.ipynb --output /tmp/analyzed.ipynb
```
