from flask import Blueprint, current_app, render_template, request
import requests
from datetime import datetime
import time


index = Blueprint("index", __name__)

CACHE_TTL_SECONDS = 30 * 60
API_BASE_URL = "https://sholiday.faboul.se/dagar/v2.1/"
USER_AGENT = "reddays/1.0 (+https://github.com/MazrimT/reddays)"
# Heroku truncates log lines at 10k bytes, stay below that
LOG_BODY_CHARS = 5000
_api_cache: dict[str, tuple[float, list]] = {}


def fetch_days(year: str) -> list:
    """Fetch raw day data from the API, cached per year for CACHE_TTL_SECONDS."""
    cached = _api_cache.get(year)
    if cached and time.monotonic() - cached[0] < CACHE_TTL_SECONDS:
        return cached[1]

    url = f"{API_BASE_URL}{year}"
    try:
        response = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=10)
    except requests.RequestException:
        current_app.logger.exception("Request to %s failed", url)
        raise

    try:
        response.raise_for_status()
        days = response.json()["dagar"]
    except requests.HTTPError, ValueError, KeyError:
        current_app.logger.error(
            "Bad response from %s: status=%s headers=%s body_length=%s body=%r",
            url,
            response.status_code,
            dict(response.headers),
            len(response.text),
            response.text[:LOG_BODY_CHARS],
        )
        raise

    _api_cache[year] = (time.monotonic(), days)
    return days


def get_days(
    year: str,
) -> list:
    days = fetch_days(year)

    days = [
        {
            "date": day["datum"],
            "red": bool(day["röd dag"] == "Ja"),
            "workfree": bool(day["arbetsfri dag"] == "Ja"),
            "holiday": day["helgdag"] if "helgdag" in day else "",
            "day_of_week": int(day["dag i vecka"]),
            "weekday": day["veckodag"],
            "week": day["vecka"],
            "flag": bool(day["flaggdag"]),
            "flag_reason": day["flaggdag"],
            "is_none_work_day": bool(
                day["röd dag"] == "Ja"
                or day.get("helgdag")
                or int(day["dag i vecka"]) >= 6
                or day["arbetsfri dag"] == "Ja"
            ),
        }
        for day in days
    ]

    return days


def get_squeeze_days(days: list) -> list:

    squeeze_days = []

    for i, day in enumerate(days):
        squeeze_day_reasons = []
        if not day["is_none_work_day"]:
            # "today" is a workday yesterday and tomorrow are not
            if days[i - 1]["is_none_work_day"] and days[i + 1]["is_none_work_day"]:
                if days[i - 1]["holiday"]:
                    squeeze_day_reasons.append(
                        f"{days[i - 1]['date']} - {days[i - 1]['holiday']}"
                    )
                else:
                    squeeze_day_reasons.append(
                        f"{days[i - 1]['date']} - {days[i - 1]['weekday']}"
                    )

                if days[i + 1]["holiday"]:
                    squeeze_day_reasons.append(
                        f"{days[i + 1]['date']} - {days[i + 1]['holiday']}"
                    )
                else:
                    squeeze_day_reasons.append(
                        f"{days[i + 1]['date']} - {days[i + 1]['weekday']}"
                    )

                day["squeeze_day_reasons"] = " | ".join(squeeze_day_reasons)
                day["squeeze_day_type"] = "Enkel"
                squeeze_days.append(day)

            # "today" and yesterday is a workday but two days ago is not and tomorrow is not
            elif (
                not days[i - 1]["is_none_work_day"]
                and days[i - 2]["is_none_work_day"]
                and days[i + 1]["is_none_work_day"]
                and day not in squeeze_days
            ):
                if days[i - 2]["holiday"]:
                    squeeze_day_reasons.append(
                        f"{days[i - 2]['date']} - {days[i - 2]['holiday']}"
                    )
                else:
                    squeeze_day_reasons.append(
                        f"{days[i - 2]['date']} - {days[i - 2]['weekday']}"
                    )

                if days[i + 1]["holiday"]:
                    squeeze_day_reasons.append(
                        f"{days[i + 1]['date']} - {days[i + 1]['holiday']}"
                    )
                else:
                    squeeze_day_reasons.append(
                        f"{days[i + 1]['date']} - {days[i + 1]['weekday']}"
                    )

                day["squeeze_day_reasons"] = " | ".join(squeeze_day_reasons)
                day["squeeze_day_type"] = "Dubbel"
                squeeze_days.append(day)

            # "today" and tomorrow is a workday but two days in the future is not and yesterday is not
            elif (
                not days[i + 1]["is_none_work_day"]
                and days[i + 2]["is_none_work_day"]
                and days[i - 1]["is_none_work_day"]
                and day not in squeeze_days
            ):
                if days[i - 1]["holiday"]:
                    squeeze_day_reasons.append(
                        f"{days[i - 1]['date']} - {days[i - 1]['holiday']}"
                    )
                else:
                    squeeze_day_reasons.append(
                        f"{days[i - 1]['date']} - {days[i - 1]['weekday']}"
                    )

                if days[i + 2]["holiday"]:
                    squeeze_day_reasons.append(
                        f"{days[i + 2]['date']} - {days[i + 2]['holiday']}"
                    )
                else:
                    squeeze_day_reasons.append(
                        f"{days[i + 2]['date']} - {days[i + 2]['weekday']}"
                    )

                day["squeeze_day_reasons"] = " | ".join(squeeze_day_reasons)
                day["squeeze_day_type"] = "Dubbel"
                squeeze_days.append(day)

        # make sure list is in date order
        squeeze_days = sorted(squeeze_days, key=lambda x: x["date"])
    return squeeze_days


@index.route("/", methods=["POST", "GET"])
def v_index():

    current_year = str(datetime.now().year)
    years = [
        str(year) for year in range(datetime.now().year - 10, datetime.now().year + 10)
    ]

    year = (
        current_year
        if request.method == "GET"
        else request.form.get("nav_year") or request.form.get("year", current_year)
    )
    # only allow years shown in the dropdown, anything else would hit the API/cache
    if year not in years:
        year = current_year

    show_weekend = (
        False
        if request.method == "GET"
        or (request.method == "POST" and "checkbox" in request.form.keys())
        else True
    )
    days = get_days(year)

    if show_weekend:
        display_days = [
            day
            for day in days
            if (day["day_of_week"] < 6 and day["workfree"])
            or (day["red"] and day["holiday"])
        ]
    else:
        display_days = [
            day for day in days if day["day_of_week"] < 6 and day["workfree"]
        ]

    has_none_red = True if False in [day["red"] for day in display_days] else False

    squeeze_days = get_squeeze_days(days)

    return render_template(
        "index.html",
        days=display_days,
        default_year=year,
        current_year=current_year,
        years=years,
        show_weekend=show_weekend,
        has_none_red=has_none_red,
        squeeze_days=squeeze_days,
    )
