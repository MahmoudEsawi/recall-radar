from fastapi import APIRouter, HTTPException
from app.schemas import TimeMachineData
from app.mock_data import MOCK_TIME_MACHINE

router = APIRouter(prefix="/timemachine", tags=["Time Machine"])


@router.get("/{entity_id}", response_model=TimeMachineData)
def get_time_machine_simulation(entity_id: str):
    """
    Returns month-by-month historical complaint buildup and risk score evolution
    for the interactive 'Time Machine' slider presentation.
    """
    if entity_id not in MOCK_TIME_MACHINE:
        raise HTTPException(status_code=404, detail="Vehicle entity not found")
    return MOCK_TIME_MACHINE[entity_id]
