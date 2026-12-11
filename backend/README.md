# RecallRadar Backend API

Maintained by **Mahmoud & Faisal**.

Powered by **FastAPI** to serve real-time automotive defect risk assessments, fleet alerts, and the interactive Time Machine simulation.

## How to Run Locally

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

Python 3.12 is recommended. With conda: `conda create -p <dir> python=3.12`, then `pip install -r requirements.txt` inside it.

- Interactive OpenAPI Swagger Docs: `http://localhost:8000/docs`
- ReDoc Docs: `http://localhost:8000/redoc`

## API Endpoints

Every endpoint except the Time Machine and model results takes `as_of=YYYY-MM`. Without it, the latest month in `monthly_features` is used. An invalid value returns 422. Routes never filter dates themselves: all queries live in `app/queries.py` and use its as-of filters.

| Endpoint | Returns |
| :--- | :--- |
| `GET /api/alerts` | Ranked alerts (`VehicleAlert[]`). Params: `make`, `category`, `severity`, `limit` (default 50, max 500), `as_of`. |
| `GET /api/vehicles/{entity_id}` | One `VehicleAlert` with risk factors, sample complaints and the known recall. 404 for unknown IDs. |
| `GET /api/vehicles/{entity_id}/history` | `VehicleHistory`: monthly features up to `as_of`, by month. 404 for unknown IDs. |
| `GET /api/overview` | `Overview` KPIs for the dashboard. |
| `GET /api/model-results` | `ModelResultOut[]`: evaluation metrics per model version and k. |
| `GET /api/timemachine/{entity_id}` | Time Machine playback, still served from `app/mock_data.py`. 404 for unknown IDs. |

### Ranking mode

- **model**: at least one prediction with a non-null `risk_score` is dated on or before `as_of`. Alerts use each group's latest scored prediction up to `as_of`, ordered by `risk_score`. Groups without a scored prediction are left out of alerts (the vehicle endpoints still return them, with null scores).
- **spike_baseline**: no scored predictions yet. Alerts are that month's `monthly_features` rows, ordered by `spike_flag` then `spike_ratio` (nulls last). `risk_score`, `risk_category` and `predicted_recall_within_12m` are null.

Every alert carries `ranking_source` (`model` or `spike_baseline`) and `is_mock` (the group comes from mock data).

### Severity

`severity` filters in both modes and is returned on every alert with `severity_source`:

