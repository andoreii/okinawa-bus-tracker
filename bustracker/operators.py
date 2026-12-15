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
        Operator(
            "airport",
            "Okinawa Airport Shuttle",
            "沖縄エアポートシャトル",
            OTTOP_STATIC.format("360005005779"),
        ),
        Operator("karry", "Karry Kanko", "カリー観光", OTTOP_STATIC.format("3360002008754")),
        Operator(
            "junglia",
            "Junglia Express",
            "ジャングリア エクスプレス",
            OTTOP_STATIC.format("8290002032402"),
        ),
        Operator(
            "chatan",
            "Chatan Adventure Highway Bus",
            "北谷アドベンチャーハイウェイバス",
            OTTOP_STATIC.format("1000020470007_1"),
        ),
        Operator(
            "yomitan",
            "Yomitan Village Bus",
            "読谷村コミュニティバス",
            OTTOP_STATIC.format("7000020473243"),
        ),
        Operator(
            "okinawacity",
            "Okinawa City Loop Bus",
            "沖縄市循環バス",
            OTTOP_STATIC.format("5000020472115"),
        ),
        Operator(
            "uruma",
            "Uruma City Bus",
            "うるま市公共施設間連絡バス",
            OTTOP_STATIC.format("5000020472131"),
        ),
        Operator(
            "henza", "Henza Sogo Kaihatsu", "平安座総合開発", OTTOP_STATIC.format("1360001007585")
        ),
        Operator(
            "nakagusuku",
            "Nakagusuku Gosamaru Bus",
            "護佐丸バス 中城村",
            OTTOP_STATIC.format("5000020473286"),
        ),
        Operator(
            "itoman",
            "Itoman Ito-chan Bus",
            "いとちゃんバス 糸満市",
            OTTOP_STATIC.format("5000020472107"),
        ),
        Operator("nago", "Nago City Bus", "なご丸 名護市", OTTOP_STATIC.format("1000020472093")),
        Operator(
            "kunigami", "Kunigami Village Bus", "国頭村営バス", OTTOP_STATIC.format("5000020473014")
        ),
        Operator(
            "higashi",
            "Higashi Village Bus",
            "東村コミュニティバス",
            OTTOP_STATIC.format("4000020473031"),
        ),
        Operator(
            "iejima", "Iejima Kanko Bus", "伊江島観光バス", OTTOP_STATIC.format("7360001012407")
        ),
    ]
}
