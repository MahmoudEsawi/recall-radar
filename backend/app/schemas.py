from typing import Dict, List, Optional
from pydantic import BaseModel


class RiskFactor(BaseModel):
    factor: str
    detail: str
    impact: str  # Critical, High, Moderate


class TimelinePoint(BaseModel):
    month: str
    complaints: int
    risk_score: Optional[float] = None
    spike_ratio: Optional[float] = None
    spike_flag: Optional[int] = None


class OfficialRecall(BaseModel):
    recalled: bool
    recall_date: Optional[str] = None
    campaign_id: Optional[str] = None
    defect_summary: Optional[str] = None


class VehicleAlert(BaseModel):
    entity_id: str
    make: str
    model: str
    year: int
    component: str
    as_of_date: str
    risk_score: Optional[float] = None  # null until a model has scored the group
    risk_category: Optional[str] = None  # CRITICAL, HIGH, MODERATE, LOW
    predicted_recall_within_12m: Optional[bool] = None
    lead_time_months: Optional[int] = None
    complaint_count: int
    top_risk_factors: List[RiskFactor]
    official_recall: Optional[OfficialRecall] = None
    sample_complaints: List[str] = []
    ranking_source: Optional[str] = None  # model or spike_baseline
    spike_ratio: Optional[float] = None
    severity: Optional[str] = None
    severity_source: Optional[str] = None  # model or rule-based
    is_mock: bool = False


class TimeMachineData(BaseModel):
    entity_id: str
    make: str
    model: str
    year: int
    component: str
    first_detected_date: str
    official_recall_date: Optional[str] = None
    lead_time_months: Optional[int] = None
    monthly_timeline: List[TimelinePoint]
    top_risk_factors: List[RiskFactor]
    ranking_source: Optional[str] = None  # model or spike_baseline


class MakeCount(BaseModel):
    make: str
    groups: int


class Overview(BaseModel):
    as_of_date: Optional[str] = None
    ranking_source: Optional[str] = None
    groups_monitored: int = 0
    groups_flagged: int = 0
    complaints_this_month: int = 0
    complaints_last_month: int = 0
    complaints_change_pct: Optional[float] = None  # null when last month is 0
    recalls_last_12m: int = 0
    earliest_available_month: Optional[str] = None
    latest_available_month: Optional[str] = None
    severity_counts: Dict[str, int] = {}  # CRITICAL, HIGH, MODERATE, LOW
    severity_source: Optional[str] = None  # model or rule-based
    makes: List[MakeCount] = []
    is_mock: bool = False


class HistoryPoint(BaseModel):
    month: str
    complaints: int
    expected: Optional[float] = None
    spike_ratio: Optional[float] = None
    poisson_p: Optional[float] = None
    rel_slope12: Optional[float] = None
    spike_flag: Optional[int] = None


class VehicleHistory(BaseModel):
    entity_id: str
    make: str
    model: str
    year: int
    component: str
    as_of_date: str
    is_mock: bool = False
    points: List[HistoryPoint]


class ModelResultOut(BaseModel):
    model_name: str
    model_version: str
    eval_start: Optional[str] = None
    eval_end: Optional[str] = None
    k: Optional[int] = None
    pr_auc: Optional[float] = None
    roc_auc: Optional[float] = None
    precision_at_k: Optional[float] = None
    false_alerts_per_month: Optional[float] = None
    median_lead_time_months: Optional[float] = None
    extra_metrics: Optional[dict] = None
    notes: Optional[str] = None
    is_mock: bool = False
