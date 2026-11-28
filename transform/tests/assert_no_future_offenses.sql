-- Fails if any offense is dated more than a day in the future (bad parsing or bad source data).
select offense_id, offense_at
from {{ ref('fct_incidents') }}
where offense_at > now()::timestamp + interval 1 day
