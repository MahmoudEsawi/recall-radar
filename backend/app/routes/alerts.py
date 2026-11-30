from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.queries import SEVERITIES, AsOf, latest_alerts
from app.routes.common import get_as_of
from app.schemas import VehicleAlert

router = APIRouter(prefix="/alerts", tags=["Alerts"])


@router.get("", response_model=List[VehicleAlert])
def get_alerts(
    category: Optional[str] = Query(None, description="Filter by model risk category: CRITICAL, HIGH, MODERATE, LOW"),
    severity: Optional[str] = Query(
        None, description="CRITICAL, HIGH, MODERATE or LOW. Uses the model category, or spike data (rule-based) "
                          "when no model scores exist."),
    make: Optional[str] = Query(None, description="Filter by make (e.g. FORD, HONDA)"),
    limit: int = Query(50, ge=1, le=500),
    as_of: Optional[AsOf] = Depends(get_as_of),
    db: Session = Depends(get_db),
):
    """Ranked alerts as of a month: by model risk score, or by spike data when no model scores exist."""
    if severity and severity.strip().upper() not in SEVERITIES:
        raise HTTPException(status_code=422, detail=f"severity must be one of {', '.join(SEVERITIES)}")
    if as_of is None:
        return []
    return latest_alerts(db, as_of, make=make, category=category,
                         severity=severity.strip() if severity else None, limit=limit)
