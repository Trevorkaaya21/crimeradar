# Presentation charts

`make charts` redraws these from the latest data: 1920×1080 PNGs for slides, plus SVGs for the
poster. Every title is computed from the data, so the numbers stay current. The numbers below are
for Nov 2025 to Oct 2026.

| Chart | Point to make (say it in one sentence) |
| --- | --- |
| `01_lens_mix` | 84% of reports can't happen to someone walking, so a raw crime map mostly shows parked cars and buildings. |
| `02_hourly_by_lens` | Different people face different risks at different hours: walkers at 8pm, parked cars at 6pm, homes at 4am. |
| `03_neighborhood_rank_shift` | Ask the right question and the map changes: Pioneer Square climbs 8 places, Queen Anne drops 6. |
| `04_walk_week_heatmap` | Crimes against walkers run 38% higher on weekend nights, peaking at Saturday 11pm and Sunday 1am. |
| `05_report_completeness` | Only 57% of reports arrive within a day, so the app marks the last 14 days as incomplete. |
| `06_walk_night_map` | After 8pm, crimes against walkers cluster downtown and on Capitol Hill, and we say what the map can't show. |

Suggested order for a 5-minute talk: 01 (the hook), 02, 06, 03, 05 (honesty), then the live demo.
Add a screenshot of the dbt lineage graph (`make docs`) for the data engineering slide.

Colors are consistent across every chart and the Tableau dashboard: Walk blue, Park orange,
Home green, Other gray. They were checked for color-blind readers.
