-- Gold: daily counts per lens across all stored history, for trend lines in Tableau.
select
    offense_day,
    lens,
    count(*) as incidents
from {{ ref('fct_incidents') }}
group by all
order by offense_day, lens
