import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (os.path.join(ROOT, "app"), ROOT):
    if p in sys.path:
        sys.path.remove(p)
    sys.path.insert(0, p)
# ROOT first: the engine package recon/ (app/recon is the vendored, Spark-free copy)
os.environ.setdefault("RECON_BACKGROUND", "false")
