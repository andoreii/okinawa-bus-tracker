-- Not a failure: says how many arrivals the delay limits removed from stop_arrivals.
{{ config(severity='warn') }}
select *
from {{ ref('int_stop_arrivals') }}
where delay_s not between -{{ var('max_early_s') }} and {{ var('max_late_s') }}
