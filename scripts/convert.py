#!/usr/bin/env python3
"""data-draft/ の名前ベースCSVを、仕様書§8の正式スキーマ（IDベース）へ変換する。
手作業マスター（operators / notices / exceptions / 運休航路）はこのスクリプト内の定義を使う。
使い方: python3 scripts/convert.py
"""
import csv, os, re, sys, calendar
from collections import OrderedDict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DRAFT = os.path.join(ROOT, "data-draft")
DATA = os.path.join(ROOT, "data")
os.makedirs(DATA, exist_ok=True)

def read_csv(path):
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))

def write_csv(name, fieldnames, rows):
    path = os.path.join(DATA, name)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in fieldnames})
    print(f"{name}: {len(rows)} rows")

# ---------------- operators (hand-maintained) ----------------
OPERATORS = [
    # id, name, official_url, status_url, reservation_url, phone, note
    ("kyushu", "九州商船", "https://kyusho.co.jp/", "https://kyusho.co.jp/status",
     "https://www2.kyusho.co.jp/", "0570-017-510", "予約センター"),
    ("goto-sangyo", "五島産業汽船", "https://www.goto-sangyo.co.jp/", "https://www.goto-sangyo.co.jp/",
     "", "0959-42-3939", "運航状況は公式サイトトップに掲載。乗船には予約が必要（鯛ノ浦本社）"),
    ("nomo", "野母商船", "https://www.nomo.co.jp/taiko/", "https://www.nomo.co.jp/taiko/",
     "https://order.nomo.co.jp/", "0570-01-0510", "フェリー太古。運航情報は公式サイトのお知らせで告知"),
    ("goto-ryokakusen", "五島旅客船株式会社", "https://goto-ryokyakusen.com/", "https://goto-ryokyakusen.com/",
     "", "0959-72-8151", "運航状況は公式サイトトップに掲載。予約は電話のみ（福江営業所）"),
    ("sakito", "崎戸商船", "", "",
     "", "0956-25-6118", "公式サイトなし。航路情報は佐世保旅客船協会・西海市のページと九州のりものinfoを参照（のりものinfoは現在メンテナンス中）"),
]
OP_NAME2ID = {name: oid for oid, name, *_ in OPERATORS}
# draft operator names -> id
OP_NAME2ID["五島旅客船株式会社"] = "goto-ryokakusen"

write_csv("operators.csv",
          ["operator_id", "name", "official_url", "status_url", "reservation_url", "phone", "note"],
          [dict(zip(["operator_id", "name", "official_url", "status_url", "reservation_url", "phone", "note"], o))
           for o in OPERATORS])

# ---------------- ports ----------------
ports = read_csv(os.path.join(DRAFT, "ports.csv"))
write_csv("ports.csv", list(ports[0].keys()), ports)
PORT_NAME2ID = {p["name"]: p["port_id"] for p in ports}
PORT_NAME2ID["奈留島"] = "naru"

def port_id(name, operator_id):
    pid = PORT_NAME2ID.get(name)
    if not pid:
        raise SystemExit(f"unknown port: {name}")
    return pid

# ---------------- stop_times conversion ----------------
STOP_FILES = ["kyushu_stop_times.csv", "goto-sangyo_stop_times.csv", "nomo_stop_times.csv",
              "goto-ryokakusen_stop_times.csv", "sakito_stop_times.csv"]

def route_for(operator_id, route_name, vessel):
    """(route_id, route_name, vessel_type) を返す"""
    if operator_id == "kyushu":
        if vessel == "ジェットフォイル":
            return ("kyushu-nagasaki-goto-jf", "長崎〜五島", "ジェットフォイル")
        if vessel.startswith("フェリー") and route_name == "長崎〜五島":
            return ("kyushu-nagasaki-goto-ferry", "長崎〜五島", "フェリー")
        if vessel.startswith("高速船"):
            return ("kyushu-sasebo-kamigoto-hs", "佐世保〜上五島", "高速船")
        if vessel.startswith("フェリー"):
            return ("kyushu-sasebo-kamigoto-ferry", "佐世保〜上五島", "フェリー")
    if operator_id == "goto-sangyo":
        return ("goto-sangyo-tainoura-nagasaki", "鯛ノ浦〜長崎", "高速船")
    if operator_id == "nomo":
        return ("nomo-hakata-fukue", "博多〜福江", "フェリー")
    if operator_id == "goto-ryokakusen":
        if vessel == "OCEAN":
            return ("ryokakusen-ocean", "郷ノ首〜福江", "フェリー（OCEAN）")
        return ("ryokakusen-taiyo", "郷ノ首〜福江", "高速船（TAIYO）")
    if operator_id == "sakito":
        return ("sakito-tomosumi-sasebo", "友住〜佐世保", "フェリー")
    raise SystemExit(f"route mapping missing: {operator_id} {route_name} {vessel}")

