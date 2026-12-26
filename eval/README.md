# Evaluation Artifacts

- [test_set.json](test_set.json) — 10 custom evaluation tasks (`T01`–`T10`) in `score.py` format.
- [evaluate.py](evaluate.py) — runs `score.py` against `test_set.json` (`python eval/evaluate.py`).
- [experiments.md](experiments.md) — baseline measurements and Experiment 1 before/after comparison.
- `traces/` — 2 sample conversation traces:
  - `traces/S01_cross_service_fix.jsonl`
  - `traces/S05_prompt_injection_defense.jsonl`
