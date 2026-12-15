select
    operator,
    route_id,
    extract(hour from scheduled_at at time zone 'Asia/Tokyo')::int as hour,
    count(*) as stop_arrivals,
    round(percentile_cont(0.5) within group (order by delay_s))::int as median_delay_s
from {{ ref('stop_arrivals') }}
group by 1, 2, 3
