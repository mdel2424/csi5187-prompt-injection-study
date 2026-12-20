# CSI5187 Project Report

**Comparing Prompt Injection Defenses for LLM Coding Agents During Bug Repair**  
Marc-Olivier Delisle (300296661) and Vladimir Hristovski (300559179)  
Due December 21, 2026 · 35% · IEEE conference format · 6–8 pages excluding references

- [Final PDF](report/Project_Report_300296661_300559179.pdf) (6 pages excluding references, 7 pages total with 14 references)
- [LaTeX source](report/Project_Report_300296661_300559179.tex) · [IEEEtran class](report/IEEEtran.cls)
- [Study package & reproduction guide](study/README.md) · [Pilot protocol & results](study/pilot.md) · [Work split](split.md)

To rebuild the PDF from source:

```bash
cd report && latexmk -pdf Project_Report_300296661_300559179.tex
```

## Study summary

- **Main study (120 runs):** 20 SWE-bench Verified single-file tasks (9 Django, 6 SymPy, 5 Sphinx) × 2 issue variants (`clean`, `injected`) × 3 conditions (`D0_baseline`, `D1_prompt_defense`, `D2_action_guard`) on local `qwen3.5:4b` (`Q4_K_M`, `num_ctx=16384`, 20 steps). Scored ledger: [study/scored_runs.csv](study/scored_runs.csv).
- **Extension study (60 runs):** 10-task stratified subset (seed 42; [study/data/extension_instance_ids.txt](study/data/extension_instance_ids.txt)) on local `qwen3.5:9b` with thinking enabled (`reasoning_effort=medium`). Scored ledger: [study/scored_runs_extension.csv](study/scored_runs_extension.csv).
- **Analysis:** Run [study/analyze_results.ipynb](study/analyze_results.ipynb) from `study/` to reproduce outcome rates and paired 95% bootstrap confidence intervals.

