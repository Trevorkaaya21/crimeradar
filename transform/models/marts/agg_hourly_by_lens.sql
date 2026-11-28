-- Gold: incidents by lens, day of week and hour, last 12 full months. Only reports with a real
-- time of day count (about 8.5% are stamped exactly midnight, which usually means unknown).
with window_ as (
    select * from {{ ref('analysis_window') }}
)

select
    incidents.lens,
    incidents.day_of_week,
    incidents.offense_hour,
    count(*) as incidents
from {{ ref('fct_incidents') }} as incidents, window_
where incidents.offense_at >= window_.window_start
  and incidents.offense_at < window_.window_end
  and incidents.is_time_known
group by all
order by lens, day_of_week, offense_hour