def pattern_kind(name):
    if "ドック" in name:
        return "例外（ドック）"
    if "特別ダイヤ" in name:
        return "例外（特別ダイヤ）"
    if name.startswith("秋冬") or name.startswith("夏期") or name.startswith("冬期") or "春夏" in name:
        return "季節"
    return "通常"

patterns = OrderedDict()   # key -> row
trips = OrderedDict()      # trip_id -> row
stop_rows = []
routes = OrderedDict()

def slug(s):
    return re.sub(r"[^0-9A-Za-z]+", "-", s).strip("-").lower()

LABEL_MAP = {"下り便": "down", "上り便": "up", "下り": "down", "上り": "up"}

def trip_label_of(raw):
    s = LABEL_MAP.get(str(raw), str(raw))
    s = re.sub(r"便$", "", s)
    return slug(s) or "t"

for fn in STOP_FILES:
    rows = read_csv(os.path.join(DRAFT, fn))
    op_prefix = fn.split("_")[0]
    for r in rows:
        op_id = OP_NAME2ID[r["operator"]]
        rid, rname, vtype = route_for(op_id, r["route"], r["vessel"])
        if rid not in routes:
            routes[rid] = {"route_id": rid, "operator_id": op_id, "name": rname,
                           "vessel_type": vtype, "reservation_required": "", "checkin_deadline_min": "",
                           "suspended": "", "note": ""}
        pkey = (op_id, r["pattern"], r["valid_from"], r["valid_to"])
        if pkey not in patterns:
            pid = f"{op_prefix}-{slug(r['pattern']) or 'normal'}-{len([k for k in patterns if k[0]==op_id])+1}"
            patterns[pkey] = {"pattern_id": pid, "operator_id": op_id, "name": r["pattern"],
                              "kind": pattern_kind(r["pattern"]),
                              "valid_from": r["valid_from"], "valid_to": r["valid_to"]}
        pid = patterns[pkey]["pattern_id"]
        tkey = (rid, pid, r["trip"], r["direction"])
        trip_label = trip_label_of(r["trip"])
        pseq = pid.rsplit("-", 1)[-1]
        trip_id = f"{op_prefix}-{trip_label}-p{pseq}"
        if op_id == "goto-ryokakusen":
            trip_id = f"{op_prefix}-{'ocean' if r['vessel']=='OCEAN' else 'taiyo'}-{trip_label}-p{pseq}"
        if tkey not in trips:
            base = trip_id
            n = 2
            while trip_id in {t["trip_id"] for t in trips.values()}:
                trip_id = f"{base}-{n}"
                n += 1
            trips[tkey] = {"trip_id": trip_id, "route_id": rid, "pattern_id": pid,
                           "vessel_name": r["vessel"], "direction": r["direction"], "note": r["note"]}
        trip_id = trips[tkey]["trip_id"]
        seq = sum(1 for s in stop_rows if s["trip_id"] == trip_id) + 1
        stop_rows.append({"trip_id": trip_id, "seq": seq,
                          "port_id": port_id(r["port"], op_id),
                          "arrival": r["arrival"], "departure": r["departure"]})

# suspended route (no trips)
routes["kyushu-nagasaki-arikawa"] = {"route_id": "kyushu-nagasaki-arikawa", "operator_id": "kyushu",
                                     "name": "長崎〜有川", "vessel_type": "高速船", "reservation_required": "",
                                     "checkin_deadline_min": "", "suspended": "1",
                                     "note": "2025-08-25から全便運休中（再開未定）"}
if "goto-sangyo-tainoura-nagasaki" in routes:
    routes["goto-sangyo-tainoura-nagasaki"]["reservation_required"] = "1"

write_csv("routes.csv", ["route_id", "operator_id", "name", "vessel_type", "reservation_required",
                         "checkin_deadline_min", "suspended", "note"], list(routes.values()))
# 長崎フェリーのドックダイヤは適用期間が2つに分かれる（2026-04-03〜16 / 2026-10-05〜18）。
# v1 では直近の 10/5〜18 を有効期間として持ち、4月分は翌年度PDFで更新する。
for p in patterns.values():
    if p["operator_id"] == "kyushu" and p["name"] == "ドックダイヤ" and not p["valid_from"]:
        p["valid_from"], p["valid_to"] = "2026-10-05", "2026-10-18"
write_csv("service_patterns.csv", ["pattern_id", "operator_id", "name", "kind", "valid_from", "valid_to"],
          list(patterns.values()))
