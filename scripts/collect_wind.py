#!/usr/bin/env python3
"""欠航リスク予想のための風予報の蓄積（Open-Meteo）。

航路中間点ごとに Open-Meteo の風予報（10m風速・風向・ガスト、1時間毎）を取得し、
取得日から +1/+2/+3 日先の「日最大風速」などを抽出して
history/wind_forecasts.csv に追記する。生JSONも history/wind_raw/ に残す。
波の正本は気象庁 waveinf（collect_waves.py）。これは風専用の補助データ。

使い方: python3 scripts/collect_wind.py
重複（同じ取得日・地点・対象日）は追記しない。

429（混雑制限）対策（2026-12-11、12/4と12/11の欠測を受けて追加）:
1. 6地点を1回のリクエストにまとめる（消費を1/6に）。
2. 429・5xx・通信エラー時は間隔を空けて再試行する（30秒→90秒→180秒）。
3. それでも取れなかった日は、次回実行時に過去14日分を点検し、
   previous-runs API（過去の予報のアーカイブ）で欠けた行を補完する。
   補完行の capture_date は欠けた日、captured_at は実際に補完した日時。
   生JSONは <日付>_<地点>_backfill.json として残す。
"""
import csv
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

JST = timezone(timedelta(hours=9))
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HIST = os.path.join(BASE, "history")
OUT_CSV = os.path.join(HIST, "wind_forecasts.csv")
RAW_DIR = os.path.join(HIST, "wind_raw")

# 航路中間点（data/ports.csv の港座標から算出した概略位置。航行用ではない）
POINTS = {
    "奈良尾航路": (32.80, 129.46),   # 長崎〜奈良尾・福江（九州商船）
    "有川航路": (33.07, 129.42),     # 佐世保〜有川（九州商船）
    "鯛ノ浦航路": (32.85, 129.48),   # 鯛ノ浦〜長崎（五島産業汽船）
    "若松航路": (32.79, 128.94),     # 若松〜福江（五島旅客船）
    "崎戸航路": (33.08, 129.45),     # 佐世保〜友住（崎戸商船）
    "博多航路": (33.15, 129.63),     # 博多〜福江（野母商船）
}
LATS = ",".join(str(lat) for lat, _ in POINTS.values())
LONS = ",".join(str(lon) for _, lon in POINTS.values())
FORECAST_URL = (
    "https://api.open-meteo.com/v1/forecast"
    f"?latitude={LATS}&longitude={LONS}"
    "&hourly=wind_speed_10m,wind_direction_10m,wind_gusts_10m"
    "&forecast_days=4&wind_speed_unit=ms&timezone=Asia%2FTokyo")
PREV_VARS = ",".join(
    f"{var}_previous_day{lead}"
    for lead in (1, 2, 3)
    for var in ("wind_speed_10m", "wind_direction_10m", "wind_gusts_10m"))
PREVIOUS_URL = (
    "https://previous-runs-api.open-meteo.com/v1/forecast"
    f"?latitude={LATS}&longitude={LONS}"
    f"&hourly={PREV_VARS}"
    "&wind_speed_unit=ms&timezone=Asia%2FTokyo"
    "&start_date={start}&end_date={end}")
HEADER = ["capture_date", "captured_at", "point", "lat", "lon", "target_date",
          "lead_days", "max_wind_ms", "dir_at_max_deg", "max_gust_ms",
          "hours_covered"]
RETRY_WAITS = (30, 90, 180)   # 秒。429・5xx・通信エラー時の再試行間隔
BACKFILL_DAYS = 14            # 何日前までの欠測を補完するか
BACKFILL_MAX_PER_RUN = 4      # 1回の実行で補完する日数の上限（古い順）


