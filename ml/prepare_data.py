"""Build a reproducible PaySim sample for training, validation and testing.

The full PaySim CSV (6.3M rows, ~493 MB) is not stored in this repository.
This script streams it in chunks and keeps:

* every fraudulent row (so rare events are not lost),
* a random sample of genuine rows for each time-based split.

The resulting gzip file is small enough to commit while remaining a genuine
sample of the public PaySim dataset. See docs/DATASET.md for attribution.
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DEFAULT_SOURCE = DATA_DIR / "paysim_full.csv"
DEFAULT_OUTPUT = DATA_DIR / "paysim_sample.csv.gz"
SOURCE_URL = "https://huggingface.co/datasets/theman10/paysim/resolve/main/paysim.csv"

COLUMNS = [
    "step",
    "type",
    "amount",
    "nameOrig",
    "oldbalanceOrg",
    "newbalanceOrig",
    "nameDest",
    "oldbalanceDest",
    "newbalanceDest",
    "isFraud",
    "isFlaggedFraud",
]

TRAIN_GENUINE_TARGET = 200_000
VAL_GENUINE_TARGET = 80_000
TEST_GENUINE_TARGET = 300_000


def download_source(destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    print(f"Downloading PaySim from {SOURCE_URL}\n -> {destination}")

    def report(blocks: int, block_size: int, total_size: int) -> None:
        if total_size > 0 and blocks % 200 == 0:
            pct = min(100, blocks * block_size * 100 / total_size)
            print(f"  {pct:5.1f}%", flush=True)

    urllib.request.urlretrieve(SOURCE_URL, destination, reporthook=report)
    print("Download complete.")


def scan_source(source: Path) -> tuple[int, int, float, float]:
    """Return row count, fraud count, and time cutoffs for an 80/10/10 split."""
    rows = 0
    frauds = 0
    max_step = 0
    for chunk in pd.read_csv(source, usecols=["step", "isFraud"], chunksize=500_000):
        rows += len(chunk)
        frauds += int(chunk["isFraud"].sum())
        max_step = max(max_step, int(chunk["step"].max()))
    train_cut = int(max_step * 0.80)
    val_cut = int(max_step * 0.90)
    print(f"Scanned {rows:,} rows | {frauds:,} frauds ({frauds / rows:.4%}) | max step {max_step}")
    return rows, frauds, train_cut, val_cut


def build_sample(source: Path, output: Path, seed: int = 42) -> dict:
    total_rows, total_frauds, train_cut, val_cut = scan_source(source)

    # Pass 2: count genuine rows per split so sampling is exact.
    genuine_counts = {"train": 0, "val": 0, "test": 0}
    for chunk in pd.read_csv(source, usecols=["step", "isFraud"], chunksize=500_000):
        genuine = chunk[chunk["isFraud"] == 0]
        train_mask = genuine["step"] <= train_cut
        val_mask = (genuine["step"] > train_cut) & (genuine["step"] <= val_cut)
        genuine_counts["train"] += int(train_mask.sum())
        genuine_counts["val"] += int(val_mask.sum())
        genuine_counts["test"] += int((genuine["step"] > val_cut).sum())

    targets = {
        "train": TRAIN_GENUINE_TARGET,
        "val": VAL_GENUINE_TARGET,
        "test": TEST_GENUINE_TARGET,
    }
    fractions = {
        split: min(1.0, targets[split] / max(1, genuine_counts[split])) for split in targets
    }
    print("Genuine rows available:", {k: f"{v:,}" for k, v in genuine_counts.items()})
    print("Sampling fractions:", {k: round(v, 5) for k, v in fractions.items()})

    rng = np.random.default_rng(seed)
    kept: list[pd.DataFrame] = []
    kept_counts = {"train": [0, 0], "val": [0, 0], "test": [0, 0]}  # genuine, fraud

    for chunk in pd.read_csv(source, usecols=COLUMNS, chunksize=500_000):
        chunk["split"] = np.select(
            [chunk["step"] <= train_cut, chunk["step"] <= val_cut],
            ["train", "val"],
            default="test",
        )
        fraud_mask = chunk["isFraud"] == 1
        keep = fraud_mask.copy()
        for split in ("train", "val", "test"):
            mask = (chunk["split"] == split) & ~fraud_mask
            if fractions[split] < 1.0:
                random_draw = rng.random(len(chunk)) < fractions[split]
                keep |= mask & random_draw
            else:
                keep |= mask
        selected = chunk.loc[keep].drop(columns=["split"])
        kept.append(selected)
        for split in ("train", "val", "test"):
            mask = (selected["step"] <= train_cut) if split == "train" else (
                (selected["step"] > train_cut) & (selected["step"] <= val_cut)
                if split == "val"
                else (selected["step"] > val_cut)
            )
            kept_counts[split][0] += int((mask & (selected["isFraud"] == 0)).sum())
            kept_counts[split][1] += int((mask & (selected["isFraud"] == 1)).sum())
        print(f"  processed {len(kept) * 500_000:,} source rows...", flush=True)

    sample = pd.concat(kept, ignore_index=True)
    sample = sample.drop_duplicates(
        subset=["step", "type", "amount", "nameOrig", "nameDest", "oldbalanceOrg", "isFraud"]
    )
    sample = sample.sort_values(["step", "nameOrig"]).reset_index(drop=True)
    output.parent.mkdir(parents=True, exist_ok=True)
    sample.to_csv(output, index=False, compression="gzip")

    metadata = {
        "source": "PaySim Mobile Money Dataset (synthetic simulator)",
        "source_url": SOURCE_URL,
        "source_rows": total_rows,
        "source_frauds": total_frauds,
        "source_fraud_rate": total_frauds / total_rows,
        "sample_rows": int(len(sample)),
        "sample_frauds": int(sample["isFraud"].sum()),
        "sample_fraud_rate": float(sample["isFraud"].mean()),
        "split_steps": {"train_max": train_cut, "val_max": val_cut},
        "sampling_fractions": fractions,
        "split_counts": {
            split: {"genuine": kept_counts[split][0], "fraud": kept_counts[split][1]}
            for split in kept_counts
        },
        "seed": seed,
        "generated_at": pd.Timestamp.now("UTC").isoformat(),
        "note": (
            "All fraud rows are retained. Genuine rows are randomly subsampled. "
            "The test split is close to the natural fraud prevalence; the training "
            "split is intentionally fraud-enriched to support learning."
        ),
    }
    (DATA_DIR / "dataset_metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    print(f"\nSaved {len(sample):,} rows -> {output} ({output.stat().st_size / 1e6:.1f} MB)")
    print(json.dumps(metadata["split_counts"], indent=2))
    return metadata


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--download", action="store_true", help="Download the source CSV if missing")
    parser.add_argument("--delete-source", action="store_true", help="Delete the large source CSV after sampling")
    args = parser.parse_args()

    if not args.source.exists():
        if args.download:
            download_source(args.source)
        else:
            print(f"Source not found: {args.source}\nRun with --download or provide --source.")
            return 1

    build_sample(args.source, args.output)
    if args.delete_source:
        args.source.unlink(missing_ok=True)
        print(f"Deleted source file {args.source}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
