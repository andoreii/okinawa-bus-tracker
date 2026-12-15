from dataclasses import dataclass

OTTOP_STATIC = "https://api3.ottop.org/download/gtfs/ooXuXei4op7y/{}"
OTTOP_LIVE = "https://api.ottop.org/realtime/{}/vehiclePositions"


@dataclass(frozen=True)
class Operator:
    id: str
    name_en: str
    name_ja: str
    gtfs_url: str
    live_url: str | None = None
    poll_s: int = 15


OPERATORS = {
    o.id: o
    for o in [
        Operator(
            "nanjo",
            "Nanjo N-Bus",
            "Nバス 南城市",
            OTTOP_STATIC.format("3000020472158"),
            OTTOP_LIVE.format("3000020472158"),
        ),
        Operator(
            "tokyobus",
            "Tokyo Bus Okinawa",
            "東京バス 沖縄",
            OTTOP_STATIC.format("7011501003070"),
            OTTOP_LIVE.format("7011501003070"),
        ),
        Operator(
            "iriomote",
            "Iriomote Kotsu",
            "西表島交通",
            OTTOP_STATIC.format("2360001013046"),
            OTTOP_LIVE.format("2360001013046"),
        ),
        Operator(
            "yanbaru",
            "Yanbaru Express Bus",
            "やんばる急行バス",
            "https://api.gtfs-data.jp/v2/organizations/yanbaru-expressbus/feeds/yanbaru-express-bus/files/feed.zip",
            "https://gtfs.yanbaru-bus-navi.com/gtfs-rt/yanbaru/vehicle_position.pb",
        ),
        Operator("okinawabus", "Okinawa Bus", "沖縄バス", OTTOP_STATIC.format("2360001000457")),
        Operator("toyobus", "Toyo Bus", "東陽バス", OTTOP_STATIC.format("2360001015810")),
    ]
}
