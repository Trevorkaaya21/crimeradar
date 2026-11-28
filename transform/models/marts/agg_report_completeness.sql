-- Gold: how complete the data is N days after an offense. Uses offenses 6 to 12 months before
-- the end of the analysis window, whose reports have had time to arrive.
with window_ as (
    select * from {{ ref('analysis_window') }}
),

settled as (
    select incidents.report_lag_days
    from {{ ref('fct_incidents') }} as incidents, window_
    where incidents.offense_at >= window_.window_end - interval 12 month
      and incidents.offense_at < window_.window_end - interval 6 month
      and incidents.report_lag_days >= 0
),

days as (
    select range as days_after_offense from range(1, 91)
)

select
    days.days_after_offense,
    avg(case when settled.report_lag_days <= days.days_after_offense then 1 else 0 end) as share_reported
from days
cross join settled
group by days.days_after_offense
order by days.days_after_offense
