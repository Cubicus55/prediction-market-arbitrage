
import streamlit as st
import requests
import pandas as pd
import re
import unicodedata
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

st.set_page_config(
    page_title="Moj Delayed Games Scanner",
    page_icon="🏟️",
    layout="wide"
)

API_KEY = st.secrets.get("API_SPORTS_KEY", "")
HEADERS = {"x-apisports-key": API_KEY}
TIMEZONE = "Europe/Zagreb"

POLY_SEARCH = "https://gamma-api.polymarket.com/public-search"
KALSHI_SEARCH = "https://api.elections.kalshi.com/v1/search/series"

SPORTS = {
    "Nogomet": {
        "url": "https://v3.football.api-sports.io/fixtures",
        "statuses": {
            "PST": "Odgođeno",
            "CANC": "Otkazano",
            "SUSP": "Suspendirano",
            "INT": "Prekinuto",
            "ABD": "Napušteno"
        }
    },
    "Košarka": {
        "url": "https://v1.basketball.api-sports.io/games",
        "statuses": {
            "POST": "Odgođeno",
            "CANC": "Otkazano",
            "SUSP": "Suspendirano",
            "ABD": "Napušteno"
        }
    },
    "Hokej": {
        "url": "https://v1.hockey.api-sports.io/games",
        "statuses": {
            "POST": "Odgođeno",
            "CANC": "Otkazano",
            "INTR": "Prekinuto",
            "ABD": "Napušteno"
        }
    },
    "NFL": {
        "url": "https://v1.american-football.api-sports.io/games",
        "statuses": {
            "PST": "Odgođeno",
            "CANC": "Otkazano"
        }
    }
}

STOPWORDS = {
    "will", "the", "and", "vs", "versus", "fc", "cf",
    "sc", "club", "team", "game", "match", "winner",
    "win", "to", "be", "in", "on", "at", "of",
    "de", "la", "el", "los", "real"
}


def clean_words(value):
    value = str(value or "").lower()
    value = unicodedata.normalize("NFKD", value)
    value = "".join(
        c for c in value if not unicodedata.combining(c)
    )

    words = re.findall(r"[a-z0-9]+", value)

    return {
        word for word in words
        if len(word) > 1 and word not in STOPWORDS
    }


def team_score(team, text):
    team_words = clean_words(team)
    text_words = clean_words(text)

    if not team_words:
        return 0

    return len(team_words & text_words) / len(team_words)


def match_score(home, away, text):
    home_score = team_score(home, text)
    away_score = team_score(away, text)

    return min(home_score, away_score)


def get_name(data, key):
    value = data.get(key, {})

    if isinstance(value, dict):
        return value.get("name", "")

    return str(value or "")


def normalize_match(record, sport, config):
    event = record.get("fixture", record.get("game", {}))
    teams = record.get("teams", {})
    league = record.get("league", {})
    status = event.get("status", {})

    if not isinstance(status, dict):
        status = {}

    code = str(status.get("short", "")).upper()

    if code not in config["statuses"]:
        return None

    home = get_name(teams, "home")
    away = get_name(teams, "away")

    if not home or not away:
        return None

    event_date = event.get("date", "")

    if not event_date and event.get("timestamp"):
        event_date = datetime.fromtimestamp(
            event["timestamp"], ZoneInfo("UTC")
        ).isoformat()

    return {
        "Sport": sport,
        "Domaćin": home,
        "Gost": away,
        "Utakmica": f"{home} – {away}",
        "Natjecanje": league.get("name", ""),
        "Status": config["statuses"][code],
        "Kod": code,
        "Termin": str(event_date),
        "ID utakmice": str(event.get("id", ""))
    }


def request_games(url, params):
    response = requests.get(
        url,
        headers=HEADERS,
        params=params,
        timeout=30
    )

    response.raise_for_status()
    data = response.json()

    if data.get("errors"):
        raise RuntimeError(str(data["errors"]))

    return data.get("response", [])


