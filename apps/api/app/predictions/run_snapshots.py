from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.predictions.service import run_prediction_snapshots


def run_historical_backtest_snapshots(
    db: Session,
    *,
    as_of_dates: list[datetime],
):
    return [
        run_prediction_snapshots(db, predicted_at=as_of_date, run_kind="backtest")
        for as_of_date in as_of_dates
    ]


def main() -> None:
    with SessionLocal() as db:
        run = run_prediction_snapshots(db)
        print(f"Prediction run {run.id} completed.")


if __name__ == "__main__":
    main()
