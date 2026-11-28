-- Fails if fewer than 95% of offenses whose location is NOT redacted by the city have coordinates
-- inside Seattle. (About 15% of all reports are redacted on purpose; see int_incidents_enriched.)
select avg(case when has_location then 1 else 0 end) as share_with_location
from {{ ref('fct_incidents') }}
where not is_location_redacted
having avg(case when has_location then 1 else 0 end) < 0.95
