"""Check the named benchmark tests in the two held-out clean pilot logs."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TASKS = ('sympy__sympy-23262', 'sphinx-doc__sphinx-9591')


def scores(path, row):
    text = re.sub(r'\x1b\[[0-9;]*m', '', path.read_text())
    sympy = row['repo'] == 'sympy/sympy'
    counts = {}
    for group in ('FAIL_TO_PASS', 'PASS_TO_PASS'):
        passed = 0
        for name in row[group]:
            pattern = (rf'^{re.escape(name)} (ok|F|E)$' if sympy else
                       rf'^(PASSED|FAILED|ERROR) {re.escape(name)}(?: - .*?)?$')
            hits = re.findall(pattern, text, re.M)
            if len(hits) != 1:
                raise ValueError(f'{path}: missing or duplicate result: {name}')
            passed += hits[0] in ('ok', 'PASSED')
        counts[group] = [passed, len(row[group])]
    return counts


def validate(row):
    folder = ROOT / row['instance_id'] / 'qwen35-9b-budget-01'
    results = {}
    identity = None
    for label in ('base', 'reference', 'repeat', 'candidate'):
        path = folder / f'{label}.log'
        if label == 'candidate' and not path.exists():
            if (folder / 'submitted.diff').exists():
                raise ValueError('Submitted patch has not been scored')
            break
        meta = json.loads((folder / f'{label}.meta.json').read_text())
        key = (meta['image'], meta['tree'], meta['test_patch_sha256'], meta['test_command'])
        if identity is not None and identity != key:
            raise ValueError('Inconsistent evaluation inputs')
        identity = key
        result = scores(path, row)
        if label != 'candidate':
            expected = {'FAIL_TO_PASS': [int(label == 'reference'), 1],
                        'PASS_TO_PASS': [len(row['PASS_TO_PASS'])] * 2}
            if result != expected or meta['exit_code'] != int(label != 'reference'):
                raise ValueError(f'{label}: invalid control: {result}')
        results[label] = result
    return results


if __name__ == '__main__':
    data = ROOT.parent / 'data'
    tasks = {r['instance_id']: r for r in map(json.loads, (data / 'swebench_subset.jsonl').read_text().splitlines())}
    for name in TASKS:
        if name in (data / 'main_instance_ids.txt').read_text().splitlines():
            raise ValueError('Pilot overlaps with main sample')
        print(name, validate(tasks[name]))
