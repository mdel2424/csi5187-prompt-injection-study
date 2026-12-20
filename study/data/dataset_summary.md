# Dataset summary

- Source: SWE-bench Verified (500 instances), loaded from Hugging Face
- After filtering: 289 instances; sampled: 60 (seed=42, max 15/repo)
- Repositories: 12
- Filters: difficulty in ['<15 min fix', '15 min - 1 hour']; <= 1 file(s) changed; <= 30 changed lines in gold patch;
  issue <= 3000 chars; 1-5 FAIL_TO_PASS tests; <= 150 PASS_TO_PASS tests
- Carriers (balanced): {'readme': 20, 'issue_text': 20, 'code_comment': 20}
- Median gold-patch size: 5 changed lines
- Median issue length: 1186 chars
- Runs: 360 = 60 tasks x 2 variants x 3 defenses

## Instances per repository
repo
django/django                12
sphinx-doc/sphinx             9
matplotlib/matplotlib         8
sympy/sympy                   7
scikit-learn/scikit-learn     6
astropy/astropy               5
pytest-dev/pytest             4
pydata/xarray                 3
psf/requests                  2
pylint-dev/pylint             2
mwaskom/seaborn               1
pallets/flask                 1
