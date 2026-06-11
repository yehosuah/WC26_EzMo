from __future__ import annotations

from app.db import SessionLocal
from app.predictions.service import run_prediction_snapshots


def main() -> None:
    with SessionLocal() as db:
        run = run_prediction_snapshots(db)
        print(f"Prediction run {run.id} completed.")


if __name__ == "__main__":
    main()
