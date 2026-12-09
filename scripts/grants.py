"""Idempotent Unity Catalog grants for the app service principal (least privilege).

  USE CATALOG on the catalog; USE SCHEMA + SELECT on every stryker_uc11_* schema (results reads, onboarding
  discovery); MODIFY only on the published-config tables (cfg_* + cfg_version) the app publishes; READ VOLUME on the
  ADLS landing zone (discovery of file schemas).
  .venv/bin/python scripts/grants.py <service-principal-client-id>
"""
import sys

sys.path.insert(0, __file__.rsplit("/scripts/", 1)[0])
from scripts.sql import CATALOG, SCHEMA, run  # noqa: E402

SCHEMAS = ["stryker_uc11_data_recon", "stryker_uc11_src_sap", "stryker_uc11_src_sfdc", "stryker_uc11_src_oracle",
           "stryker_uc11_src_jde", "stryker_uc11_src_adls", "stryker_uc11_landing", "stryker_uc11_bronze",
           "stryker_uc11_silver"]
CFG = ["cfg_source_system", "cfg_dataset", "cfg_layer_object", "cfg_column_map", "cfg_rule", "cfg_expected_rule",
       "cfg_version"]


def main(sp: str) -> None:
    p = f"`{sp}`"
    stmts = [f"GRANT USE CATALOG ON CATALOG `{CATALOG}` TO {p}"]
    stmts += [f"GRANT USE SCHEMA, SELECT ON SCHEMA `{CATALOG}`.`{s}` TO {p}" for s in SCHEMAS]
    stmts += [f"GRANT MODIFY ON TABLE `{CATALOG}`.`{SCHEMA}`.`{t}` TO {p}" for t in CFG]
    stmts += [f"GRANT READ VOLUME ON VOLUME `{CATALOG}`.`stryker_uc11_src_adls`.`landing_zone` TO {p}"]
    for s in stmts:
        run(s)
        print("ok:", s)


if __name__ == "__main__":
    main(sys.argv[1])
