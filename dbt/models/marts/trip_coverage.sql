with polls as (
    select
        operator,
        polled_at,
        coalesce(
            polled_at - lag(polled_at) over (partition by operator order by polled_at)
                > {{ var('max_poll_gap_s') }} * interval '1 second',
            true
        ) as is_new_period
    from {{ source('raw', 'feed_polls') }}
    where ok
),

numbered as (
    select
        *,
        count(*) filter (where is_new_period) over (partition by operator order by polled_at) as period
    from polls
),

periods as (
    select operator, min(polled_at) as from_at, max(polled_at) as to_at
    from numbered
    group by operator, period
),

-- A trip counts only in the timetable version that was the newest when it started.
versions as (
    select
        feed_id,
        loaded_at,
        lead(loaded_at, 1, 'infinity') over (partition by operator order by feed_id) as replaced_at
    from {{ source('raw', 'gtfs_feeds') }}
),

observed as (
    select distinct feed_id, trip_id, service_date from {{ ref('stop_arrivals') }}
)

select
    d.operator,
    d.service_date,
    count(*) as trips_scheduled,
    count(o.trip_id) as trips_observed,
    round(100.0 * count(o.trip_id) / count(*), 1)::float8 as observed_pct
from {{ ref('int_trip_dates') }} as d
join periods as p
    on p.operator = d.operator and d.starts_at >= p.from_at and d.ends_at <= p.to_at
join versions as v
    on v.feed_id = d.feed_id and d.starts_at >= v.loaded_at and d.starts_at < v.replaced_at
left join observed as o
    on o.feed_id = d.feed_id and o.trip_id = d.trip_id and o.service_date = d.service_date
group by d.operator, d.service_date
