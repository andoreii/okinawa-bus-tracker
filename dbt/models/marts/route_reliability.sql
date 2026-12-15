with route_names as (
    select distinct on (f.operator, r.route_id)
        f.operator,
        r.route_id,
        coalesce(
            nullif(concat_ws(' ', nullif(r.short_name, ''), nullif(nullif(r.long_name, ''), r.short_name)), ''),
            r.route_id
        ) as route_name
    from {{ source('raw', 'gtfs_routes') }} as r
    join {{ source('raw', 'gtfs_feeds') }} as f using (feed_id)
    order by f.operator, r.route_id, r.feed_id desc
)

select
    operator,
    route_id,
    coalesce(route_name, route_id) as route_name,
    count(distinct (feed_id, trip_id, service_date)) as trips_observed,
    count(*) as stop_arrivals,
    round(percentile_cont(0.5) within group (order by delay_s))::int as median_delay_s,
    round(percentile_cont(0.9) within group (order by delay_s))::int as p90_delay_s,
    round(100.0 * count(*) filter (where delay_s between -60 and 300) / count(*), 1)::float8
        as on_time_pct
from {{ ref('stop_arrivals') }}
left join route_names using (operator, route_id)
group by operator, route_id, route_name