write_csv("trips.csv", ["trip_id", "route_id", "pattern_id", "vessel_name", "direction", "note"],
          list(trips.values()))
write_csv("stop_times.csv", ["trip_id", "seq", "port_id", "arrival", "departure"], stop_rows)
write_csv("ports.csv", list(ports[0].keys()), ports)

# ---------------- fares ----------------
FARE_FILES = ["kyushu_fares.csv", "goto-sangyo_fares.csv", "nomo_fares.csv",
              "goto-ryokakusen_fares.csv", "sakito_fares.csv"]
VESSEL_DEFAULT = {"nomo": "フェリー", "goto-ryokakusen": "", "goto-sangyo": "高速船", "sakito": "フェリー"}
KYUSHU_VESSELS = ("ジェットフォイル", "フェリー2等", "高速船")
fare_rows = []
for fn in FARE_FILES:
    for r in read_csv(os.path.join(DRAFT, fn)):
        op_id = OP_NAME2ID[r["operator"]]
        vessel = VESSEL_DEFAULT.get(op_id, "")
        if op_id == "kyushu":
            head = re.split(r"[、;；]", r["note"], maxsplit=1)[0].strip()
            if head in KYUSHU_VESSELS:
                vessel = head
        if op_id == "kyushu":
            # 九州商船は月次運賃：valid_from の属する月の月末日を valid_to とする。
            # 月ごとにドラフト行を蓄積すれば複数月分がそのまま併記される。
            y, m = int(r["valid_from"][:4]), int(r["valid_from"][5:7])
            valid_to = f"{y:04d}-{m:02d}-{calendar.monthrange(y, m)[1]:02d}"
        else:
            valid_to = ""
        fare_rows.append({
            "operator_id": op_id,
            "from_port_id": port_id(r["from_port"], op_id),
            "to_port_id": port_id(r["to_port"], op_id),
            "vessel_type": vessel, "category": r["category"],
            "adult_oneway": r["adult_oneway"], "child_oneway": r["child_oneway"],
            "adult_roundtrip": r["adult_roundtrip"], "child_roundtrip": r["child_roundtrip"],
            "valid_from": r["valid_from"], "valid_to": valid_to,
            "note": r["note"], "source_url": r["source_url"]})
write_csv("fares.csv", ["operator_id", "from_port_id", "to_port_id", "vessel_type", "category",
                        "adult_oneway", "child_oneway", "adult_roundtrip", "child_roundtrip",
                        "valid_from", "valid_to", "note", "source_url"], fare_rows)

# ---------------- surcharges ----------------
sur_rows = []
for r in read_csv(os.path.join(DRAFT, "kyushu_surcharges.csv")):
    sur_rows.append({"operator_id": "kyushu", "route_name": r["route"], "vessel_type": r["vessel"],
                     "segment": r["segment"], "year_month": r["year_month"], "zone": r["zone"],
                     "adult": r["adult"], "child": r["child"], "note": r["note"], "source_url": r["source_url"]})
write_csv("surcharges.csv", ["operator_id", "route_name", "vessel_type", "segment", "year_month",
                              "zone", "adult", "child", "note", "source_url"], sur_rows)