@st.cache_data(ttl=7200)
def load_all_matches():
    now = datetime.now(ZoneInfo(TIMEZONE))

    dates = [
        now.date() - timedelta(days=1),
        now.date()
    ]

    results = []
    errors = []

    for sport, config in SPORTS.items():
        try:
            records = []

            for day in dates:
                records.extend(
                    request_games(
                        config["url"],
                        {
                            "date": day.isoformat(),
                            "timezone": TIMEZONE
                        }
                    )
                )

            for record in records:
                item = normalize_match(record, sport, config)

                if item:
                    results.append(item)

        except Exception as e:
            errors.append(f"{sport}: {str(e)}")

    unique = {}

    for item in results:
        key = (item["Sport"], item["ID utakmice"])
        unique[key] = item

    return list(unique.values()), errors


def parse_market_datetime(value):
    if not value:
        return None

    try:
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(
                value, ZoneInfo("UTC")
            )

        value = str(value).replace("Z", "+00:00")
        result = datetime.fromisoformat(value)

        if result.tzinfo is None:
            result = result.replace(tzinfo=ZoneInfo("UTC"))

        return result

    except (ValueError, TypeError, OverflowError):
        return None


def get_market_time(market, event=None, platform="Polymarket"):
    event = event or {}

    if platform == "Polymarket":
        sports = market.get("sports", {})

        if not isinstance(sports, dict):
            sports = {}

        value = (
            market.get("gameStartTime")
            or sports.get("gameStartTime")
            or event.get("gameStartTime")
        )
    else:
        value = None

        for source in (market, event):
            for key in (
                "game_start_time",
                "gameStartTime",
                "scheduled_start_time",
                "event_start_time",
                "start_time"
            ):
                if source.get(key):
                    value = source[key]
                    break

            if value:
                break

    return parse_market_datetime(value)


def compare_market_date(match_time, market_time):
    if not market_time:
        return "Datum nije dostupan"

    original = parse_market_datetime(match_time)

    if not original:
        return "Nije moguće provjeriti"

    difference = abs(
        (original - market_time).total_seconds()
    ) / 3600

    if difference <= 36:
        return "Termin odgovara"

    return f"Razlika {difference:.1f} h"


def market_type(title, market=None):
    market = market or {}
    text = str(title or "").lower()

    official_type = market.get("sportsMarketType")

    if official_type:
        return str(official_type)

    if any(x in text for x in (
        "over", "under", "total goals", "total points",
        "total corners"
    )):
        return "Ukupno golova/poena"

    if any(x in text for x in (
        "spread", "handicap", "asian handicap"
    )):
        return "Hendikep"

    if any(x in text for x in (
        "win", "wins", "winner", "beat"
    )):
        return "Pobjednik"

    return "Ostalo"


def polymarket_status(market):
    active = market.get("active")
    closed = market.get("closed")
    accepting = market.get("acceptingOrders")

    if closed is True:
        return "Zatvoreno"

    if active is False:
        return "Neaktivno"

    if accepting is True:
        return "Otvoreno za trgovanje"

    if active is True:
        return "Aktivno, narudžbe nisu otvorene"

    return "Status nije dostupan"


def kalshi_status(market, event):
    status = str(
        market.get("status")
        or event.get("status")
        or ""
    ).lower()

    labels = {
        "open": "Otvoreno",
        "active": "Otvoreno",
        "closed": "Zatvoreno",
        "settled": "Namireno",
        "determined": "Određeno",
        "finalized": "Finalizirano",
        "unopened": "Još nije otvoreno"
    }

    return labels.get(status, status or "Status nije dostupan")


