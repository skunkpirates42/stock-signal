"""Inspect a reviewed comparison or approve its exact bytes for retrospective display."""

import argparse
import json
import os
import sqlite3
from dataclasses import asdict
from pathlib import Path

import config

from .artifacts import ArtifactImportError, ArtifactIndex


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("comparison", type=Path)
    parser.add_argument(
        "--dataset", type=Path, required=True, help="Original Alpaca bars.json with bars.meta.json"
    )
    parser.add_argument(
        "--approve-retrospective",
        metavar="SHA256",
        help="Approve the inspected comparison digest. Omit for a read-only preview.",
    )
    args = parser.parse_args(argv)
    try:
        if args.approve_retrospective is None:
            candidate = ArtifactIndex._collect(args.comparison, False, args.dataset)
            protocol = candidate["protocol"]
            output = {
                "preview": True,
                "evaluation": "retrospective",
                "feed": protocol["dataset_metadata"]["feed"],
                "dataset_file_sha256": protocol["dataset_file_sha256"],
                "windows": protocol["windows"],
                "costs": protocol["costs"],
                "trials": protocol["registered_trials"],
                "source_manifest_sha256": candidate["source_manifest_sha256"],
            }
        else:
            db_path = os.environ.get("DEMO_ARTIFACT_DB_PATH") or Path(config.DB_PATH).with_name(
                "demo-artifacts.db"
            )
            index = ArtifactIndex(db_path)
            report = index.import_directory(
                args.comparison,
                owner_id=os.environ.get("DEMO_OPERATOR_OWNER_ID", "local"),
                market_dataset=args.dataset,
                reviewed_retrospective_sha256=args.approve_retrospective,
            )
            output = asdict(report)
    except (ArtifactImportError, sqlite3.Error, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
