-- Gold: the last 12 full months. The current month is left out because recent reports are
-- still arriving (12% are filed more than a week after the offense).
select
    date_trunc('month', max(offense_at)) - interval 12 month as window_start,
    date_trunc('month', max(offense_at)) as window_end,
    max(reported_at) as data_as_of
from {{ ref('fct_incidents') }}
