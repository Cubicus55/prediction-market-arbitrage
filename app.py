
import re
import difflib
import requests
import pandas as pd
import streamlit as st

# --------------------------------
# POSTAVKE
# --------------------------------

st.set_page_config(
    page_title="Moj Arbitrage Scanner",
    page_icon="📊",
    layout="wide"
)

POLY_URL = "https://gamma-api.polymarket.com/markets"

KALSHI_URL = (
    "https://external-api.kalshi.com/trade-api/v2/markets"
)

POLY_LIMIT = 500
KALSHI_LIMIT = 1000
PAGE_SIZE = 100

STOPWORDS = {
    "will", "the", "be", "in", "on", "to", "of", "a", "an",
    "by", "for", "is", "it", "at", "or", "and", "before",
    "after", "who", "what", "when", "which", "this", "that",
    "yes", "no", "market", "does", "do", "did", "has",
    "have", "had", "would", "could", "should", "than",
    "from", "with", "as", "win", "wins", "winning"
}


# --------------------------------
# OBRADA NASLOVA
# --------------------------------

def clean_words(text):

    text = str(text or "").lower()
    words = re.findall(r"[a-z0-9]+", text)

    return {
        word for word in words
        if len(word) > 2 and word not in STOPWORDS
    }


def similarity(a, b):

    words_a = clean_words(a)
    words_b = clean_words(b)

    if not words_a or not words_b:
        return 0

    shared = words_a & words_b

    if len(shared) < 2:
        return 0

    overlap = len(shared) / len(words_a | words_b)

    sequence = difflib.SequenceMatcher(
        None,
        str(a).lower(),
        str(b).lower()
    ).ratio()

    return 0.7 * overlap + 0.3 * sequence


# --------------------------------
# POLYMARKET PODACI
# --------------------------------

@st.cache_data(ttl=120)
def get_polymarket():

    markets = []

    for offset in range(0, POLY_LIMIT, PAGE_SIZE):

        response = requests.get(
            POLY_URL,
            params={
                "active": "true",
                "closed": "false",
                "archived": "false",
                "order": "volumeNum",
                "ascending": "false",
                "limit": PAGE_SIZE,
                "offset": offset
            },
            timeout=30
        )

        response.raise_for_status()

        batch = response.json()

        if not batch:
            break

        markets.extend(batch)

        if len(batch) < PAGE_SIZE:
            break

    return [
        market for market in markets
        if market.get("active") and not market.get("closed")
    ][:POLY_LIMIT]


# --------------------------------
# KALSHI PODACI
# --------------------------------

@st.cache_data(ttl=120)
def get_kalshi():

    response = requests.get(
        KALSHI_URL,
       params={
              "status": "open",
              "limit": KALSHI_LIMIT,
              "mve_filter": "exclude"
        },
        timeout=40
    )

    response.raise_for_status()

    data = response.json()

    markets = data.get("markets", [])

    unique = {}

    for market in markets:

        ticker = market.get("ticker")

        if ticker:
            unique[ticker] = market

    return list(unique.values())[:KALSHI_LIMIT]


# --------------------------------
# USPOREDBA TRŽIŠTA
# --------------------------------

def find_matches(poly, kalshi, threshold):

    results = []
    evaluated = 0
    excluded_crosscategory = 0

    # Izbacujemo CROSSCATEGORY tržišta
    filtered_kalshi = []

    for market in kalshi:

        ticker = str(
            market.get("ticker", "")
        ).upper()

        if "CROSSCATEGORY" in ticker:

            excluded_crosscategory += 1
            continue

        filtered_kalshi.append(market)

    # Indeks riječi za bržu pretragu
    word_index = {}

    for i, market in enumerate(filtered_kalshi):

        title = market.get("title", "")
        words = clean_words(title)

        for word in words:

            word_index.setdefault(
                word, set()
            ).add(i)

    # Usporedba tržišta
    for p in poly:

        p_title = p.get("question", "")

        if not p_title:
            continue

        p_words = clean_words(p_title)

        if not p_words:
            continue

        candidate_counts = {}

        for word in p_words:

            for index in word_index.get(word, set()):

                candidate_counts[index] = (
                    candidate_counts.get(index, 0) + 1
                )

        candidates = [
            index
            for index, count in candidate_counts.items()
            if count >= 2
        ]

        best = []

        for index in candidates:

            market = filtered_kalshi[index]
            k_title = market.get("title", "")

            evaluated += 1

            score = similarity(
                p_title,
                k_title
            )

            if score >= threshold:

                best.append(
                    (score, market)
                )

        best.sort(
            key=lambda item: item[0],
            reverse=True
        )

        # Najviše tri rezultata po pitanju
        for score, market in best[:3]:

            slug = p.get("slug", "")

            results.append({

                "Sličnost (%)": round(
                    score * 100, 1
                ),

                "Polymarket pitanje": p_title,

                "Kalshi pitanje": market.get(
                    "title", ""
                ),

                "Kalshi ticker": market.get(
                    "ticker", ""
                ),

                "Polymarket link": (
                    "https://polymarket.com/event/"
                    + str(slug)
                )
            })

    results.sort(
        key=lambda item: item["Sličnost (%)"],
        reverse=True
    )

    return (
        results,
        evaluated,
        excluded_crosscategory
    )


