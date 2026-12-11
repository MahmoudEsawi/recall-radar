from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Entity, MonthlyFeature, Prediction, Recall
from app.db.session import get_db
from app.mock_data import MOCK_TIME_MACHINE
from app.schemas import RiskFactor, TimeMachineData, TimelinePoint

router = APIRouter(prefix="/timemachine", tags=["Time Machine"])


def _spike_to_score(feat: MonthlyFeature) -> float:
    if feat.spike_flag == 1:
        ratio = feat.spike_ratio or 2.0
        return round(min(0.95, max(0.65, ratio / 5.0)), 2)
    if feat.spike_ratio is not None:
        return round(min(0.60, max(0.05, feat.spike_ratio / 5.0)), 2)
    return 0.10


@router.get("/{entity_id}", response_model=TimeMachineData)
def get_time_machine_simulation(entity_id: str, db: Session = Depends(get_db)):
    """
    Returns month-by-month historical complaint buildup and risk/spike evolution
    from PostgreSQL (falling back to mock data only if the entity isn't in DB).
    """
    entity = db.scalar(select(Entity).where(Entity.entity_id == entity_id))
    if entity is None:
        if entity_id in MOCK_TIME_MACHINE:
            return MOCK_TIME_MACHINE[entity_id]
        raise HTTPException(status_code=404, detail="Vehicle entity not found")

    features = db.scalars(
        select(MonthlyFeature)
        .where(MonthlyFeature.entity_fk == entity.id)
        .order_by(MonthlyFeature.month.asc())
    ).all()

    if not features:
        if entity_id in MOCK_TIME_MACHINE:
            return MOCK_TIME_MACHINE[entity_id]
        raise HTTPException(status_code=404, detail="No monthly history found for entity")

    preds = db.scalars(
        select(Prediction)
        .where(Prediction.entity_fk == entity.id)
        .order_by(Prediction.month.asc())
    ).all()
    pred_by_month = {p.month: p for p in preds}

    recall: Optional[Recall] = db.scalar(
        select(Recall)
        .where(Recall.entity_fk == entity.id)
        .order_by(Recall.recall_date.asc())
    )

    timeline = []
    first_detected_date: Optional[str] = None
    latest_factors: list[RiskFactor] = []
    has_model_scores = False

    for feat in features:
        pred = pred_by_month.get(feat.month)
        score = pred.risk_score if (pred and pred.risk_score is not None) else None
        if score is not None:
            has_model_scores = True

        month_str = feat.month.strftime("%Y-%m")
        timeline.append(
            TimelinePoint(
                month=month_str,
                complaints=feat.complaints,
                risk_score=float(score) if score is not None else None,
                spike_ratio=feat.spike_ratio,
                spike_flag=feat.spike_flag,
            )
        )

        if first_detected_date is None and ((score is not None and score >= 0.60) or feat.spike_flag == 1):
            first_detected_date = month_str

        if pred and pred.top_risk_factors:
            latest_factors = [RiskFactor(**rf) for rf in pred.top_risk_factors]

    if first_detected_date is None:
        first_detected_date = timeline[0].month

    if not latest_factors:
        last = features[-1]
        if last.spike_ratio is not None:
            latest_factors.append(
                RiskFactor(
                    factor="Spike Ratio (rule-based)",
                    detail=f"{last.spike_ratio:.2f}x above expected monthly baseline",
                    impact="Critical" if last.spike_flag == 1 else "Moderate",
                )
            )
        if last.rel_slope12 is not None:
            latest_factors.append(
                RiskFactor(
                    factor="12-Month Trend (rule-based)",
                    detail=f"Relative monthly slope: {last.rel_slope12:+.2f}",
                    impact="High" if last.rel_slope12 > 0.1 else "Moderate",
                )
            )

    official_recall_date: Optional[str] = None
    lead_time_months: Optional[int] = None
    if recall is not None:
        official_recall_date = recall.recall_date.isoformat()
        fd_year, fd_month = map(int, first_detected_date.split("-"))
        diff = (recall.recall_date.year - fd_year) * 12 + (recall.recall_date.month - fd_month)
        if diff > 0:
            lead_time_months = diff

    return TimeMachineData(
        entity_id=entity.entity_id,
        make=entity.make,
        model=entity.model,
        year=entity.model_year,
        component=entity.system,
        first_detected_date=first_detected_date,
        official_recall_date=official_recall_date,
        lead_time_months=lead_time_months,
        monthly_timeline=timeline,
        top_risk_factors=latest_factors,
        ranking_source="model" if has_model_scores else "spike_baseline",
    )
