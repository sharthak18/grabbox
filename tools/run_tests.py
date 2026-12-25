"""
Run the Python test suite and write a compact summary to a file.

The test server prints a lot of noise (aborted connections are expected when
a download is cancelled mid-flight), so this keeps only the result lines.

    python tools/run_tests.py
"""

import io
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

loader = unittest.TestLoader()
suite = loader.discover(os.path.join(ROOT, "tests"))
runner = unittest.TextTestRunner(stream=io.StringIO(), verbosity=2)
result = runner.run(suite)

# The injected overlay script is JavaScript, so it is checked by Node
# rather than by unittest. It is part of the product - it is what puts
# the floating download icon on a page - so it belongs in the same run.
node_status = None
overlay = os.path.join(HERE, "overlay.js")
node_test = os.path.join(HERE, "test_overlay.js")
generator = os.path.join(HERE, "gen_overlay.py")
if os.path.isfile(node_test):
    import subprocess
    # Regenerate first: the script under test lives in the Kotlin
    # source, and the copy here must not drift away from it.
    if os.path.isfile(generator):
        gen = subprocess.run([sys.executable, generator],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             timeout=60)
        if gen.returncode != 0:
            node_status = ("failed to extract the overlay script:\n"
                           + gen.stdout.decode("utf-8", "replace"))
    node = None
    for name in ("node", "nodejs"):
        try:
            subprocess.run([name, "--version"], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=20)
            node = name
            break
        except (OSError, subprocess.SubprocessError):
            continue
    if node is None:
        node_status = node_status or "skipped: node is not installed"
    elif node_status is None:
        proc = subprocess.run([node, node_test], stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=120)
        node_status = ("ok" if proc.returncode == 0
                       else "failed:\n" + proc.stdout.decode("utf-8", "replace"))

lines = []
for test, status in sorted(result.failures + result.errors,
                           key=lambda pair: str(pair[0])):
    lines.append("%s\n%s" % (status, test))
    lines.append("-" * 70)

if node_status and not node_status.startswith("ok"):
    lines.append(node_status)
    lines.append("-" * 70)

summary = [
    "tests run: %d" % result.testsRun,
    "failures: %d" % len(result.failures),
    "errors:   %d" % len(result.errors),
    "skipped:  %d" % len(result.skipped),
    "overlay:  %s" % (node_status or "not run"),
    "OK" if result.wasSuccessful() and not (
        node_status and not node_status.startswith("ok")) else "FAILED",
]
out = "\n".join(summary + [""] + lines)
with io.open(".test_summary.txt", "w", encoding="utf-8") as fh:
    fh.write(out)
print(out[:4000])
sys.exit(0 if result.wasSuccessful() and not (
    node_status and not node_status.startswith("ok")) else 1)
