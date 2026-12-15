-- A vehicle repeating an old position leaves no new row, so stale vehicles are found from
-- the other side: those the poll counted minus those with a recent position stored by then.
with fresh as (
    select p.operator, p.polled_at, count(distinct v.vehicle_id) as fresh_vehicles
    from {{ source('raw', 'feed_polls') }} as p
    join {{ source('raw', 'vehicle_positions') }} as v
        on v.operator = p.operator
        and v.fetched_at <= p.polled_at
        and v.observed_at >= p.polled_at - {{ var('stale_after_s') }} * interval '1 second'
        -- The collector accepts bus clocks up to 5 minutes ahead; this bound is for the index.
        and v.observed_at <= p.polled_at + interval '5 minutes'
    group by p.operator, p.polled_at
),

polls as (
    select
        p.operator,
        (p.polled_at at time zone 'Asia/Tokyo')::date as service_date,
        count(*) as polls,
        count(*) filter (where p.ok) as ok_polls,
        sum(p.vehicles) filter (where p.ok) as vehicles,
        sum(greatest(p.vehicles - coalesce(f.fresh_vehicles, 0), 0)) filter (where p.ok) as stale
    from {{ source('raw', 'feed_polls') }} as p
    left join fresh as f using (operator, polled_at)
    group by 1, 2
),

positions as (
    select
        operator,
        (fetched_at at time zone 'Asia/Tokyo')::date as service_date,
        count(*) as positions
    from {{ source('raw', 'vehicle_positions') }}
    group by 1, 2
)

select
    operator,
    service_date,
    polls,
    ok_polls,
    round(100.0 * ok_polls / polls, 1)::float8 as ok_pct,
    coalesce(positions, 0) as positions,
    round(100.0 * stale / nullif(vehicles, 0), 1)::float8 as stale_pct
from polls
left join positions using (operator, service_date)
