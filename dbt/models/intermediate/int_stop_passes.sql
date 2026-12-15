-- shortcut: full rebuild compares every position with every stop of its trip,
-- make this and int_trip_positions incremental by service_date when a build takes minutes
with calls as (
    select
        times.feed_id,
        times.trip_id,
        times.stop_sequence,
        times.stop_id,
        stops.lat as stop_lat,
        stops.lon as stop_lon,
        times.arrival_s,
        times.departure_s,
        times.stop_sequence = min(times.stop_sequence) over (partition by times.feed_id, times.trip_id)
            as is_first
    from {{ source('raw', 'gtfs_stop_times') }} as times
    join {{ source('raw', 'gtfs_stops') }} as stops using (feed_id, stop_id)
),

-- How far along the line between two positions the bus is closest to the stop, 0 to 1.
-- Flat geometry is exact enough over a few hundred metres.
closest as (
    select
        *,
        coalesce(greatest(0, least(1,
            (
                (stop_lon - lon) * (to_lon - lon) * cos(radians(stop_lat)) ^ 2
                + (stop_lat - lat) * (to_lat - lat)
            ) / nullif(((to_lon - lon) * cos(radians(stop_lat))) ^ 2 + (to_lat - lat) ^ 2, 0)
        )), 0) as share
    from {{ ref('int_trip_positions') }}
    join calls using (feed_id, trip_id)
),

measured as (
    select
        *,
        observed_at + share * (to_at - observed_at) as near_at,
        {{ haversine_m('stop_lat', 'stop_lon', 'lat + share * (to_lat - lat)', 'lon + share * (to_lon - lon)') }}
            as near_m,
        {{ haversine_m('stop_lat', 'stop_lon', 'lat', 'lon') }} as from_m,
        {{ haversine_m('stop_lat', 'stop_lon', 'to_lat', 'to_lon') }} as to_m
    from closest
),

in_range as (
    select
        *,
        observed_at is distinct from lag(to_at) over (
            partition by feed_id, trip_id, service_date, vehicle_id, stop_sequence
            order by observed_at
        ) as is_new_pass
    from measured
    where near_m <= {{ var('stop_radius_m') }}
),

numbered as (
    select
        *,
        count(*) filter (where is_new_pass) over (
            partition by feed_id, trip_id, service_date, vehicle_id, stop_sequence
            order by observed_at
        ) as pass
    from in_range
)

select
    feed_id,
    trip_id,
    service_date,
    vehicle_id,
    stop_sequence,
    stop_id,
    stop_lat,
    stop_lon,
    is_first,
    pass,
    min(observed_at) as pass_from,
    max(to_at) as pass_to,
    {{ service_time('service_date', 'case when is_first then departure_s else arrival_s end') }}
        as scheduled_at,
    case when is_first then max(near_at) else min(near_at) end as passed_at,
    min(near_m) as distance_m
from numbered
group by
    feed_id, trip_id, service_date, vehicle_id, stop_sequence, stop_id, stop_lat, stop_lon,
    is_first, pass, arrival_s, departure_s
-- Without a position outside the circle before the arrival (after the departure, at the first
-- stop) the bus may have been there for any length of time, so the moment is unknown.
having case
    when is_first then (array_agg(to_m order by observed_at desc))[1]
    else (array_agg(from_m order by observed_at))[1]
end > {{ var('stop_radius_m') }}
