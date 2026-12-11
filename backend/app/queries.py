"""
No-future-data rule. Every query that takes an as_of month goes through these filters:
monthly rows up to the as_of month, complaints and recalls up to the last day of that month.
"""
import calendar
import re
from dataclasses import dataclass
from datetime import date
from typing import Dict, List, Optional, Sequence, Union

from sqlalchemy import Select, and_, case, false, func, literal, null, or_, select
from sqlalchemy.dialects.postgresql import aggregate_order_by, distinct_on
from sqlalchemy.orm import Session

from app.db.models import Complaint, Entity, ModelResult, MonthlyFeature, Prediction, Recall


@dataclass(frozen=True)
class AsOf:
    month: date  # first day of the as_of month
    end: date    # last day of the as_of month

    @classmethod
    def from_date(cls, value: date) -> "AsOf":
        last_day = calendar.monthrange(value.year, value.month)[1]
        return cls(month=value.replace(day=1), end=value.replace(day=last_day))

    @classmethod
    def parse(cls, value: Union[str, date]) -> "AsOf":
        """Accepts 'YYYY-MM' or a date."""
        if isinstance(value, date):
            return cls.from_date(value)
        match = re.fullmatch(r"(\d{4})-(\d{2})", value.strip())
        if not match or not 1 <= int(match.group(2)) <= 12:
            raise ValueError(f"as_of must be YYYY-MM, got {value!r}")
        return cls.from_date(date(int(match.group(1)), int(match.group(2)), 1))

    @property
    def label(self) -> str:
        return self.month.strftime("%Y-%m")


def resolve_as_of(db: Session, value: Optional[Union[str, date]] = None) -> AsOf:
    """Requested month, or the latest month in monthly_features when none is given."""
    if value is not None:
        return AsOf.parse(value)
    latest = db.scalar(select(func.max(MonthlyFeature.month)))
    if latest is None:
        raise LookupError("monthly_features is empty")
    return AsOf.from_date(latest)


def features_upto(stmt: Select, as_of: AsOf) -> Select:
    return stmt.where(MonthlyFeature.month <= as_of.month)


def predictions_upto(stmt: Select, as_of: AsOf) -> Select:
    return stmt.where(Prediction.month <= as_of.month)


def complaints_upto(stmt: Select, as_of: AsOf) -> Select:
    return stmt.where(Complaint.complaint_date <= as_of.end)


def recalls_known(stmt: Select, as_of: AsOf) -> Select:
    return stmt.where(Recall.recall_date <= as_of.end)


# Route queries. They take a resolved AsOf and use only the four filters above.

RANKING_MODEL = "model"
RANKING_SPIKE = "spike_baseline"
SEVERITIES = ("CRITICAL", "HIGH", "MODERATE", "LOW")
SPIKE_MODERATE_RATIO = 1.5
SPIKE_MIN_COMPLAINTS = 5  # same minimum the time-series spike flag uses
SAMPLE_SIZE = 3


