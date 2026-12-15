{% set run = 'feed_id, trip_id, service_date, vehicle_id' %}

-- Votes: how many other stops of the trip have a pass on the right side of this one, earlier
-- for the stops before it and later for the stops after it. The timetable has no say, so a
-- late bus is never matched to the pass that looks most punctual.
with voted as (
    select
        p.*,
        count(distinct other.stop_sequence) as votes,
        min(other.passed_at) filter (
            where other.stop_sequence > p.stop_sequence and other.stop_id <> p.stop_id
        ) as next_stop_at
    from {{ ref('int_stop_passes') }} as p
    left join {{ ref('int_stop_passes') }} as other
        on (other.feed_id, other.trip_id, other.service_date, other.vehicle_id)
            = (p.feed_id, p.trip_id, p.service_date, p.vehicle_id)
        and (
            (other.stop_sequence < p.stop_sequence and other.passed_at < p.passed_at)
            or (other.stop_sequence > p.stop_sequence and other.passed_at > p.passed_at)
        )
    group by
        p.feed_id, p.trip_id, p.service_date, p.vehicle_id, p.stop_sequence, p.stop_id,
        p.stop_lat, p.stop_lon, p.is_first, p.pass, p.pass_from, p.pass_to, p.scheduled_at,
        p.passed_at, p.distance_m
),

-- On equal votes: the first arrival, but at the first stop the last departure before the bus
-- got to another stop.
best as (
    select distinct on ({{ run }}, stop_sequence) *
    from voted
    order by
        {{ run }},
        stop_sequence,
        votes desc,
        case when is_first then next_stop_at end,
        case when is_first then passed_at end desc,
        passed_at
)

select
    {{ run }},
    stop_sequence,
    stop_id,
    scheduled_at,
    passed_at as arrived_at,
    round(extract(epoch from passed_at - scheduled_at))::int as delay_s,
    round(distance_m::numeric, 1)::float8 as distance_m,
    votes
from best
-- Two stops in the wrong order, or one pass used for two visits to the same place, cannot both
-- be right: the one with fewer votes goes, and on equal votes both go. The stop across the road
-- on the way back is the same place, but two neighbours in the timetable are not.
where not exists (
    select
    from best as other
    where (other.feed_id, other.trip_id, other.service_date, other.vehicle_id)
        = (best.feed_id, best.trip_id, best.service_date, best.vehicle_id)
        and other.votes >= best.votes
        and (
            (other.stop_sequence < best.stop_sequence and other.passed_at > best.passed_at)
            or (other.stop_sequence > best.stop_sequence and other.passed_at < best.passed_at)
            or (
                other.stop_sequence <> best.stop_sequence
                and other.pass_from <= best.pass_to
                and other.pass_to >= best.pass_from
                and (
                    other.stop_id = best.stop_id
                    or (
                        abs(other.stop_sequence - best.stop_sequence) > 1
                        and {{ haversine_m('other.stop_lat', 'other.stop_lon', 'best.stop_lat', 'best.stop_lon') }}
                            <= {{ var('stop_radius_m') }}
                    )
                )
            )
        )
)
