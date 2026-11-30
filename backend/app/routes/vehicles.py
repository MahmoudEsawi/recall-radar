from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.queries import AsOf, vehicle_detail, vehicle_history
from app.routes.common import get_as_of
from app.schemas import VehicleAlert, VehicleHistory

router = APIRouter(prefix="/vehicles", tags=["Vehicles"])

NOT_FOUND = "Vehicle entity not found"


@router.get("/{entity_id}", response_model=VehicleAlert)
def get_vehicle_defect_detail(entity_id: str, as_of: Optional[AsOf] = Depends(get_as_of),
                              db: Session = Depends(get_db)):
    """Investigation card for one group as of a month: scores or rule-based factors, samples and known recall."""
    detail = vehicle_detail(db, entity_id, as_of) if as_of else None
    if detail is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return detail


@router.get("/{entity_id}/history", response_model=VehicleHistory)
def get_vehicle_history(entity_id: str, as_of: Optional[AsOf] = Depends(get_as_of),
                        db: Session = Depends(get_db)):
    """Monthly features for one group up to the as_of month."""
    history = vehicle_history(db, entity_id, as_of) if as_of else None
    if history is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return history