# --------------------------------
# SUČELJE
# --------------------------------

st.title(
    "📊 Polymarket × Kalshi Arbitrage Scanner"
)

st.caption(
    "Javni podaci · Automatsko pronalaženje "
    "sličnih tržišta · Read-only"
)

st.info(
    "Scanner pronalazi potencijalno povezana tržišta. "
    "Sličnost naslova nije dokaz identičnih pravila "
    "ili izvršive arbitraže."
)

with st.sidebar:

    st.header("Postavke")

    threshold = st.slider(
        "Minimalna sličnost",
        min_value=10,
        max_value=90,
        value=25,
        step=5
    ) / 100

    st.caption(
        "Niži prag prikazuje više mogućih parova."
    )

    st.divider()

    st.caption("Maksimalni uzorak:")

    st.write("500 Polymarket tržišta")
    st.write("1.000 Kalshi tržišta")


# --------------------------------
# POKRETANJE SKENERA
# --------------------------------

if st.button(
    "🔄 Pokreni skeniranje",
    type="primary"
):

    try:

        with st.spinner(
            "Učitavam Polymarket i Kalshi tržišta..."
        ):

            poly = get_polymarket()
            kalshi = get_kalshi()

        st.success(
            f"Učitano: {len(poly)} Polymarket i "
            f"{len(kalshi)} Kalshi tržišta."
        )

        with st.spinner(
            "Uspoređujem tržišta..."
        ):

            (
                matches,
                evaluated,
                excluded_crosscategory
            ) = find_matches(
                poly,
                kalshi,
                threshold
            )

        total = len(poly) * len(kalshi)

        col1, col2, col3 = st.columns(3)

        col1.metric(
            "Polymarket",
            len(poly)
        )

        col2.metric(
            "Kalshi",
            len(kalshi)
        )

        col3.metric(
            "Moguće kombinacije",
            total
        )

        col4, col5 = st.columns(2)

        col4.metric(
            "Analizirani kandidati",
            evaluated
        )

        col5.metric(
            "Izbačeni CROSSCATEGORY",
            excluded_crosscategory
        )

        st.subheader(
            "Potencijalno povezani parovi"
        )

        if matches:

            df = pd.DataFrame(matches)

            st.metric(
                "Pronađeni parovi",
                len(df)
            )

            st.dataframe(
                df,
                use_container_width=True,
                hide_index=True,
                column_config={

                    "Polymarket link":
                    st.column_config.LinkColumn(
                        "Polymarket link"
                    )
                }
            )

            st.warning(
                "Rezultati su samo kandidati. "
                "Ručno provjeri kategoriju, sudionike, "
                "rokove, ishode, pravila razrješenja, "
                "likvidnost i cijene."
            )

        else:

            st.warning(
                "Nema parova iznad odabranog praga. "
                "Pokušaj smanjiti minimalnu sličnost."
            )

    except requests.HTTPError as e:

        status = (
            e.response.status_code
            if e.response is not None
            else "nepoznat"
        )

        if status == 429:

            st.error(
                "Kalshi je vratio HTTP 429 "
                "(Too Many Requests). "
                "Dohvat je zaustavljen bez dodatnih pokušaja."
            )

        else:

            st.error(
                f"HTTP greška pri dohvaćanju podataka: {e}"
            )

    except requests.RequestException as e:

        st.error(
            f"Greška mrežne veze: {e}"
        )

    except Exception as e:

        st.error(
            f"Neočekivana greška: {e}"
        )

else:

    st.write(
        "Pritisni **Pokreni skeniranje** za dohvat "
        "aktualnih javnih tržišta."
    )
