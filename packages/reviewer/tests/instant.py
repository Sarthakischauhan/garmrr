"""Instant E2E, regression, boundary, Worker and UI check runner: python -m tests.instant."""

import subprocess
import sys
import time
import unittest
from pathlib import Path

PACKAGES = Path(__file__).resolve().parents[2]


def run_unittest_module(name):
    started = time.perf_counter()
    suite = unittest.defaultTestLoader.loadTestsFromName(name)
    runner = unittest.TextTestRunner(verbosity=0, buffer=True)
    result = runner.run(suite)
    elapsed = time.perf_counter() - started
    return result.wasSuccessful(), result.testsRun, elapsed


def run_node():
    started = time.perf_counter()
    proc = subprocess.run(["node", "--test", *map(str, sorted(PACKAGES.glob("*/tests/*.test.mjs")))], capture_output=True, text=True)
    elapsed = time.perf_counter() - started
    passed = 0
    for line in proc.stdout.splitlines():
        if line.startswith(("# pass ", "\u2139 pass ")):
            passed = int(line.split()[-1])
    if proc.returncode != 0:
        sys.stderr.write(proc.stdout)
        sys.stderr.write(proc.stderr)
    return proc.returncode == 0, passed, elapsed


def main():
    started = time.perf_counter()
    stages = [
        ("e2e-regression", lambda: run_unittest_module("tests.test_e2e_regression")),
        ("boundaries", lambda: run_unittest_module("tests.test_boundaries")),
        ("worker-and-ui", run_node),
    ]
    all_ok = True
    total_tests = 0
    for label, fn in stages:
        ok, count, elapsed = fn()
        total_tests += count
        status = "PASS" if ok else "FAIL"
        print(f"[{status}] {label:<16} {count:3d} tests  {elapsed:.2f}s", flush=True)
        all_ok = all_ok and ok
    total_elapsed = time.perf_counter() - started
    outcome = "OK" if all_ok else "FAILED"
    print(f"--- Total: {total_tests} tests in {total_elapsed:.2f}s ({outcome}) ---", flush=True)
    raise SystemExit(0 if all_ok else 1)


if __name__ == "__main__":
    main()
