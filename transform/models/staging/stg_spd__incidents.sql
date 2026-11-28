-- Silver: typed and cleaned, one row per offense, no business logic yet.
with source as (
    select * from {{ source('bronze', 'spd_incidents') }}
)

select
    offense_id,
    {{ clean_text('report_number') }} as report_number,
    try_cast(offense_date as timestamp) as offense_at,
    try_cast(report_date_time as timestamp) as reported_at,
    {{ clean_text('nibrs_offense_code') }} as offense_code,
    {{ clean_text('nibrs_offense_code_description') }} as offense,
    {{ clean_text('nibrs_crime_against_category') }} as crime_against,
    {{ clean_text('offense_category') }} as offense_category,
    {{ clean_text('offense_sub_category') }} as offense_sub_category,
    {{ clean_text('nibrs_group_a_b') }} as nibrs_group,
    {{ clean_text('shooting_type_group') }} as shooting_type,
    {{ clean_text('block_address') }} as block_address,
    try_cast(latitude as double) as latitude,
    try_cast(longitude as double) as longitude,
    {{ clean_text('beat') }} as beat,
    {{ clean_text('sector') }} as sector,
    {{ clean_text('precinct') }} as precinct,
    {{ clean_text('neighborhood') }} as neighborhood,
    {{ clean_text('reporting_area') }} as reporting_area,
    {{ clean_text('census_block_2020') }} as census_block_2020,
    try_cast(_ingested_at as timestamptz) as ingested_at
from source
-- A few offenses appear twice with different shooting types: keep the more severe one.
qualify row_number() over (
    partition by offense_id
    order by case when shooting_type_group like 'Shooting%' then 0 else 1 end, shooting_type_group
) = 1
