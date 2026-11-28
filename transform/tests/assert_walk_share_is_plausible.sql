{{ config(severity='warn') }}
-- Warns if the walk lens falls outside 10% to 25% of reports, which would suggest the offense
-- names in seeds/offense_lenses.csv no longer match the city's data.
select lens, share
from {{ ref('agg_lens_mix') }}
where lens = 'walk' and (share < 0.10 or share > 0.25)