@st.cache_data(ttl=900)
def search_polymarket(home, away):
    response = requests.get(
        POLY_SEARCH,
        params={
            "q": f"{home} {away}",
            "limit_per_type": 10
        },
        timeout=25
    )

    response.raise_for_status()
    data = response.json()

    results = []

    for event in data.get("events", []):
        event_title = event.get("title", "")
        event_slug = event.get("slug", "")

        for market in event.get("markets", []):
            title = market.get("question", "") or event_title
            combined = f"{event_title} {title}"

            score = match_score(home, away, combined)

            if score < 0.75:
                continue

            slug = event_slug or market.get("slug", "")

            if not slug:
                continue

            game_time = get_market_time(
                market, event, "Polymarket"
            )

            results.append({
                "Platforma": "Polymarket",
                "Tržište": title,
                "Vrsta": market_type(title, market),
                "Stanje": polymarket_status(market),
                "Termin tržišta": (
                    game_time.isoformat()
                    if game_time else ""
                ),
                "Podudaranje": round(score * 100),
                "Link": f"https://polymarket.com/event/{slug}"
            })

    results.sort(
        key=lambda x: x["Podudaranje"],
        reverse=True
    )

    return results[:3]


@st.cache_data(ttl=900)
def search_kalshi(home, away):
    response = requests.get(
        KALSHI_SEARCH,
        params={
            "query": f"{home} {away}",
            "page_size": 10
        },
        timeout=25
    )

    response.raise_for_status()
    data = response.json()

    results = []
    events = data.get("current_page", [])

    for event in events:
        event_title = event.get(
            "event_title",
            event.get("title", "")
        )

        for market in event.get("markets", []):
            title = (
                market.get("title")
                or market.get("yes_subtitle")
                or market.get("yes_sub_title")
                or ""
            )

            combined = f"{event_title} {title}"
            score = match_score(home, away, combined)

            if score < 0.75:
                continue

            event_ticker = event.get("event_ticker", "")
            series = event.get("series_ticker", "")

            if not event_ticker or not series:
                continue

            game_time = get_market_time(
                market, event, "Kalshi"
            )

            results.append({
                "Platforma": "Kalshi",
                "Tržište": title or event_title,
                "Vrsta": market_type(title, market),
                "Stanje": kalshi_status(market, event),
                "Termin tržišta": (
                    game_time.isoformat()
                    if game_time else ""
                ),
                "Podudaranje": round(score * 100),
                "Link": (
                    "https://kalshi.com/markets/"
                    + series + "/" + event_ticker
                )
            })

    results.sort(
        key=lambda x: x["Podudaranje"],
        reverse=True
    )

    return results[:3]


def scan_markets(matches):
    results = []
    errors = []

    selected = matches[:50]

    for match in selected:
        home = match["Domaćin"]
        away = match["Gost"]
        match_time = match["Termin"]

        searches = [
            ("Polymarket", search_polymarket),
            ("Kalshi", search_kalshi)
        ]

        for platform, search_function in searches:
            try:
                candidates = search_function(home, away)

                if not candidates:
                    results.append({
                        "Sport": match["Sport"],
                        "Utakmica": match["Utakmica"],
                        "Status utakmice": match["Status"],
                        "Termin utakmice": match_time,
                        "Platforma": platform,
                        "Tržište": "Nije pronađeno",
                        "Vrsta": "",
                        "Stanje": "",
                        "Termin tržišta": "",
                        "Provjera termina": "",
                        "Podudaranje": "",
                        "Link": ""
                    })
                    continue

                for candidate in candidates:
                    market_time = parse_market_datetime(
                        candidate["Termin tržišta"]
                    )

                    results.append({
                        "Sport": match["Sport"],
                        "Utakmica": match["Utakmica"],
                        "Status utakmice": match["Status"],
                        "Termin utakmice": match_time,
                        **candidate,
                        "Provjera termina": compare_market_date(
                            match_time, market_time
                        )
                    })

            except Exception as e:
                errors.append(
                    f"{platform} – {match['Utakmica']}: {e}"
                )

    return results, errors


