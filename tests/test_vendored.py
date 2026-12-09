"""The app ships a vendored, Spark-free copy of the engine's pure modules (scripts/build.sh); it must not drift."""
import filecmp
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PURE = ["__init__", "spec", "config", "window", "rootcause", "schema", "publish", "seed_config", "summary"]


def test_vendored_engine_matches_the_source():
    for m in PURE:
        a, b = os.path.join(ROOT, "recon", f"{m}.py"), os.path.join(ROOT, "app", "recon", f"{m}.py")
        assert os.path.exists(b), f"run scripts/build.sh (missing app/recon/{m}.py)"
        assert filecmp.cmp(a, b, shallow=False), f"app/recon/{m}.py is stale — run scripts/build.sh"


def test_pure_modules_never_import_spark():
    for m in PURE:
        src = open(os.path.join(ROOT, "recon", f"{m}.py")).read()
        assert "pyspark" not in src, m
