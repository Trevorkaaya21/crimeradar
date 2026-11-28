# Data contract

What the pipeline promises to the backend (B) and the frontend (C). `make export` writes these to
`data/exports/app/*.parquet` (and the same tables as CSV in `data/exports/tableau/`). Columns are
only added, never renamed or removed, without a pull request that all three of us review.

## `incidents.parquet`: one row per offense since Jan 1 two years ago

| Column | Type | Meaning |
| --- | --- | --- |
| `offense_id` | text | Unique ID of the offense |
| `offense_at` | timestamp | When it happened, Seattle local time |
| `offense_day` | date | Date part of `offense_at` |
| `offense_hour` | integer | 0 to 23 |
| `day_of_week` | integer | 1 = Monday to 7 = Sunday |
| `day_name` | text | Monday to Sunday |
| `is_time_known` | boolean | False when the time is exactly midnight (usually unknown) |
| `is_night` | boolean | 8pm to 5am, known times only |
| `lens` | text | `walk`, `park`, `home` or `other` |
| `offense` | text | NIBRS offense name, for example "Robbery" |
| `crime_against` | text | PERSON, PROPERTY, SOCIETY, ANY or NOT_A_CRIME |
| `offense_category` | text | VIOLENT CRIME, PROPERTY CRIME or ALL OTHER |
| `neighborhood`, `precinct`, `beat` | text | Police geography |
| `latitude`, `longitude` | number | Block-level location; NULL when redacted |
| `has_location` | boolean | Coordinates fall inside Seattle |
| `is_location_redacted` | boolean | The city hid the location to protect a victim |
| `report_lag_days` | number | Days between the offense and the report |

Routing uses rows where `has_location` is true. Say in the app that redacted crimes (about 40% of
the walk lens) are not on the map.

## Summary tables

| File | Grain |
| --- | --- |
| `hourly_by_lens.parquet` | lens × day_of_week × offense_hour, last 12 full months |
| `lens_mix.parquet` | lens, with `incidents` and `share` |
| `neighborhood_ranks.parquet` | neighborhood, with all-report and walker-at-night ranks |
| `report_completeness.parquet` | days_after_offense (1 to 90) → share_reported |
| `daily_by_lens.parquet` | offense_day × lens |
| `analysis_window.parquet` | one row: window_start, window_end, data_as_of |

## Coming next (draft, for the team to agree)

`risk_by_segment_hour.parquet` from the risk model: `segment_id`, `lens`, `day_type`
(weekday or weekend), `hour`, `expected_incidents`, `observed_incidents`, `model_version`.
