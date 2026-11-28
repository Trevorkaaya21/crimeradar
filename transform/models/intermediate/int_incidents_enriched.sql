-- Silver: adds the lens, time-of-day fields, reporting delay and a location check.
with incidents as (
    select * from {{ ref('stg_spd__incidents') }}
),

lenses as (
    select * from {{ ref('offense_lenses') }}
)

select
    incidents.*,
    coalesce(lenses.lens, 'other') as lens,
    cast(incidents.offense_at as date) as offense_day,
    hour(incidents.offense_at) as offense_hour,
    isodow(incidents.offense_at) as day_of_week,  -- 1 = Monday ... 7 = Sunday
    strftime(incidents.offense_at, '%H:%M:%S') <> '00:00:00' as is_time_known,
    (epoch(incidents.reported_at) - epoch(incidents.offense_at)) / 86400.0 as report_lag_days,
    -- The city hides the location of most sex offenses, homicides and kidnappings and about a third
    -- of assaults, to protect victims. Those rows have no coordinates on purpose.
    coalesce(incidents.block_address = 'REDACTED', false) as is_location_redacted,
    coalesce(
        incidents.latitude between 47.48 and 47.75 and incidents.longitude between -122.46 and -122.22,
        false
    ) as has_location
from incidents
left join lenses on incidents.offense = lenses.offense
