{{ config(severity='warn') }}
-- Warns if the newest report is more than 3 days old: the daily sync may have stopped.
select max(reported_at) as newest_report
from {{ ref('fct_incidents') }}
having max(reported_at) < now()::timestamp - interval 3 day