# -------------------------
# SUČELJE
# -------------------------

st.title("🏟️ Moj Delayed Games Scanner")

st.caption("Nogomet · Košarka · Hokej · NFL")

st.info(
    "Pronalazimo utakmice sa statusom odgode, "
    "otkazivanja ili prekida te tražimo povezana "
    "tržišta na Polymarketu i Kalshiju."
)

if not API_KEY:
    st.error(
        "API ključ nije pronađen u Streamlit Secrets."
    )
    st.stop()

now = datetime.now(ZoneInfo(TIMEZONE))

col1, col2 = st.columns(2)

col1.metric(
    "Od",
    (now.date() - timedelta(days=1)).strftime("%d.%m.%Y.")
)

col2.metric(
    "Do",
    now.strftime("%d.%m.%Y.")
)

if st.button(
    "🔄 Učitaj odgođene utakmice",
    type="primary"
):
    with st.spinner("Provjeravam sportske API-je..."):
        matches, errors = load_all_matches()

    st.session_state["matches"] = matches
    st.session_state["sport_errors"] = errors
    st.session_state.pop("market_results", None)


matches = st.session_state.get("matches", [])

if matches:
    df = pd.DataFrame(matches)

    st.success(
        f"Pronađeno {len(df)} utakmica s posebnim statusom."
    )

    c1, c2, c3 = st.columns(3)

    c1.metric("Ukupno", len(df))

    c2.metric(
        "Odgođeno",
        len(df[df["Status"] == "Odgođeno"])
    )

    c3.metric(
        "Otkazano",
        len(df[df["Status"] == "Otkazano"])
    )

    selected_sports = st.multiselect(
        "Sportovi",
        list(SPORTS.keys()),
        default=list(SPORTS.keys())
    )

    filtered = df[df["Sport"].isin(selected_sports)]

    st.subheader("Odgođene i otkazane utakmice")

    st.dataframe(
        filtered,
        use_container_width=True,
        hide_index=True
    )

    st.divider()

    st.subheader("Pretraga Polymarket i Kalshi tržišta")

    st.caption(
        "Pretraga obuhvaća najviše 50 utakmica po pokretanju. "
        "Prikazani rezultati su kandidati, a ne potvrda "
        "identičnih tržišta."
    )

    if st.button("🔎 Pronađi tržišta na obje platforme"):
        with st.spinner(
            "Pretražujem Polymarket i Kalshi..."
        ):
            results, search_errors = scan_markets(
                filtered.to_dict("records")
            )

            st.session_state["market_results"] = results
            st.session_state["market_errors"] = search_errors

    market_results = st.session_state.get("market_results")

    if market_results is not None:
        market_df = pd.DataFrame(market_results)

        st.metric(
            "Prikazanih rezultata",
            len(market_df)
        )

        st.dataframe(
            market_df,
            use_container_width=True,
            hide_index=True,
            column_config={
                "Link": st.column_config.LinkColumn(
                    "Otvori tržište"
                )
            }
        )

        search_errors = st.session_state.get(
            "market_errors", []
        )

        if search_errors:
            st.warning("Neke pretrage nisu uspjele.")

            for error in search_errors:
                st.write("- " + error)

    sport_errors = st.session_state.get(
        "sport_errors", []
    )

    if sport_errors:
        st.warning("Neki sportski izvori nisu odgovorili.")

        for error in sport_errors:
            st.write("- " + error)

elif "matches" in st.session_state:
    st.warning(
        "Nema utakmica s posebnim statusom u odabranom razdoblju."
    )

else:
    st.write(
        "Klikni **Učitaj odgođene utakmice** za početak."
    )

st.divider()

st.caption(
    "Sportski podaci: API-Sports. "
    "Tržišta: Polymarket Gamma i javna Kalshi pretraga. "
    "Sve je read-only. Rezultate treba ručno provjeriti."
)
