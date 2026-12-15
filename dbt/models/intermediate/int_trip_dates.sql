with spans as (
    select feed_id, trip_id, min(departure_s) as start_s, max(arrival_s) as end_s
    from {{ source('raw', 'gtfs_stop_times') }}
    group by feed_id, trip_id
)

select
    feeds.operator,
    trips.feed_id,
    trips.trip_id,
    trips.route_id,
    dates.service_date,
    {{ service_time('dates.service_date', 'spans.start_s') }} as starts_at,
    {{ service_time('dates.service_date', 'spans.end_s') }} as ends_at
from {{ source('raw', 'gtfs_trips') }} as trips
join {{ source('raw', 'gtfs_feeds') }} as feeds using (feed_id)
join spans using (feed_id, trip_id)
join {{ source('raw', 'gtfs_service_dates') }} as dates using (feed_id, service_id)
