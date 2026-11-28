-- Gold: the clean row-level table everything else builds on (ML, Tableau, the app).
select
    *,
    is_time_known and (offense_hour >= 20 or offense_hour < 5) as is_night
from {{ ref('int_incidents_enriched') }}
where offense_at is not null
