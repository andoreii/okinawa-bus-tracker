create schema if not exists raw;

-- One row per distinct timetable file. Trip ids change between versions,
-- so every timetable row and every position points at the version it belongs to.
create table if not exists raw.gtfs_feeds (
    feed_id    bigint generated always as identity primary key,
    operator   text not null,
    sha256     text not null,
    loaded_at  timestamptz not null default now(),
    unique (operator, sha256)
);

create table if not exists raw.gtfs_routes (
    feed_id bigint not null references raw.gtfs_feeds on delete cascade,
    route_id text not null,
    short_name text,
    long_name text,
    color text,
    primary key (feed_id, route_id)
);

create table if not exists raw.gtfs_stops (
    feed_id bigint not null references raw.gtfs_feeds on delete cascade,
    stop_id text not null,
    name_ja text not null,
    name_en text,
    lat double precision not null,
    lon double precision not null,
    primary key (feed_id, stop_id)
);

create table if not exists raw.gtfs_trips (
    feed_id bigint not null references raw.gtfs_feeds on delete cascade,
    trip_id text not null,
    route_id text not null,
    service_id text not null,
    headsign text,
    direction_id smallint,
    shape_id text,
    primary key (feed_id, trip_id)
);

-- Seconds after midnight Japan time. Values above 86400 belong to the previous service day.
create table if not exists raw.gtfs_stop_times (
    feed_id bigint not null references raw.gtfs_feeds on delete cascade,
    trip_id text not null,
    stop_sequence integer not null,
    stop_id text not null,
    arrival_s integer not null,
    departure_s integer not null,
    primary key (feed_id, trip_id, stop_sequence)
);

-- False where the bus only lets people off.
alter table raw.gtfs_stop_times add column if not exists pickup boolean not null default true;

create table if not exists raw.gtfs_shapes (
    feed_id bigint not null references raw.gtfs_feeds on delete cascade,
    shape_id text not null,
    sequence integer not null,
    lat double precision not null,
    lon double precision not null,
    primary key (feed_id, shape_id, sequence)
);

-- calendar.txt and calendar_dates.txt expanded to one row per running date.
create table if not exists raw.gtfs_service_dates (
    feed_id bigint not null references raw.gtfs_feeds on delete cascade,
    service_id text not null,
    service_date date not null,
    primary key (feed_id, service_id, service_date)
);

create table if not exists raw.vehicle_positions (
    operator text not null,
    vehicle_id text not null,
    observed_at timestamptz not null,
    fetched_at timestamptz not null,
    feed_id bigint references raw.gtfs_feeds,
    trip_id text,
    start_date date,
    route_id text,
    lat double precision not null,
    lon double precision not null,
    bearing real,
    stop_sequence integer,
    primary key (operator, vehicle_id, observed_at)
);
create index if not exists vehicle_positions_trip on raw.vehicle_positions (feed_id, trip_id);
create index if not exists vehicle_positions_time on raw.vehicle_positions (observed_at);

create table if not exists raw.feed_polls (
    operator text not null,
    polled_at timestamptz not null,
    ok boolean not null,
    http_status integer,
    vehicles integer,
    error text,
    primary key (operator, polled_at)
);