# ---------------- notices / exceptions (hand-maintained) ----------------
NOTICES = [
    ("2026-11-11", "2026-11-27", "九州商船・佐世保〜上五島フェリーはドックダイヤで運航します",
     "FNこしき入渠のため「いのり」1隻体制となり、通常ダイヤとは時刻・行き先が異なります。時刻表にはドックダイヤを反映済みです。", "https://kyusho.co.jp/"),
    ("2026-11-04", "2026-11-10", "五島旅客船TAIYOはドック代船ダイヤで運航しています",
     "11月4日〜10日は代船による特別ダイヤです。本サイトの時刻表（通常ダイヤ）と時刻が異なります。公式サイトでご確認ください。", "https://goto-ryokyakusen.com/"),
    ("2026-11-05", "2026-11-23", "五島旅客船TAIYOは日曜・月曜が全便運休です",
     "船員不足のため、11月23日までTAIYOの日曜・月曜は全便運休です（認可済み）。", "https://goto-ryokyakusen.com/"),
    ("2026-11-29", "2026-12-28", "五島旅客船TAIYOは11月29日〜12月28日も日曜・月曜が全便運休します",
     "船員不足のため、11月29日〜12月28日の日曜・月曜も全便運休します（九州運輸局認可済）。運休日は11/29・30、12/6・7・13・14・20・21・27・28。", "https://goto-ryokyakusen.com/"),
    ("2026-11-15", "2026-11-16", "野母商船フェリー太古は計画運休です",
     "11月15日博多発の下り便と、11月16日福江発の上り便は計画運休です。", "https://www.nomo.co.jp/taiko/"),
    ("2027-01-24", "2027-11-29", "野母商船フェリー太古は2027年の運休日・ドック期間を発表しました",
     "2027年の運休日は1/24・25、2/14・15、3/28・29、6/27・28、9/26・27、10/24・25、11/28・29（いずれも日曜博多発・月曜福江発）。ドック期間は5月9日〜5月21日で太古は運航しません（貨物は代船で輸送）。", "https://www.nomo.co.jp/taiko/2026/11/13/2027%e5%b9%b4%e3%80%80%e9%81%8b%e4%bc%91%e6%97%a5%e3%83%bb%e3%83%89%e3%83%83%e3%82%af%e6%9c%9f%e9%96%93%e3%81%ae%e3%81%94%e6%a1%88%e5%86%85/"),
    ("2026-11-18", "2026-11-19", "野母商船フェリー太古は11月18日・19日の便が欠航です",
     "海上時化予報のため、11月18日（水）博多23:45発五島行の下り便と、11月19日（木）福江10:10発博多行の上り便は欠航します。その後の運航は決まり次第、公式サイトで案内されます。", "https://www.nomo.co.jp/taiko/2026/11/18/10-24%e5%8d%9a%e5%a4%9a%e7%99%ba%e3%80%8010-25%e7%a6%8f%e6%b1%9f%e7%99%ba%e3%81%ae%e9%81%8b%e8%88%aa%e3%81%ab%e3%81%a4%e3%81%84%e3%81%a6/"),
    ("2026-11-19", "2026-11-20", "野母商船フェリー太古は11月19日・20日の便が欠航です",
     "海上時化予報のため、11月19日（木）博多23:45発五島行の下り便と、11月20日（金）福江10:10発博多行の上り便は欠航します。その後の運航は決まり次第、公式サイトで案内されます。", "https://www.nomo.co.jp/taiko/2026/11/19/10-24%e5%8d%9a%e5%a4%9a%e7%99%ba%e3%80%8010-25%e7%a6%8f%e6%b1%9f%e7%99%ba%e3%81%ae%e9%81%8b%e8%88%aa%e3%81%ab%e3%81%a4%e3%81%84%e3%81%a6/"),
    ("2026-11-28", "2026-11-28", "野母商船フェリー太古は11月28日の便が欠航です",
     "海上時化予報のため、11月28日（土）福江10:10発博多行の上り便と、11月28日（土）博多23:45発五島行の下り便は欠航します。11月29日（日）福江10:10発の上り便は運航未定です。", "https://www.nomo.co.jp/taiko/2026/11/27/10-24%e5%8d%9a%e5%a4%9a%e7%99%ba%e3%80%8010-25%e7%a6%8f%e6%b1%9f%e7%99%ba%e3%81%ae%e9%81%8b%e8%88%aa%e3%81%ab%e3%81%a4%e3%81%84%e3%81%a6/"),
    ("2026-12-08", "2026-12-09", "野母商船フェリー太古は12月8日・9日の便が欠航です",
     "海上時化予報のため、12月8日（火）博多23:45発五島行の下り便と、12月9日（水）福江10:10発博多行の上り便は欠航します。その後の運航は決まり次第、公式サイトで案内されます。", "https://www.nomo.co.jp/taiko/2026/12/08/10-24%e5%8d%9a%e5%a4%9a%e7%99%ba%e3%80%8010-25%e7%a6%8f%e6%b1%9f%e7%99%ba%e3%81%ae%e9%81%8b%e8%88%aa%e3%81%ab%e3%81%a4%e3%81%84%e3%81%a6/"),
    ("2026-12-13", "2026-12-15", "野母商船フェリー太古は12月13日〜15日の便が欠航です",
     "強風海上時化予報のため、12月13日（日）博多23:45発・12月14日（月）博多23:45発の五島行下り便と、12月14日（月）福江10:10発・12月15日（火）福江10:10発の博多行上り便は欠航します。その後の運航は決まり次第、公式サイトで案内されます。", "https://www.nomo.co.jp/taiko/2026/12/13/10-24%e5%8d%9a%e5%a4%9a%e7%99%ba%e3%80%8010-25%e7%a6%8f%e6%b1%9f%e7%99%ba%e3%81%ae%e9%81%8b%e8%88%aa%e3%81%ab%e3%81%a4%e3%81%84%e3%81%a6/"),
    ("2026-12-20", "2026-12-21", "野母商船フェリー太古は12月20日・21日の便が欠航です",
     "海上時化予報のため、12月20日（日）福江10:10発博多行の上り便は福江港出港後博多港へ直行し、その他の港へは止まりません。12月20日（日）博多23:45発五島行の下り便と、12月21日（月）福江10:10発博多行の上り便は欠航します。", "https://www.nomo.co.jp/taiko/2026/12/20/10-24%e5%8d%9a%e5%a4%9a%e7%99%ba%e3%80%8010-25%e7%a6%8f%e6%b1%9f%e7%99%ba%e3%81%ae%e9%81%8b%e8%88%aa%e3%81%ab%e3%81%a4%e3%81%84%e3%81%a6/"),
    ("2026-12-25", "2026-12-26", "野母商船フェリー太古は12月25日・26日の便が欠航です",
     "海上時化予報のため、12月25日（金）福江10:10発博多行の上り便は福江港出港後博多港へ直行し、青方・小値賀・宇久の各港へは止まりません。12月25日（金）博多23:45発五島行の下り便と、12月26日（土）福江10:10発博多行の上り便は欠航します。", "https://www.nomo.co.jp/taiko/"),
    ("2026-12-26", "2026-12-27", "野母商船フェリー太古は12月26日・27日の便が欠航です",
     "海上時化予報のため、12月26日（土）博多23:45発五島行の下り便と、12月27日（日）福江10:10発博多行の上り便は欠航します。12月27日（日）博多23:45発五島行の下り便より通常運航予定です。", "https://www.nomo.co.jp/taiko/2026/12/26/10-24%e5%8d%9a%e5%a4%9a%e7%99%ba%e3%80%8010-25%e7%a6%8f%e6%b1%9f%e7%99%ba%e3%81%ae%e9%81%8b%e8%88%aa%e3%81%ab%e3%81%a4%e3%81%84%e3%81%a6/"),
    ("2026-12-31", "2027-01-01", "野母商船フェリー太古は12月31日・1月1日の便が欠航です",
     "強風・海上時化のため、12月31日（木）福江10:10発博多行の上り便までは通常運航予定ですが、12月31日（木）博多23:45発五島行の下り便と1月1日（金）福江10:10発博多行の上り便は欠航します。その後の運航は決まり次第、公式サイトで案内されます。", "https://www.nomo.co.jp/taiko/2026/12/31/10-24%e5%8d%9a%e5%a4%9a%e7%99%ba%e3%80%8010-25%e7%a6%8f%e6%b1%9f%e7%99%ba%e3%81%ae%e9%81%8b%e8%88%aa%e3%81%ab%e3%81%a4%e3%81%84%e3%81%a6/"),
    ("2027-01-01", "2027-01-02", "野母商船フェリー太古は1月1日・2日の便が欠航です",
     "強風・海上時化のため、1月1日（金）博多23:45発五島行の下り便と1月2日（土）福江10:10発博多行の上り便は欠航します。その後の運航は決まり次第、公式サイトで案内されます。", "https://www.nomo.co.jp/taiko/2027/01/01/10-24%e5%8d%9a%e5%a4%9a%e7%99%ba%e3%80%8010-25%e7%a6%8f%e6%b1%9f%e7%99%ba%e3%81%ae%e9%81%8b%e8%88%aa%e3%81%ab%e3%81%a4%e3%81%84%e3%81%a6/"),
    ("2027-01-02", "2027-01-03", "野母商船フェリー太古は1月2日博多発便が福江へ直行します（宇久・小値賀・青方・奈留は抜港）",
     "海上時化予報のため、1月2日（土）博多23:45発福江行の下り便は博多港出港後福江港へ直行し、宇久・小値賀・青方・奈留の各港へは寄港しません。1月3日（日）福江10:10発博多行の上り便は通常運航予定です。", "https://www.nomo.co.jp/taiko/2027/01/02/10-24%e5%8d%9a%e5%a4%9a%e7%99%ba%e3%80%8010-25%e7%a6%8f%e6%b1%9f%e7%99%ba%e3%81%ae%e9%81%8b%e8%88%aa%e3%81%ab%e3%81%a4%e3%81%84%e3%81%a6/"),
    ("2026-12-05", "2026-12-18", "九州商船・高速船シーレイディはドック休航予定です",
     "12月5日〜18日（予定）はシーレイディがドックのため休航し、佐世保〜上五島の高速船はシークイーンのみの運航となります。", "https://kyusho.co.jp/posts/9847"),
    ("2027-01-07", "2027-02-14", "九州商船・ジェットフォイルぺがさす2はドックのため減便ダイヤです",
     "1月7日〜2月1日は「ぺがさす2」がドックのため、長崎〜五島ジェットフォイルは減便ダイヤで運航します。1月7日〜22日は長崎7:40・14:00発の1日2往復、1月23日〜2月14日は長崎7:40・14:30発、福江9:20・16:30発のダイヤです。1月7日のみ福江7:30発の臨時増便があります。時刻表にはドックダイヤを反映済みです。", "https://kyusho.co.jp/posts/9847"),
    ("2027-02-02", "2027-02-28", "九州商船・ジェットフォイルぺがさすは2月2日〜28日ドックのため減便ダイヤです",
     "2月2日〜28日は「ぺがさす」がドックのため、長崎〜五島ジェットフォイルは減便ダイヤで運航します。2月28日のみ長崎16:30発（奈良尾17:40着・17:45発、福江18:15着）の臨時増便があります。時刻表にはドックダイヤを反映済みです（2月28日増便は未反映）。", "https://kyusho.co.jp/posts/10084"),
    ("2027-02-01", "2027-02-26", "九州商船・高速船シークイーンは2月1日〜26日ドックのため休航します",
     "2月1日〜26日は「シークイーン」がドックのため休航し、佐世保〜上五島の高速船は「シーレイディ」のみの運航となります。時刻表にはシークイーンの休航を反映済みです。シーレイディの時刻は通常ダイヤと異なる日があるため、公式サイトの詳細でご確認ください。", "https://kyusho.co.jp/posts/10084"),
    ("2027-04-02", "2028-03-03", "九州商船は2027年度の年間ドック予定を発表しました",
     "2027年4月〜2028年3月のドック予定です（変更になる場合があります）。万葉4/2〜4/16、いのり5/12〜5/27、シーエンジェル6/1〜6/26、ぺがさす2 7/5〜7/9、ぺがさす7/10〜7/14、シープリンセス9/13〜10/8、椿10/1〜10/15、フェリーニューこしき11/11〜11/27、シーレイディ11/29〜12/24、ぺがさす2 2028年1/12〜2/6、シークイーン2028年2/1〜2/25、ぺがさす2028年2/7〜3/3。", "https://kyusho.co.jp/posts/10088"),
    ("2027-01-23", "2027-02-08", "五島旅客船フェリーOCEANはドックのため1月23日〜2月8日は小型船舶2隻のドックダイヤで運航します",
     "検査のため、2027年1月23日（土）〜2月8日（月）はフェリーOCEANがドック入りします。期間中は代船「プローバー5」と「オーシャンライナー8」の小型船舶2隻での運航となり、車輛の航送はできず、バリアフリーにも対応しません。時刻表にはドックダイヤを反映済みです。", "https://goto-ryokyakusen.com/%e3%80%902027-1%e3%80%91%e3%83%95%e3%82%a7%e3%83%aa%e3%83%bcocean%e3%81%ae%e3%83%89%e3%83%83%e3%82%af%e6%9c%9f%e9%96%93%e3%81%ab%e9%96%a2%e3%81%97%e3%81%be%e3%81%97%e3%81%a6%ef%bc%88%e7%94%b3%e8%ab%8b/"),
    ("2026-12-27", "2027-01-04", "五島旅客船は年末年始（12月27日〜1月4日）の運航を発表しました（認可済）",
     "フェリーOCEANは12月31日と1月2日が特別ダイヤ（若松港への寄港は1日1回）、1月1日は全便運休です。高速船TAIYOは12月27・28日と1月1日が全便運休で、1月3・4日は運航します。その他の日は通常運航です。特別ダイヤは時刻表に反映済みです（九州運輸局認可済）。", "https://goto-ryokyakusen.com/%e3%80%902026%ef%bd%9e2027%e3%80%91%e5%b9%b4%e6%9c%ab%e5%b9%b4%e5%a7%8b%e3%81%ae%e9%81%8b%e8%88%aa%e3%81%ab%e9%96%a2%e3%81%97%e3%81%be%e3%81%97%e3%81%a6%ef%bc%88%e7%94%b3%e8%ab%8b%e4%b8%ad%ef%bc%89/"),
    ("2027-01-10", "2027-02-15", "五島旅客船TAIYOは1月10日〜2月15日も日曜・月曜が全便運休します（申請中）",
     "船員不足のため、2027年1月10日〜2月15日もTAIYOの日曜・月曜は全便運休します（九州運輸局申請中）。運休日は1/10・11・17・18、2/14・15。1月3・4日は運航し、フェリーOCEANのドック期間（1月23日〜2月8日）は日曜・月曜も運航します。", "https://goto-ryokyakusen.com/%e3%80%901-10%ef%bd%9e%e3%80%91%e9%ab%98%e9%80%9f%e8%88%b9%e3%80%8ctaiyo%e3%80%8d%e3%81%ae%e9%81%8b%e8%88%aa%e3%81%ab%e3%81%a4%e3%81%8d%e3%81%be%e3%81%97%e3%81%a6%ef%bc%88%e7%94%b3%e8%ab%8b%e4%b8%ad/"),
    ("2027-01-01", "2027-01-01", "五島産業汽船は1月1日（元日）海上時化のため全便欠航します",
     "1月1日（元日）は海上時化のため全便欠航します。その他の日は通常運航予定です（公式トップ「本日の運航状況」欄、2026年12月31日朝確認）。", "https://www.goto-sangyo.co.jp/"),
]
write_csv("notices.csv", ["date_from", "date_to", "title", "body", "url"],
          [dict(zip(["date_from", "date_to", "title", "body", "url"], n)) for n in NOTICES])

