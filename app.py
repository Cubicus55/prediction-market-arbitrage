
import streamlit as st
import requests
import pandas as pd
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

SPORTS = {
    "Nogomet": {
        "url": "https://v3.football.api-sports.io/fixtures",
        "type": "football",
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
        "type": "games",
        "statuses": {
            "POST": "Odgođeno",
            "CANC": "Otkazano",
            "SUSP": "Suspendirano",
            "ABD": "Napušteno"
        }
    },
    "Hokej": {
        "url": "https://v1.hockey.api-sports.io/games",
        "type": "games",
        "statuses": {
            "POST": "Odgođeno",
            "CANC": "Otkazano",
            "INTR": "Prekinuto",
            "ABD": "Napušteno"
        }
    },
    "NFL": {
        "url": "https://v1.american-football.api-sports.io/games",
        "type": "games",
        "statuses": {
            "PST": "Odgođeno",
            "CANC": "Otkazano"
        }
    }
}


def get_nested_name(data, key):
    value = data.get(key, {})
    if isinstance(value, dict):
        return value.get("name", "")
    return str(value or "")


def normalize_match(record, sport, config):
    if config["type"] == "football":
        event = record.get("fixture", {})
    else:
        event = record.get("game", {})

    teams = record.get("teams", {})
    league = record.get("league", {})
    status = event.get("status", {})

    if not isinstance(status, dict):
        status = {}

    status_code = str(status.get("short", "")).upper()

    home = get_nested_name(teams, "home")
    away = get_nested_name(teams, "away")

    if not home or not away:
        return None

    if status_code not in config["statuses"]:
        return None

    event_date = (
        event.get("date")
        or event.get("timestamp")
        or ""
    )

    if isinstance(event_date, (int, float)):
        event_date = datetime.fromtimestamp(
            event_date, ZoneInfo("UTC")
        ).isoformat()

    return {
        "Sport": sport,
        "Utakmica": f"{home} – {away}",
        "Natjecanje": league.get("name", ""),
        "Status": config["statuses"][status_code],
        "Kod statusa": status_code,
        "Termin": str(event_date),
        "ID utakmice": str(event.get("id", "")),
        "Izvor": "API-Sports"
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
    start = now.date() - timedelta(days=7)
    end = now.date()

    results = []
    errors = []

    for sport, config in SPORTS.items():
        try:
            if sport == "Nogomet":
                # Nogomet podržava dohvat cijelog razdoblja
                records = request_games(
                    config["url"],
                    {
                        "from": start.isoformat(),
                        "to": end.isoformat(),
                        "timezone": TIMEZONE
                    }
                )
            else:
                # Ostali API-ji dohvaćaju podatke po danu
                records = []

                current_date = start

                while current_date <= end:
                    daily = request_games(
                        config["url"],
                        {
                            "date": current_date.isoformat(),
                            "timezone": TIMEZONE
                        }
                    )

                    records.extend(daily)
                    current_date += timedelta(days=1)

            for record in records:
                match = normalize_match(
                    record, sport, config
                )

                if match:
                    results.append(match)

        except Exception as e:
            errors.append(f"{sport}: {str(e)}")

    # Uklanjanje duplikata
    unique = {}

    for match in results:
        key = (
            match["Sport"],
            match["ID utakmice"]
        )
        unique[key] = match

    return list(unique.values()), errors


# -------------------------
# SUČELJE
# -------------------------

st.title("🏟️ Moj Delayed Games Scanner")

st.caption(
    "Nogomet · Košarka · Hokej · NFL"
)

st.info(
    "Prikazuju se utakmice s posebnim statusom "
    "prema API-Sports podacima. Obična neaktivnost "
    "tržišta ne smatra se odgodom."
)

if not API_KEY:
    st.error(
        "API ključ nije pronađen. "
        "Provjeri Streamlit Secrets."
    )
    st.stop()

st.subheader("Razdoblje praćenja")

now = datetime.now(ZoneInfo(TIMEZONE))

col1, col2 = st.columns(2)

col1.metric(
    "Od",
    (now.date() - timedelta(days=7)).strftime("%d.%m.%Y.")
)

col2.metric(
    "Do",
    now.strftime("%d.%m.%Y.")
)

st.caption(
    "Podaci se automatski osvježavaju nakon isteka "
    "predmemorije od 2 sata."
)

if st.button("🔄 Učitaj utakmice", type="primary"):
    with st.spinner("Provjeravam sportske API-je..."):
        matches, errors = load_all_matches()

    if matches:
        df = pd.DataFrame(matches)

        st.success(
            f"Pronađeno je {len(df)} utakmica "
            "s posebnim statusom."
        )

        c1, c2, c3, c4 = st.columns(4)

        c1.metric(
            "Ukupno",
            len(df)
        )

        c2.metric(
            "Odgođeno",
            len(df[df["Status"] == "Odgođeno"])
        )

        c3.metric(
            "Otkazano",
            len(df[df["Status"] == "Otkazano"])
        )

        c4.metric(
            "Prekinuto / ostalo",
            len(df) - len(
                df[df["Status"].isin(
                    ["Odgođeno", "Otkazano"]
                )]
            )
        )

        st.subheader("Pronađene utakmice")

        selected_sports = st.multiselect(
            "Filtriraj sportove",
            list(SPORTS.keys()),
            default=list(SPORTS.keys())
        )

        selected_statuses = st.multiselect(
            "Filtriraj statuse",
            sorted(df["Status"].unique()),
            default=sorted(df["Status"].unique())
        )

        filtered = df[
            df["Sport"].isin(selected_sports)
            & df["Status"].isin(selected_statuses)
        ]

        st.dataframe(
            filtered,
            use_container_width=True,
            hide_index=True
        )

        st.download_button(
            "Preuzmi rezultate (CSV)",
            filtered.to_csv(
                index=False
            ).encode("utf-8-sig"),
            file_name="delayed_games.csv",
            mime="text/csv"
        )

    else:
        st.warning(
            "Trenutačno nema pronađenih utakmica "
            "s navedenim statusima."
        )

    if errors:
        st.warning("Neki izvori nisu odgovorili:")

        for error in errors:
            st.write("- " + error)

else:
    st.write(
        "Klikni **Učitaj utakmice** za početak skeniranja."
    )

st.divider()

st.caption(
    "Izvor sportskih podataka: API-Sports. "
    "Statusi ovise o dostupnosti i ažuriranju podataka "
    "pojedinog natjecanja."
)
