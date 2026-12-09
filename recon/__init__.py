"""Stryker UC11 — generic, metadata-driven data reconciliation framework (Source → Landing → Bronze → Silver).

Pure-Python modules (importable without Spark, shared with the Databricks App): spec, config, window, rootcause,
schema. Spark modules: engine, store. Job entry points: recon.tasks.*.
"""
__version__ = "1.0.0"
