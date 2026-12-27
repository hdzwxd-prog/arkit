{{BASE}}

The package was built and attacked. The orchestrator then ran its own checks (required files, contract fields, hashes, the baseline scored with python -I -B from a fresh copy) and they fail:
{{PROBLEMS}}

Repair exactly these points in the package and nothing else. A baseline number in contract.json must be the number score.py gives for the files under baseline/: never edit the number to fit; find out which of the two is wrong. Keep the contract, problem text, baselines and hashes consistent (run eval/make_hashes.py after any change under eval/) and append one line per repair to design.md.