def fetch_json(url):
    """JSONを取得する。429・5xx・通信エラーは間隔を空けて再試行する。"""
    last_err = None
    for attempt, wait in enumerate((0,) + RETRY_WAITS):
        if wait:
            print(f"retry {attempt} after {wait}s ({last_err})",
                  file=sys.stderr)
            time.sleep(wait)
        req = urllib.request.Request(
            url, headers={"User-Agent": "Mozilla/5.0"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code != 429 and e.code < 500:
                raise
            last_err = f"HTTP {e.code}"
        except (urllib.error.URLError, TimeoutError) as e:
            last_err = str(e)
    raise RuntimeError(f"fetch failed after retries: {last_err} ({url})")


def as_location_list(data):
    """複数地点リクエストの応答（リスト）と単一地点（辞書）を統一する。"""
    return data if isinstance(data, list) else [data]


def extract_rows(locations, cap_date, captured_at, existing, var_suffix):
    """地点ごとの応答から追記すべき行を作る。

    var_suffix: 通常取得は ""、補完は "_previous_day{lead}"（leadごとに変わる）。
    戻り値: (rows, raw_by_point)
    """
    rows = []
    raw_by_point = {}
    for (point, (lat, lon)), loc in zip(POINTS.items(), locations):
        raw_by_point[point] = loc
        h = loc["hourly"]
        times = h["time"]
        for lead in (1, 2, 3):
            target = cap_date + timedelta(days=lead)
            suffix = var_suffix.format(lead=lead) if var_suffix else ""
            speeds = h[f"wind_speed_10m{suffix}"]
            dirs = h[f"wind_direction_10m{suffix}"]
            gusts = h[f"wind_gusts_10m{suffix}"]
            idxs = [i for i, t in enumerate(times)
                    if t.startswith(target.isoformat())
                    and speeds[i] is not None]
            if not idxs:
                print(f"{point} target {target}: no rows", file=sys.stderr)
                continue
            key = (cap_date.isoformat(), point, target.isoformat())
            if key in existing:
                continue
            imax = max(idxs, key=lambda i: speeds[i])
            gust_vals = [gusts[i] for i in idxs if gusts[i] is not None]
            rows.append([cap_date.isoformat(), captured_at, point, lat, lon,
                         target.isoformat(), lead,
                         f"{speeds[imax]:.1f}",
                         f"{dirs[imax]:.0f}" if dirs[imax] is not None else "",
                         f"{max(gust_vals):.1f}" if gust_vals else "",
                         len(idxs)])
            existing.add(key)
    return rows, raw_by_point


def save_raw(cap_date, raw_by_point, suffix=""):
    for point, loc in raw_by_point.items():
        path = os.path.join(
            RAW_DIR, f"{cap_date.isoformat()}_{point}{suffix}.json")
        with open(path, "w", encoding="utf-8") as rf:
            json.dump(loc, rf, ensure_ascii=False)


def missing_keys(existing, cap_date):
    return [(cap_date.isoformat(), point,
             (cap_date + timedelta(days=lead)).isoformat())
            for point in POINTS for lead in (1, 2, 3)
            if (cap_date.isoformat(), point,
                (cap_date + timedelta(days=lead)).isoformat())
            not in existing]


def main():
    now = datetime.now(JST)
    today = now.date()
    captured_at = now.strftime("%Y-%m-%d %H:%M")
    os.makedirs(RAW_DIR, exist_ok=True)

    existing = set()
    if os.path.exists(OUT_CSV):
        with open(OUT_CSV, newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                existing.add((row["capture_date"], row["point"],
                              row["target_date"]))
    new_file = not os.path.exists(OUT_CSV)

    added = 0
    failures = []

    with open(OUT_CSV, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new_file:
            w.writerow(HEADER)

        # 1. 今日の取得（全行そろっていればリクエストしない）
        if missing_keys(existing, today):
            try:
                locations = as_location_list(fetch_json(FORECAST_URL))
                rows, raw = extract_rows(locations, today, captured_at,
                                         existing, "")
                save_raw(today, raw)
                w.writerows(rows)
                added += len(rows)
                print(f"today: added {len(rows)} rows")
            except Exception as e:
                failures.append(f"today {today}: {e}")
                print(f"today {today}: FAILED {e}", file=sys.stderr)
        else:
            print("today: already complete, skip fetch")

        # 2. 過去分の補完（今日の取得が失敗した日は上限到達の可能性が高いので行わない）
        if not failures:
            missing_days = [
                today - timedelta(days=d)
                for d in range(BACKFILL_DAYS, 0, -1)
                if missing_keys(existing, today - timedelta(days=d))]
            for cap_date in missing_days[:BACKFILL_MAX_PER_RUN]:
                url = PREVIOUS_URL.format(
                    start=(cap_date + timedelta(days=1)).isoformat(),
                    end=(cap_date + timedelta(days=3)).isoformat())
                try:
                    locations = as_location_list(fetch_json(url))
                    rows, raw = extract_rows(
                        locations, cap_date, captured_at, existing,
                        "_previous_day{lead}")
                    save_raw(cap_date, raw, suffix="_backfill")
                    w.writerows(rows)
                    added += len(rows)
                    print(f"backfill {cap_date}: added {len(rows)} rows")
                except Exception as e:
                    failures.append(f"backfill {cap_date}: {e}")
                    print(f"backfill {cap_date}: FAILED {e}",
                          file=sys.stderr)

    print(f"added {added} rows total")
    if failures:
        print("FAILURES: " + "; ".join(failures), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
