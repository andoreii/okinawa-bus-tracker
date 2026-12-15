-- When two vehicles report the same trip, each stop takes the one with more votes.
select distinct on (a.feed_id, a.trip_id, a.service_date, a.stop_sequence)
    d.operator,
    a.feed_id,
    a.trip_id,
    d.route_id,
    a.service_date,
    a.stop_sequence,
    a.stop_id,
    a.scheduled_at,
    a.arrived_at,
    a.delay_s,
    a.distance_m
from {{ ref('int_stop_arrivals') }} as a
join {{ ref('int_trip_dates') }} as d using (feed_id, trip_id, service_date)
where a.delay_s between -{{ var('max_early_s') }} and {{ var('max_late_s') }}
order by a.feed_id, a.trip_id, a.service_date, a.stop_sequence, a.votes desc, a.arrived_at
