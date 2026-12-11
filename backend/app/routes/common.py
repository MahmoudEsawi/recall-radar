from typing import Optional

from fastapi import Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.queries import AsOf, resolve_as_of


def get_as_of(
    as_of: Optional[str] = Query(None, description="Month YYYY-MM. Defaults to the latest month in monthly_features."),
    db: Session = Depends(get_db),
) -> Optional[AsOf]:
    """Resolved as_of month, or None when monthly_features is empty."""
    try:
        return resolve_as_of(db, as_of)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except LookupError:
        return None
