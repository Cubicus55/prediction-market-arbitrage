
import os
import streamlit as st
import pandas as pd
import synpath

st.set_page_config(
    page_title="Prediction Market Arbitrage Scanner",
    page_icon="📊",
    layout="wide"
)

st.title("📊 Polymarket × Kalshi Arbitrage Scanner")
st.caption("Live market data · Cross-venue matching · Read-only")

st.info(
    "Ovo je istraživački alat. Ne izvršava naloge i ne pristupa "
    "tvojim sredstvima. Prikazane prilike nisu jamstvo zarade."
)

with st.sidebar:
    st.header("Postavke")
    api_key = st.text_input(
        "Synpath API key",
        type="password",
        help="Ključ se koristi samo za Synpath matching API."
    )
    market_limit = st.slider(
        "Broj Kalshi tržišta za pregled",
        min_value=5,
        max_value=50,
        value=15,
        step=5
    )
    min_edge = st.number_input(
        "Minimalna neto marža (%)",
        min_value=0.0,
        max_value=50.0,
        value=1.0,
        step=0.5
    )

def get_value(obj, name, default=None):
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)

def get_ask(market, side):
    outcome = get_value(market, side)
    quote = get_value(outcome, "quote")
    return get_value(quote, "ask"), get_value(quote, "ask_size")

def get_fee(client, market_id, price):
    try:
        schedule = client.fetch_fee_schedule(market_id)
        if schedule is None:
            return None
        result = schedule.estimate(
            price=float(price),
            contracts=1,
            taker=True
        )
        return float(result) if result is not None else None
    except Exception:
        return None

def scan_markets(key, limit):
    os.environ["SYNPATH_API_KEY"] = key
    client = synpath.Client()

    markets = client.fetch_markets(
        venue="kalshi",
        limit=limit,
        sort="volume"
    )

    opportunities = []
    matched_count = 0

    progress = st.progress(0)
    status = st.empty()

    for i, market in enumerate(markets):
        status.write(
            f"Pregledavam {i + 1}/{len(markets)}: {market.title[:65]}"
        )

        try:
            result = synpath.match_market(market.id)
            matched = get_value(result, "matched")

            if not matched:
                progress.progress((i + 1) / len(markets))
                continue

            matched_count += 1
            poly_id = get_value(matched, "id")
            side_map = get_value(matched, "side_map", {})

            poly = client.fetch_market(poly_id)

            if not market.active or not poly.active:
                progress.progress((i + 1) / len(markets))
                continue

            mapping_yes = get_value(side_map, "yes", "yes")
            mapping_no = get_value(side_map, "no", "no")

            # Provjera obje moguće kombinacije.
            combinations = [
                ("YES", "no" if mapping_yes == "yes" else "yes",
                 "Kalshi", "Polymarket"),
                ("NO", "no" if mapping_no == "yes" else "yes",
                 "Kalshi", "Polymarket")
            ]

            for k_side, p_side, _, _ in combinations:
                k_price, k_size = get_ask(market, k_side.lower())
                p_price, p_size = get_ask(poly, p_side)

                if k_price is None or p_price is None:
                    continue

                total_cost = float(k_price) + float(p_price)
                gross_profit = 1.0 - total_cost

                k_fee = get_fee(client, market.id, k_price)
                p_fee = get_fee(client, poly.id, p_price)

                fees_known = k_fee is not None and p_fee is not None

                if fees_known:
                    net_profit = gross_profit - k_fee - p_fee
                    net_edge = net_profit * 100
                else:
                    net_profit = None
                    net_edge = None

                sizes = [
                    float(x) for x in [k_size, p_size]
                    if x is not None
                ]
                available = min(sizes) if len(sizes) == 2 else None

                opportunities.append({
                    "Tržište": market.title,
                    "Kalshi kupnja": k_side,
                    "Kalshi cijena": round(float(k_price), 4),
                    "Polymarket kupnja": p_side.upper(),
                    "Polymarket cijena": round(float(p_price), 4),
                    "Ukupni trošak": round(total_cost, 4),
                    "Bruto marža %": round(gross_profit * 100, 2),
                    "Neto marža %": round(net_edge, 2)
                        if net_edge is not None else None,
                    "Neto profit / par": round(net_profit, 4)
                        if net_profit is not None else None,
                    "Likvidnost (ugovori)": available,
                    "Naknade poznate": fees_known,
                    "Kalshi URL": market.url,
                    "Polymarket URL": poly.url
                })

        except Exception:
            pass

        progress.progress((i + 1) / len(markets))

    progress.empty()
    status.empty()

    return opportunities, matched_count

st.subheader("Arbitražne prilike")

if st.button("🔍 Pokreni skeniranje", type="primary"):
    if not api_key:
        st.warning("Prvo unesi Synpath API ključ u lijevom izborniku.")
    else:
        try:
            with st.spinner("Dohvaćam podatke i uspoređujem tržišta..."):
                opportunities, matched = scan_markets(
                    api_key, market_limit
                )

            st.session_state["opportunities"] = opportunities
            st.session_state["matched"] = matched

        except Exception as e:
            st.error(f"Greška pri skeniranju: {str(e)}")

if "opportunities" in st.session_state:
    data = st.session_state["opportunities"]

    st.metric("Uspješno uparena tržišta", st.session_state["matched"])
    st.metric("Pronađene kombinacije", len(data))

    if data:
        df = pd.DataFrame(data)

        valid = df[
            (df["Neto marža %"].notna()) &
            (df["Neto marža %"] >= min_edge)
        ].copy()

        valid = valid.sort_values(
            "Neto marža %",
            ascending=False
        )

        st.subheader("Rezultati")

        if len(valid):
            st.success(f"Pronađeno prilika iznad praga: {len(valid)}")
            st.dataframe(
                valid.drop(columns=["Kalshi URL", "Polymarket URL"]),
                use_container_width=True,
                hide_index=True
            )

            st.subheader("Detalji tržišta")

            for _, row in valid.iterrows():
                with st.expander(row["Tržište"]):
                    st.write(
                        f"Kalshi: kupnja {row['Kalshi kupnja']} "
                        f"po {row['Kalshi cijena']:.3f}"
                    )
                    st.write(
                        f"Polymarket: kupnja {row['Polymarket kupnja']} "
                        f"po {row['Polymarket cijena']:.3f}"
                    )
                    st.write(
                        f"Ukupni trošak: ${row['Ukupni trošak']:.4f}"
                    )
                    st.write(
                        f"Neto profit po paru: "
                        f"{row['Neto profit / par']}"
                    )
                    st.markdown(
                        f"[Otvori Kalshi]({row['Kalshi URL']})"
                    )
                    st.markdown(
                        f"[Otvori Polymarket]({row['Polymarket URL']})"
                    )
        else:
            st.warning(
                "Nema potvrđenih prilika iznad odabranog praga. "
                "To ne znači da arbitraža ne postoji."
            )

        st.caption(
            "Važno: ovo je početna verzija. Koristi najbolje prikazane "
            "ask cijene, ne simulira izvršenje cijele količine kroz "
            "dubinu order booka. Neto izračun je dostupan samo kada "
            "Synpath vrati procjenu naknada za obje platforme. "
            "Uvijek provjeri pravila isplate i stvarnu izvršivost."
        )

    else:
        st.warning("Nisu pronađene odgovarajuće kombinacije.")

st.divider()
st.caption("Moj osobni istraživački alat · Powered by Synpath")
