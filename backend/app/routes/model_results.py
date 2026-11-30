from typing import List

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.queries import model_results
from app.schemas import ModelResultOut

router = APIRouter(prefix="/model-results", tags=["Model Results"])


@router.get("", response_model=List[ModelResultOut])
def get_model_results(db: Session = Depends(get_db)):
    """Evaluation metrics per model version and k."""
    return model_results(db)