| Mode | `severity` value | `severity_source` |
| :--- | :--- | :--- |
| model | the prediction's `risk_category` | `model` |
| spike_baseline | `CRITICAL` or `HIGH`: `spike_flag = 1` (returned as `HIGH`)<br>`MODERATE`: `spike_ratio >= 1.5` and at least 5 complaints that month (the spike flag's minimum), without a flag<br>`LOW`: everything else | `rule-based` |

`category` filters on the model's `risk_category` only, as before, so it returns nothing in spike mode.

### Response notes

- `as_of_date` on an alert is the month of the prediction used (model mode) or the requested month (spike mode).
- `complaint_count`: complaints in `monthly_features` up to `as_of`. `spike_ratio`: the group's value in the `as_of` month.
- `sample_complaints`: up to 3 complaint texts dated on or before the end of `as_of`, crash/fire/injury/death first, then newest. Only `/api/vehicles/{entity_id}` returns them; `/api/alerts` returns an empty list to keep the payload small.
- `official_recall`: the latest recall with `recall_date` on or before the end of `as_of`, else null.
- `lead_time_months`: months from the prediction month to that recall, when the prediction said `predicted_recall_12m` and the recall came later. Null otherwise.
- `top_risk_factors`: from the prediction when present. Otherwise rule-based from the month's spike ratio vs expected, Poisson p-value, 12-month relative slope, and crash/fire and injury counts in the sampled complaints. Each name ends in `(rule-based)`, and counts state they come from the sample (e.g. `3 of 20 sampled complaints report a crash or fire`).
- Overview: `groups_monitored` has features up to `as_of`; `groups_flagged` is the latest prediction with `predicted_recall_12m` (model mode) or `spike_flag = 1` that month (spike mode); `complaints_change_pct` is null when last month is 0; `recalls_last_12m` counts campaigns dated in the 12 months ending with `as_of`; `earliest_available_month` and `latest_available_month` are the oldest and newest months in `monthly_features` (not limited by `as_of`, so the dashboard can bound its month picker).
- Overview `severity_counts`: groups per severity (`CRITICAL`, `HIGH`, `MODERATE`, `LOW`, always all four keys) for the `as_of` month, counted on the same rows as `/api/alerts` without filters or limit. Model mode uses the `risk_category` of each group's latest scored prediction up to `as_of`; spike mode uses the rule-based mapping above, so `CRITICAL` is always 0 there. `severity_source` is `model` or `rule-based`.
- Overview `makes`: every make with data in the `as_of` month, sorted by name, as `{make, groups}` with the number of groups. The dashboard's make filter uses it.
- Empty database or a month without data: `[]` for alerts, an overview of zeros and nulls, 404 for vehicles.

Each request runs a fixed number of SQL statements, whatever the number of groups (tested in `tests/test_api.py`): alerts 4, vehicle detail 5, history 2, overview 2, model results 1, plus 1 to find the latest month when `as_of` is omitted.

## Database

PostgreSQL. The shared team database is on Neon (free tier, 0.5 GB); a local Postgres works the same way.

### Configuration

Copy `.env.example` to `backend/.env` (git-ignored) and fill in:

| Variable | Used by | Notes |
| :--- | :--- | :--- |
| `DATABASE_URL` | API | Pooled connection (Neon `-pooler` host). |
| `DIRECT_DATABASE_URL` | `init_db`, loaders, `seed_mock`, tests | Direct (non-pooled) connection. Staging temp tables and `COPY` need a session-level connection that PgBouncer transaction pooling can't guarantee. Falls back to `DATABASE_URL` when unset (local Postgres). |

Both accept `postgresql://` or `postgresql+psycopg://` URLs.

### Tables

| Table | Key | Content |
| :--- | :--- | :--- |
| `entities` | `id`; unique `entity_id` slug and unique (make, model, model_year, system) | One complaint group. |
| `monthly_features` | (entity_fk, month) | Monthly counts and spike/trend features from the time-series pipeline. |
| `predictions` | (entity_fk, month, model_version) | Model output. Score fields are nullable until a model exists. |
| `complaints` | `cmplid` | Capped sample of real NHTSA complaints per entity, with text and crash/fire/injury/death fields. |
| `recalls` | (campno, entity_fk) | NHTSA recall campaigns matched to entities. |
| `model_results` | `id`; unique (model_name, model_version, k) | Evaluation metrics per model. |

`entities`, `predictions`, `complaints`, `recalls` and `model_results` have a `source` column: `nhtsa` or `mock`.

### No-future-data rule

`app/queries.py` holds the only date filters for as-of queries. For an `as_of` month:

- `monthly_features` and `predictions`: `month <= as_of`
- `complaints`: `complaint_date <= last day of as_of month`
- `recalls`: known only if `recall_date <= last day of as_of month`

## Group key normalization

`app/entity_key.py`, used by every loader:

- Text: trim, uppercase, collapse repeated spaces.
- `""`, `NAN`, `NONE`, `NULL`, `UNKNOWN` are treated as missing; rows with any missing key part are rejected.
- `system`: the part of the NHTSA component before the first `:`.
- `model_year`: exactly 4 digits (`2016` or `2016.0`), between 1950 and the current year + 2. Anything else is rejected.
- `entity_id`: lowercase slug, e.g. `ford_explorer_2016_suspension`. If two keys give the same slug (`CR-V` and `CR V`), the later one gets a 6-character hash suffix.

## Data contract

### monthly_features (time-series pipeline output)

`data/processed/monthly_features.parquet` (or `.csv`). One row per group per month, unique on make + model + model_year + system + month.

| Column | Type | Rule |
| :--- | :--- | :--- |
| `make` | text | uppercase, trimmed |
| `model` | text | uppercase, trimmed |
| `model_year` | int | 4 digits |
| `system` | text | NHTSA component before the first `:` |
| `month` | date | first day of the month |
| `complaints` | int | complaints counted by DATEA, 0 for empty months |
| `expected` | float | nullable for each group's first 12 months |
| `spike_ratio` | float | nullable for each group's first 12 months |
| `poisson_p` | float | nullable for each group's first 12 months |
| `slope12` | float | nullable for each group's first 12 months |
| `rel_slope12` | float | nullable for each group's first 12 months |
| `spike_flag` | int | 0 or 1 |

Rows are rejected for: missing make/model/system, invalid model_year, invalid month, month not first of month, invalid complaints count (missing, negative or not whole), non-numeric float value, spike_flag not 0/1, duplicate key in the file (first row kept).

### predictions (model output)

`data/processed/predictions.parquet` (or `.csv`). One row per group per month per model version, unique on make + model + model_year + system + month + model_version.

| Column | Type | Rule |
| :--- | :--- | :--- |
| `make`, `model`, `model_year`, `system`, `month` | | as in monthly_features |
| `risk_score` | float | 0 to 1 |
| `risk_category` | text | `CRITICAL`, `HIGH`, `MODERATE` or `LOW` (case-insensitive) |
| `predicted_recall_12m` | int | 0 or 1 |
| `model_version` | text | trimmed, up to 100 characters |
| `top_risk_factors` | JSON | optional column. A list of `{"factor", "detail", "impact"}` objects, all non-empty text; `impact` is `Critical`, `High`, `Moderate` or `Low` (case-insensitive). Empty or `[]` is stored as null, and the API then builds rule-based factors. |

Rows are rejected for: missing make/model/system, invalid model_year, invalid month, month not first of month, risk_score missing or outside 0-1, invalid risk_category, predicted_recall_12m not 0/1, missing or too long model_version, invalid top_risk_factors, no matching entity, duplicate key in the file (first row kept).

Predictions only attach to groups already loaded by `load_features`; they never create entities. When a group has several model versions in the same month, the API uses the one first inserted most recently (reloads keep the original insert time), then the highest `model_version`.

### model_results (model evaluation)

`data/processed/model_results.csv` (`.parquet` also accepted). One row per model_name + model_version + k.

| Column | Type | Rule |
| :--- | :--- | :--- |
| `model_name` | text | required, up to 100 characters |
| `model_version` | text | required, up to 100 characters |
| `eval_start`, `eval_end` | date | ISO date, nullable; eval_end not before eval_start |
| `pr_auc`, `roc_auc`, `precision_at_k` | float | 0 to 1, nullable |
| `k` | int | 1 or more, nullable (a model with no top-k metric) |
| `false_alerts_per_month` | float | 0 or more, nullable |
| `median_lead_time_months` | float | nullable |
| `notes` | text | optional column |

Rows are rejected for: missing or too long model_name/model_version, invalid eval_start/eval_end, eval_end before eval_start, invalid k, a non-numeric or out-of-range metric, duplicate model_name + model_version + k in the file (first row kept). `extra_metrics` is not part of the file and is left unchanged on reload.

### Raw NHTSA files

Read directly from `data/raw/` (git-ignored), tab-separated, no header, latin-1. Download from NHTSA:

- `FLAT_CMPL.zip`: https://static.nhtsa.gov/odi/ffdd/cmpl/FLAT_CMPL.zip
- `FLAT_RCL_POST_2010.zip`: https://static.nhtsa.gov/odi/ffdd/rcl/FLAT_RCL_POST_2010.zip

| File | Columns used (0-based position) |
| :--- | :--- |
| `FLAT_CMPL.txt` | CMPLID (0), ODINO (1), MAKETXT (3), MODELTXT (4), YEARTXT (5), CRASH (6), FIRE (8), INJURED (9), DEATHS (10), COMPDESC (11), DATEA (15), CDESCR (19) |
| `FLAT_RCL_POST_2010.txt` | CAMPNO (1), MAKETXT (2), MODELTXT (3), YEARTXT (4), COMPNAME (6), RCDATE (15), DESC_DEFECT (19) |

Complaint dates use DATEA; recall dates use RCDATE. Column positions and names are mapped in one place: `scripts/load_common.py`.

## Loading data

Run from `backend/`. Every loader is an idempotent upsert, reads in chunks, and prints rows read, loaded (inserted/updated), rejected per reason, and the estimated DB size. `--rejects-out FILE.csv` writes rejected rows with their reason.

Load order:

```bash
python -m app.db.init_db                 # create tables
python -m scripts.seed_mock --clear      # remove mock rows (loaders refuse to run while they exist)
python -m scripts.load_features          # entities + monthly_features; --path to override the file
python -m scripts.load_complaints        # needs entities; --max-per-entity 20 --per-year 3 --dry-run
python -m scripts.load_recalls           # needs entities; --dry-run
python -m scripts.load_predictions       # needs entities; --path to override the file
python -m scripts.load_model_results     # --path to override the file
```

- Only entities in `monthly_features` are created. Complaints and recalls for other groups are rejected as "no matching entity".
- Complaints: per entity, up to `--per-year` per calendar year (crash/fire/injury/death first, then most recent), then at most `--max-per-entity` in total, picked round-robin across years so every period has excerpts. The text is read only for the selected complaints.
- Complaints and recalls are a full replace of `source='nhtsa'` rows: rows no longer selected are removed.
- Predictions and model results are upserted on their key and never removed: rows missing from a later file stay. Load a new model run under a new `model_version`.
- `--dry-run` reports what would be loaded without writing.

### Mock data

`python -m scripts.seed_mock` loads `app/mock_data.py` with `source='mock'` (negative complaint IDs) so the API works before real data exists. Monthly counts come from the Time Machine timelines; predictions are seeded only at each mock alert's own month, so `/api/alerts` shows the mock alerts as written. It refuses to run once real data is loaded. `python -m scripts.seed_mock --clear` removes it.

## Tests

```bash
python -m pytest
```

Tests use `DIRECT_DATABASE_URL` in a throwaway schema `rr_test_<random>`, dropped at the end even when a test fails. Sample files are generated in a temporary directory and deleted afterwards. Without a database URL the DB tests are skipped.
