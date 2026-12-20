
import re
import difflib
import requests
import pandas as pd
import streamlit as st

st.set_page_config(
    page_title="Moj Arbitrage Scanner",
    page_icon="📊",
    layout="wide"
)

POLY_URL = "https://gamma-api.polymarket.com/markets"
KALSHI_URL = "https://api.elections.kalshi.com/trade-api/v2/markets""

STOPWORDS = {
    "will", "the", "be", "in", "on", "to", "of", "a", "an",
    "by", "for", "is", "it", "at", "or", "and", "before",
    "after", "who", "what", "when", "which", "this", "that",
    "yes", "no", "market", "2026", "2027", "2028",
    "win", "wins", "winning"
}


def clean_words(text):
    text = str(text or "").lower()
    words = re.findall(r"[a-z0-9]+", text)

    return set(
        w for w in words
        if len(w) > 2 and w not in STOPWORDS
    )


def similarity(a, b):
    wa = clean_words(a)
    wb = clean_words(b)

    if not wa or not wb:
        return 0

    shared = wa & wb

    # Najmanje dvije zajedničke značajne riječi.
    # Jedno prezime ili ime nije dovoljno.
    if len(shared) < 2:
        return 0

    overlap = len(shared) / len(wa | wb)

    sequence = difflib.SequenceMatcher(
        None,
        str(a).lower(),
        str(b).lower()
    ).ratio()

    return 0.7 * overlap + 0.3 * sequence


@st.cache_data(ttl=60)
def get_polymarket():
    response = requests.get(
        POLY_URL,
        params={
            "active": "true",
            "closed": "false",
            "order": "volumeNum",
            "ascending": "false",
            "limit": 200
        },
        timeout=30
    )

    response.raise_for_status()
    data = response.json()

    return [
        m for m in data
        if m.get("active") and not m.get("closed")
    ]


@st.cache_data(ttl=60)
def get_kalshi():
    response = requests.get(
        KALSHI_URL,
        params={
            "status": "open",
            "limit": 200
        },
        timeout=30
    )

    response.raise_for_status()
    data = response.json()

    return data.get("markets", [])


def find_matches(poly, kalshi, threshold):
    results = []

    for p in poly:
        p_title = p.get("question", "")

        if not p_title:
            continue

        best = []

        for k in kalshi:
            k_title = k.get("title", "")

            if not k_title:
                continue

            score = similarity(p_title, k_title)

            if score >= threshold:
                best.append((score, k))

        best.sort(
            key=lambda x: x[0],
            reverse=True
        )

        for score, k in best[:2]:
            results.append({
                "Sličnost": round(score * 100, 1),
                "Polymarket": p_title,
                "Kalshi": k.get("title", ""),
                "Kalshi ticker": k.get("ticker", ""),
                "Polymarket URL": (
                    "https://polymarket.com/event/"
                    + str(p.get("slug", ""))
                )
            })

    results.sort(
        key=lambda x: x["Sličnost"],
        reverse=True
    )

    return results


st.title("📊 Polymarket × Kalshi Arbitrage Scanner")

st.caption(
    "Javni podaci · Automatsko pronalaženje sličnih tržišta · "
    "Read-only"
)

st.info(
    "Ova verzija pronalazi potencijalno povezana tržišta "
    "usporedbom njihovih naslova. Uparivanje nije dokaz "
    "da tržišta imaju identična pravila ili da postoji "
    "izvršiva arbitraža."
)

with st.sidebar:
    st.header("Postavke")

    threshold = st.slider(
        "Minimalna sličnost",
        min_value=10,
        max_value=90,
        value=35,
        step=5
    ) / 100

    st.caption(
        "Niži prag prikazuje više mogućih parova."
    )


if st.button("🔄 Pokreni skeniranje", type="primary"):
    st.cache_data.clear()

    try:
        with st.spinner("Učitavam tržišta..."):
            poly = get_polymarket()
            kalshi = get_kalshi()

        st.success(
            f"Učitano: {len(poly)} Polymarket i "
            f"{len(kalshi)} Kalshi tržišta."
        )

        matches = find_matches(
            poly,
            kalshi,
            threshold
        )

        st.subheader("Potencijalno povezani parovi")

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
                    "Polymarket URL": st.column_config.LinkColumn(
                        "Polymarket link"
                    )
                }
            )

            st.warning(
                "Prije bilo kakvog zaključka o arbitraži "
                "provjeri podudaraju li se ishodi, rokovi "
                "i pravila razrješenja."
            )

        else:
            st.warning(
                "Nema parova iznad odabranog praga. "
                "Pokušaj smanjiti minimalnu sličnost."
            )

    except requests.RequestException as e:
        st.error(
            f"Greška pri dohvaćanju podataka: {e}"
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
