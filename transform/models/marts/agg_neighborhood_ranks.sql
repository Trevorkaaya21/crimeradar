-- Gold: how neighborhoods rank on all reports versus walker-relevant crime at night (8pm to 5am),
-- last 12 full months. Shows that the "worst" places change when you ask the right question.
with window_ as (
    select * from {{ ref('analysis_window') }}
),

counts as (
    select
        incidents.neighborhood,
        count(*) as all_incidents,
        count(*) filter (where incidents.lens = 'walk' and incidents.is_night) as walk_night_incidents
    from {{ ref('fct_incidents') }} as incidents, window_
    where incidents.offense_at >= window_.window_start
      and incidents.offense_at < window_.window_end
      and incidents.neighborhood is not null
    group by incidents.neighborhood
)

select
    neighborhood,
    all_incidents,
    walk_night_incidents,
    rank() over (order by all_incidents desc) as all_rank,
    rank() over (order by walk_night_incidents desc) as walk_night_rank,
    rank() over (order by all_incidents desc) - rank() over (order by walk_night_incidents desc) as places_moved_up
from counts
order by walk_night_rank