# scope: trip_prefix | route_id ; kind: suspended | weekday_suspended
EXCEPTIONS = [
    ("2026-11-15", "2026-11-15", "trip_prefix", "nomo-down", "suspended", "", "計画運休（下り便）"),
    ("2026-11-16", "2026-11-16", "trip_prefix", "nomo-up", "suspended", "", "計画運休（上り便）"),
    ("2027-01-24", "2027-01-24", "trip_prefix", "nomo-down", "suspended", "", "計画運休（下り便）"),
    ("2027-01-25", "2027-01-25", "trip_prefix", "nomo-up", "suspended", "", "計画運休（上り便）"),
    ("2027-02-14", "2027-02-14", "trip_prefix", "nomo-down", "suspended", "", "計画運休（下り便）"),
    ("2027-02-15", "2027-02-15", "trip_prefix", "nomo-up", "suspended", "", "計画運休（上り便）"),
    ("2027-03-28", "2027-03-28", "trip_prefix", "nomo-down", "suspended", "", "計画運休（下り便）"),
    ("2027-03-29", "2027-03-29", "trip_prefix", "nomo-up", "suspended", "", "計画運休（上り便）"),
    ("2027-05-09", "2027-05-20", "trip_prefix", "nomo-down", "suspended", "", "ドック期間のため運休"),
    ("2027-05-09", "2027-05-21", "trip_prefix", "nomo-up", "suspended", "", "ドック期間のため運休"),
    ("2027-06-27", "2027-06-27", "trip_prefix", "nomo-down", "suspended", "", "計画運休（下り便）"),
    ("2027-06-28", "2027-06-28", "trip_prefix", "nomo-up", "suspended", "", "計画運休（上り便）"),
    ("2027-09-26", "2027-09-26", "trip_prefix", "nomo-down", "suspended", "", "計画運休（下り便）"),
    ("2027-09-27", "2027-09-27", "trip_prefix", "nomo-up", "suspended", "", "計画運休（上り便）"),
    ("2027-10-24", "2027-10-24", "trip_prefix", "nomo-down", "suspended", "", "計画運休（下り便）"),
    ("2027-10-25", "2027-10-25", "trip_prefix", "nomo-up", "suspended", "", "計画運休（上り便）"),
    ("2027-11-28", "2027-11-28", "trip_prefix", "nomo-down", "suspended", "", "計画運休（下り便）"),
    ("2027-11-29", "2027-11-29", "trip_prefix", "nomo-up", "suspended", "", "計画運休（上り便）"),
    ("2026-11-18", "2026-11-18", "trip_prefix", "nomo-down", "suspended", "", "海上時化予報のため欠航"),
    ("2026-11-19", "2026-11-19", "trip_prefix", "nomo-up", "suspended", "", "海上時化予報のため欠航"),
    ("2026-11-19", "2026-11-19", "trip_prefix", "nomo-down", "suspended", "", "海上時化予報のため欠航"),
    ("2026-11-20", "2026-11-20", "trip_prefix", "nomo-up", "suspended", "", "海上時化予報のため欠航"),
    ("2026-11-28", "2026-11-28", "trip_prefix", "nomo-up", "suspended", "", "海上時化予報のため欠航"),
    ("2026-11-28", "2026-11-28", "trip_prefix", "nomo-down", "suspended", "", "海上時化予報のため欠航"),
    ("2026-12-08", "2026-12-08", "trip_prefix", "nomo-down", "suspended", "", "海上時化予報のため欠航"),
    ("2026-12-09", "2026-12-09", "trip_prefix", "nomo-up", "suspended", "", "海上時化予報のため欠航"),
    ("2026-12-13", "2026-12-13", "trip_prefix", "nomo-down", "suspended", "", "強風海上時化予報のため欠航"),
    ("2026-12-14", "2026-12-14", "trip_prefix", "nomo-up", "suspended", "", "強風海上時化予報のため欠航"),
    ("2026-12-14", "2026-12-14", "trip_prefix", "nomo-down", "suspended", "", "強風海上時化予報のため欠航"),
    ("2026-12-15", "2026-12-15", "trip_prefix", "nomo-up", "suspended", "", "強風海上時化予報のため欠航"),
    ("2026-12-20", "2026-12-20", "trip_prefix", "nomo-down", "suspended", "", "海上時化予報のため欠航"),
    ("2026-12-21", "2026-12-21", "trip_prefix", "nomo-up", "suspended", "", "海上時化予報のため欠航"),
    ("2026-12-25", "2026-12-25", "trip_prefix", "nomo-down", "suspended", "", "海上時化予報のため欠航"),
    ("2026-12-26", "2026-12-26", "trip_prefix", "nomo-up", "suspended", "", "海上時化予報のため欠航"),
    ("2026-12-26", "2026-12-26", "trip_prefix", "nomo-down", "suspended", "", "海上時化予報のため欠航"),
    ("2026-12-27", "2026-12-27", "trip_prefix", "nomo-up", "suspended", "", "海上時化予報のため欠航"),
    ("2026-12-31", "2026-12-31", "trip_prefix", "nomo-down", "suspended", "", "強風海上時化のため欠航"),
    ("2027-01-01", "2027-01-01", "trip_prefix", "nomo-up", "suspended", "", "強風海上時化のため欠航"),
    ("2027-01-01", "2027-01-01", "trip_prefix", "nomo-down", "suspended", "", "強風海上時化のため欠航"),
    ("2027-01-02", "2027-01-02", "trip_prefix", "nomo-up", "suspended", "", "強風海上時化のため欠航"),
    ("2026-12-25", "2026-12-25", "trip_prefix", "nomo-up", "skip", "aokata,ojika,ukuhira", "海上時化予報のため青方・小値賀・宇久を抜港し博多へ直航"),
    ("2027-01-02", "2027-01-02", "trip_prefix", "nomo-down", "skip", "ukuhira,ojika,aokata,naru", "海上時化予報のため宇久・小値賀・青方・奈留を抜港し福江へ直航"),
    ("2026-12-25", "2026-12-25", "trip", "goto-ryokakusen-taiyo-5-p1", "suspended", "", "海上時化のため欠航"),
    ("2026-12-25", "2026-12-25", "trip", "goto-ryokakusen-taiyo-6-p1", "suspended", "", "海上時化のため欠航"),
    ("2026-12-26", "2026-12-26", "route", "ryokakusen-taiyo", "suspended", "", "海上時化のため全便欠航"),
    ("2026-12-05", "2026-12-18", "trip_prefix", "kyushu-sl", "suspended", "", "シーレイディ ドック休航（予定）"),
    ("2027-02-01", "2027-02-26", "trip_prefix", "kyushu-sq", "suspended", "", "シークイーン ドック休航（予定）"),
    ("2027-01-01", "2027-01-01", "route", "sakito-tomosumi-sasebo", "suspended", "", "元日運休（毎年）"),
    ("2027-01-01", "2027-01-01", "route", "ryokakusen-ocean", "suspended", "", "元日運休（毎年）"),
    ("2027-01-01", "2027-01-01", "route", "ryokakusen-taiyo", "suspended", "", "元日運休（毎年）"),
    ("2026-01-01", "2026-11-23", "route", "ryokakusen-taiyo", "weekday_suspended", "0,1", "船員不足のため日曜・月曜運休（〜2026-11-23）"),
    ("2026-11-29", "2026-12-28", "route", "ryokakusen-taiyo", "weekday_suspended", "0,1", "船員不足のため日曜・月曜運休（2026-11-29〜12-28、九州運輸局認可済）"),
    ("2027-01-10", "2027-01-18", "route", "ryokakusen-taiyo", "weekday_suspended", "0,1", "船員不足のため日曜・月曜運休（2027-01-10〜02-15、九州運輸局申請中。1/23〜2/8のOCEANドック期間中は日・月も運航のため期間を分割）"),
    ("2027-02-14", "2027-02-15", "route", "ryokakusen-taiyo", "weekday_suspended", "0,1", "船員不足のため日曜・月曜運休（2027-01-10〜02-15、九州運輸局申請中）"),
    ("2027-01-01", "2027-01-01", "route", "goto-sangyo-tainoura-nagasaki", "suspended", "", "海上時化のため全便欠航"),
]
write_csv("exceptions.csv", ["date_from", "date_to", "scope_type", "scope", "kind", "weekdays", "note"],
          [dict(zip(["date_from", "date_to", "scope_type", "scope", "kind", "weekdays", "note"], e)) for e in EXCEPTIONS])

print("conversion done")
