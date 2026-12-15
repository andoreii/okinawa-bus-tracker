-- Positions without a feed_id or trip_id find no trip here and drop out.
with matched as (
    select distinct on (p.operator, p.vehicle_id, p.observed_at)
        p.vehicle_id,
        p.observed_at,
        p.lat,
        p.lon,
        d.feed_id,
        d.trip_id,
        d.service_date
    from {{ source('raw', 'vehicle_positions') }} as p
    join {{ ref('int_trip_dates') }} as d
        on d.feed_id = p.feed_id
        and d.trip_id = p.trip_id
        and d.service_date = coalesce(p.start_date, d.service_date)
        and p.observed_at between d.starts_at - {{ var('max_early_s') }} * interval '1 second'
            and d.ends_at + {{ var('max_late_s') }} * interval '1 second'
    order by
        p.operator,
        p.vehicle_id,
        p.observed_at,
        greatest(d.starts_at - p.observed_at, p.observed_at - d.ends_at, interval '0')
),

followed as (
    select
        *,
        lead(observed_at) over run as next_at,
        lead(lat) over run as next_lat,
        lead(lon) over run as next_lon
    from matched
    window run as (partition by feed_id, trip_id, service_date, vehicle_id order by observed_at)
)

select
    feed_id,
    trip_id,
    service_date,
    vehicle_id,
    observed_at,
    lat,
    lon,
    case when joined then next_at else observed_at end as to_at,
    case when joined then next_lat else lat end as to_lat,
    case when joined then next_lon else lon end as to_lon
from followed
cross join lateral (
    select coalesce(next_at - observed_at <= {{ var('max_position_gap_s') }} * interval '1 second', false)
        as joined
) as gap
