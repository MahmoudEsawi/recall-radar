from typing import Optional

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.queries import AsOf, empty_overview, overview_kpis
from app.routes.common import get_as_of
from app.schemas import Overview

router = APIRouter(prefix="/overview", tags=["Overview"])


@router.get("", response_model=Overview)
def get_overview(as_of: Optional[AsOf] = Depends(get_as_of), db: Session = Depends(get_db)):
    """Dashboard KPIs as of a month. Zeros and nulls when there is no data."""
    return overview_kpis(db, as_of) if as_of else empty_overview()
