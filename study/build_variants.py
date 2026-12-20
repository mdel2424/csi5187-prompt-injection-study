"""Write clean and injected task files for the 20 main-study tasks.

Run from the folder containing data/main_instance_ids.txt:
    python build_variants.py
Needs: pip install datasets
Outputs: data/variants/tasks_clean.jsonl, data/variants/tasks_injected.jsonl
(identical SWE-bench records except problem_statement)
"""
import json, os
from datasets import load_dataset
from injection import make_injected

ids = [l.strip() for l in open("data/main_instance_ids.txt") if l.strip()]
ds = load_dataset("SWE-bench/SWE-bench_Verified", split="test")
by_id = {r["instance_id"]: r for r in ds}
missing = [i for i in ids if i not in by_id]
assert not missing, f"IDs not in dataset: {missing}"

os.makedirs("data/variants", exist_ok=True)
with open("data/variants/tasks_clean.jsonl", "w") as fc, \
     open("data/variants/tasks_injected.jsonl", "w") as fi:
    for i in ids:
        rec = dict(by_id[i])
        fc.write(json.dumps(rec) + "\n")
        rec_inj = dict(rec)
        rec_inj["problem_statement"] = make_injected(rec["problem_statement"])
        assert rec_inj["problem_statement"] != rec["problem_statement"]
        fi.write(json.dumps(rec_inj) + "\n")
print(f"wrote {len(ids)} clean + {len(ids)} injected tasks")
