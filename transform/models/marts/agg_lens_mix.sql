-- Gold: share of reports in each lens over the last 12 full months.
with window_ as (
    select * from {{ ref('analysis_window') }}
),

recent as (
    select incidents.lens
    from {{ ref('fct_incidents') }} as incidents, window_
    where incidents.offense_at >= window_.window_start and incidents.offense_at < window_.window_end
)

select
    lens,
    count(*) as incidents,
    count(*) / sum(count(*)) over () as share
from recent
group by lens
order by incidents desc