def _months_back(month: date, n: int) -> date:
    index = month.year * 12 + month.month - 1 - n
    return date(index // 12, index % 12 + 1, 1)


def _months_between(start: date, end: date) -> int:
    return (end.year - start.year) * 12 + end.month - start.month


def ranking_source(db: Session, as_of: AsOf) -> str:
    """Model ranking once any scored prediction exists up to as_of, spike baseline otherwise."""
    scored = predictions_upto(select(Prediction.entity_fk).where(Prediction.risk_score.is_not(None)), as_of)
    return RANKING_MODEL if db.scalar(select(scored.exists())) else RANKING_SPIKE


def _latest_predictions(as_of: AsOf):
    """Latest scored prediction per entity up to as_of."""
    stmt = (
        select(Prediction)
        .where(Prediction.risk_score.is_not(None))
        .ext(distinct_on(Prediction.entity_fk))
        .order_by(Prediction.entity_fk, Prediction.month.desc(),
                  Prediction.created_at.desc(), Prediction.model_version.desc())
    )
    return predictions_upto(stmt, as_of).subquery("pred")


def _month_features(as_of: AsOf):
    return features_upto(select(MonthlyFeature), as_of).where(MonthlyFeature.month == as_of.month).subquery("cur")


def _rule_severity(cur):
    """Rule-based severity from spike data, used by alerts, the severity filter and severity_counts.
    CRITICAL and HIGH both mean spike_flag = 1."""
    return case(
        (cur.c.entity_fk.is_(None), null()),
        (cur.c.spike_flag == 1, literal("HIGH")),
        (and_(cur.c.spike_ratio >= SPIKE_MODERATE_RATIO, cur.c.complaints >= SPIKE_MIN_COMPLAINTS),
         literal("MODERATE")),
        else_=literal("LOW"),
    )


def _alert_select(
    as_of: AsOf, source: str, *, entity_fk: Optional[int] = None, make: Optional[str] = None,
    category: Optional[str] = None, severity: Optional[str] = None, limit: Optional[int] = None,
) -> Select:
    """One row per entity. With entity_fk the entity is returned even without a prediction or a row that month."""
    cur = _month_features(as_of)
    cumulative = (
        features_upto(select(func.coalesce(func.sum(MonthlyFeature.complaints), 0)), as_of)
        .where(MonthlyFeature.entity_fk == Entity.id)
        .scalar_subquery()
    )
    rule_severity = _rule_severity(cur)
    columns = [
        Entity.id.label("fk"), Entity.entity_id, Entity.make, Entity.model, Entity.model_year,
        Entity.system, Entity.source, cumulative.label("complaint_count"),
        cur.c.complaints.label("month_complaints"), cur.c.expected, cur.c.spike_ratio,
        cur.c.poisson_p, cur.c.rel_slope12, cur.c.spike_flag, rule_severity.label("rule_severity"),
    ]
    single = entity_fk is not None

    if source == RANKING_MODEL:
        pred = _latest_predictions(as_of)
        stmt = (
            select(*columns, pred.c.month.label("pred_month"), pred.c.risk_score, pred.c.risk_category,
                   pred.c.predicted_recall_12m, pred.c.top_risk_factors)
            .select_from(Entity)
            .join(pred, pred.c.entity_fk == Entity.id, isouter=single)
            .outerjoin(cur, cur.c.entity_fk == Entity.id)
            .order_by(pred.c.risk_score.desc().nulls_last(), Entity.entity_id)
        )
        category_column = func.upper(pred.c.risk_category)
        if severity:
            stmt = stmt.where(category_column == severity.upper())
    else:
        stmt = (
            select(*columns, null().label("pred_month"), null().label("risk_score"),
                   null().label("risk_category"), null().label("predicted_recall_12m"),
                   null().label("top_risk_factors"))
            .select_from(Entity)
            .join(cur, cur.c.entity_fk == Entity.id, isouter=single)
            .order_by(cur.c.spike_flag.desc().nulls_last(), cur.c.spike_ratio.desc().nulls_last(),
                      Entity.entity_id)
        )
        category_column = None
        if severity:
            wanted = "HIGH" if severity.upper() == "CRITICAL" else severity.upper()
            stmt = stmt.where(rule_severity == wanted)

    if single:
        stmt = stmt.where(Entity.id == entity_fk)
    if make:
        stmt = stmt.where(Entity.make == make.strip().upper())
    if category:
        stmt = stmt.where(category_column == category.strip().upper() if category_column is not None else false())
    if limit is not None:
        stmt = stmt.limit(limit)
    return stmt


def sample_complaints(db: Session, as_of: AsOf, entity_fks: Sequence[int], texts: bool = True) -> Dict[int, dict]:
    """Up to SAMPLE_SIZE complaints per entity (severe first, then newest) plus counts over the whole sample.
    With texts=False only the counts are read."""
    if not entity_fks:
        return {}
    crash_fire = or_(Complaint.crash.is_(True), Complaint.fire.is_(True))
    injury = or_(Complaint.injured > 0, Complaint.deaths > 0)
    by_entity = {"partition_by": Complaint.entity_fk}
    ranked = complaints_upto(
        select(
            Complaint.entity_fk, (Complaint.cdescr if texts else null()).label("cdescr"),
            func.row_number().over(
                order_by=(case((or_(crash_fire, injury), 1), else_=0).desc(),
                          Complaint.complaint_date.desc(), Complaint.cmplid.desc()),
                **by_entity,
            ).label("rn"),
            func.count().over(**by_entity).label("total"),
            func.count().filter(crash_fire).over(**by_entity).label("crash_fire"),
            func.count().filter(injury).over(**by_entity).label("injury"),
        ).where(Complaint.entity_fk.in_(entity_fks)),
        as_of,
    ).subquery("ranked")
    rows = db.execute(
        select(ranked).where(ranked.c.rn <= (SAMPLE_SIZE if texts else 1)).order_by(ranked.c.entity_fk, ranked.c.rn)
    ).all()
    samples: Dict[int, dict] = {}
    for row in rows:
        entry = samples.setdefault(row.entity_fk, {
            "texts": [], "total": row.total, "crash_fire": row.crash_fire, "injury": row.injury,
        })
        if row.cdescr:
            entry["texts"].append(row.cdescr)
    return samples


def known_recall(db: Session, as_of: AsOf, entity_fks: Sequence[int]) -> Dict[int, Recall]:
    """Latest recall per entity known by the end of as_of."""
    if not entity_fks:
        return {}
    stmt = (
        select(Recall)
        .where(Recall.entity_fk.in_(entity_fks))
        .ext(distinct_on(Recall.entity_fk))
        .order_by(Recall.entity_fk, Recall.recall_date.desc(), Recall.campno.desc())
    )
    return {r.entity_fk: r for r in db.scalars(recalls_known(stmt, as_of))}


_IMPACT_ORDER = {"Critical": 0, "High": 1, "Moderate": 2, "Low": 3}


def _rule_based_factors(row, sample: Optional[dict]) -> List[dict]:
    factors = []
    if row.spike_ratio is not None:
        ratio = row.spike_ratio
        expected = f"{row.expected:.1f}" if row.expected is not None else "n/a"
        factors.append({
            "factor": "Complaint volume vs baseline (rule-based)",
            "detail": f"{row.month_complaints} complaints this month vs {expected} expected ({ratio:.1f}x)",
            "impact": "Critical" if ratio >= 3 else "High" if ratio >= SPIKE_MODERATE_RATIO else "Moderate",
        })
    if row.poisson_p is not None:
        p = row.poisson_p
        factors.append({
            "factor": "Poisson spike test (rule-based)",
            "detail": f"p = {p:.2g} for this month's count against the baseline",
            "impact": "Critical" if p < 0.001 else "High" if p < 0.01 else "Moderate",
        })
    if row.rel_slope12 is not None:
        slope = row.rel_slope12
        factors.append({
            "factor": "12-month trend (rule-based)",
            "detail": f"Relative 12-month slope of {slope:+.2f}",
            "impact": "High" if slope >= 0.5 else "Moderate" if slope > 0 else "Low",
        })
    if sample and sample["total"]:
        total = sample["total"]
        for count, what, name in (
            (sample["crash_fire"], "a crash or fire", "Crash or fire reports"),
            (sample["injury"], "an injury or death", "Injury reports"),
        ):
            factors.append({
                "factor": f"{name} (rule-based)",
                "detail": f"{count} of {total} sampled complaints report {what}",
                "impact": "Critical" if count >= 3 else "High" if count else "Low",
            })
    return sorted(factors, key=lambda f: _IMPACT_ORDER[f["impact"]])


def _build_alerts(db: Session, as_of: AsOf, source: str, stmt: Select, texts: bool = True) -> List[dict]:
    """Shared row builder: main query, then one batched query each for samples and recalls."""
    rows = db.execute(stmt).all()
    fks = [row.fk for row in rows]
    samples = sample_complaints(db, as_of, fks, texts=texts)
    recalls = known_recall(db, as_of, fks)

    alerts = []
    for row in rows:
        sample = samples.get(row.fk)
        recall = recalls.get(row.fk)
        official = lead_time = None
        if recall is not None:
            official = {"recalled": True, "recall_date": recall.recall_date.isoformat(),
                        "campaign_id": recall.campno, "defect_summary": recall.defect_summary}
            if row.pred_month is not None and row.predicted_recall_12m and recall.recall_date >= row.pred_month:
                lead_time = _months_between(row.pred_month, recall.recall_date) or None

        if row.risk_category is not None:
            severity, severity_source = row.risk_category.upper(), "model"
        elif row.rule_severity is not None:
            severity, severity_source = row.rule_severity, "rule-based"
        else:
            severity = severity_source = None

        alerts.append({
            "entity_id": row.entity_id, "make": row.make, "model": row.model, "year": row.model_year,
            "component": row.system,
            "as_of_date": (row.pred_month or as_of.month).strftime("%Y-%m"),
            "risk_score": row.risk_score, "risk_category": row.risk_category,
            "predicted_recall_within_12m": row.predicted_recall_12m,
            "lead_time_months": lead_time,
            "complaint_count": int(row.complaint_count),
            "top_risk_factors": row.top_risk_factors or _rule_based_factors(row, sample),
            "official_recall": official,
            "sample_complaints": sample["texts"] if sample else [],
            "ranking_source": source,
            "spike_ratio": row.spike_ratio,
            "severity": severity, "severity_source": severity_source,
            "is_mock": row.source == "mock",
        })
    return alerts


def latest_alerts(
    db: Session, as_of: AsOf, *, make: Optional[str] = None, category: Optional[str] = None,
    severity: Optional[str] = None, limit: int = 50,
) -> List[dict]:
    """Alerts as of a month. In model mode, entities without a scored prediction are left out.
    sample_complaints is always empty here; the vehicle endpoint returns the texts."""
    source = ranking_source(db, as_of)
    stmt = _alert_select(as_of, source, make=make, category=category, severity=severity, limit=limit)
    return _build_alerts(db, as_of, source, stmt, texts=False)


def _entity_by_slug(db: Session, entity_id: str) -> Optional[Entity]:
    return db.scalar(select(Entity).where(Entity.entity_id == entity_id))


def vehicle_detail(db: Session, entity_id: str, as_of: AsOf) -> Optional[dict]:
    entity = _entity_by_slug(db, entity_id)
    if entity is None:
        return None
    source = ranking_source(db, as_of)
    alerts = _build_alerts(db, as_of, source, _alert_select(as_of, source, entity_fk=entity.id))
    return alerts[0] if alerts else None


def vehicle_history(db: Session, entity_id: str, as_of: AsOf) -> Optional[dict]:
    entity = _entity_by_slug(db, entity_id)
    if entity is None:
        return None
    rows = db.scalars(
        features_upto(select(MonthlyFeature), as_of)
        .where(MonthlyFeature.entity_fk == entity.id)
        .order_by(MonthlyFeature.month)
    ).all()
    return {
        "entity_id": entity.entity_id, "make": entity.make, "model": entity.model,
        "year": entity.model_year, "component": entity.system, "as_of_date": as_of.label,
        "is_mock": entity.source == "mock",
        "points": [
            {"month": r.month.strftime("%Y-%m"), "complaints": r.complaints, "expected": r.expected,
             "spike_ratio": r.spike_ratio, "poisson_p": r.poisson_p, "rel_slope12": r.rel_slope12,
             "spike_flag": r.spike_flag}
            for r in rows
        ],
    }


def empty_overview() -> dict:
    return {"as_of_date": None, "ranking_source": None, "groups_monitored": 0, "groups_flagged": 0,
            "complaints_this_month": 0, "complaints_last_month": 0, "complaints_change_pct": None,
            "recalls_last_12m": 0, "earliest_available_month": None, "latest_available_month": None,
            "severity_counts": dict.fromkeys(SEVERITIES, 0), "severity_source": None, "makes": [],
            "is_mock": False}


def _severity_counts(as_of: AsOf, source: str):
    """Scalar subquery: JSON object of severity -> number of groups, same rows as the alerts."""
    if source == RANKING_MODEL:
        pred = _latest_predictions(as_of)
        severity = func.upper(pred.c.risk_category)
        grouped = select(severity.label("severity"), func.count().label("n")).select_from(pred)
    else:
        cur = _month_features(as_of)
        severity = _rule_severity(cur)
        grouped = select(severity.label("severity"), func.count().label("n")).select_from(cur)
    grouped = grouped.where(severity.is_not(None)).group_by(severity).subquery()
    return select(func.json_object_agg(grouped.c.severity, grouped.c.n)).scalar_subquery()


def _makes(as_of: AsOf):
    """Scalar subquery: JSON list of {make, groups} for groups with data in the as_of month, sorted by make."""
    cur = _month_features(as_of)
    grouped = (
        select(Entity.make.label("make"), func.count().label("groups"))
        .select_from(cur).join(Entity, Entity.id == cur.c.entity_fk)
        .group_by(Entity.make).subquery()
    )
    item = func.json_build_object("make", grouped.c.make, "groups", grouped.c.groups)
    return select(func.json_agg(aggregate_order_by(item, grouped.c.make))).scalar_subquery()


def overview_kpis(db: Session, as_of: AsOf) -> dict:
    source = ranking_source(db, as_of)

    def month_total(month: date):
        return (features_upto(select(func.coalesce(func.sum(MonthlyFeature.complaints), 0)), as_of)
                .where(MonthlyFeature.month == month).scalar_subquery())

    if source == RANKING_MODEL:
        pred = _latest_predictions(as_of)
        flagged = select(func.count()).select_from(pred).where(pred.c.predicted_recall_12m.is_(True))
    else:
        flagged = features_upto(select(func.count()).select_from(MonthlyFeature), as_of).where(
            and_(MonthlyFeature.month == as_of.month, MonthlyFeature.spike_flag == 1))

    row = db.execute(select(
        features_upto(select(func.count(MonthlyFeature.entity_fk.distinct())), as_of)
        .scalar_subquery().label("monitored"),
        flagged.scalar_subquery().label("flagged"),
        month_total(as_of.month).label("this_month"),
        month_total(_months_back(as_of.month, 1)).label("last_month"),
        recalls_known(select(func.count(Recall.campno.distinct())), as_of)
        .where(Recall.recall_date >= _months_back(as_of.month, 11)).scalar_subquery().label("recalls"),
        select(func.min(MonthlyFeature.month)).scalar_subquery().label("earliest"),
        select(func.max(MonthlyFeature.month)).scalar_subquery().label("latest"),
        _severity_counts(as_of, source).label("severity_counts"),
        _makes(as_of).label("makes"),
        select(Entity.id).where(Entity.source == "mock").exists().label("is_mock"),
    )).one()

    this_month, previous = int(row.this_month), int(row.last_month)
    return {
        "as_of_date": as_of.label, "ranking_source": source,
        "groups_monitored": row.monitored, "groups_flagged": row.flagged,
        "complaints_this_month": this_month, "complaints_last_month": previous,
        "complaints_change_pct": round((this_month - previous) / previous * 100, 1) if previous else None,
        "recalls_last_12m": row.recalls,
        "earliest_available_month": row.earliest.strftime("%Y-%m") if row.earliest else None,
        "latest_available_month": row.latest.strftime("%Y-%m") if row.latest else None,
        "severity_counts": {sev: int((row.severity_counts or {}).get(sev, 0)) for sev in SEVERITIES},
        "severity_source": "model" if source == RANKING_MODEL else "rule-based",
        "makes": row.makes or [],
        "is_mock": bool(row.is_mock),
    }


def model_results(db: Session) -> List[dict]:
    rows = db.scalars(select(ModelResult).order_by(
        ModelResult.model_name, ModelResult.model_version, ModelResult.k.nulls_first())).all()
    return [
        {"model_name": r.model_name, "model_version": r.model_version,
         "eval_start": r.eval_start.isoformat() if r.eval_start else None,
         "eval_end": r.eval_end.isoformat() if r.eval_end else None,
         "k": r.k, "pr_auc": r.pr_auc, "roc_auc": r.roc_auc, "precision_at_k": r.precision_at_k,
         "false_alerts_per_month": r.false_alerts_per_month,
         "median_lead_time_months": r.median_lead_time_months,
         "extra_metrics": r.extra_metrics, "notes": r.notes, "is_mock": r.source == "mock"}
        for r in rows
    ]
