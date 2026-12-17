import streamlit as st
import yfinance as yf
import pandas as pd
import plotly.graph_objects as go

st.set_page_config(
    page_title="LOVE-SON",
    page_icon="🤍",
    layout="wide"
)

st.markdown("""
<style>
.stApp {
    background: white;
    color: #222;
}
h1, h2, h3 {
    color: #222;
}
</style>
""", unsafe_allow_html=True)

PAIRS = {
    "EUR/USD": "EURUSD=X",
    "GBP/USD": "GBPUSD=X",
    "USD/JPY": "JPY=X",
    "USD/CHF": "CHF=X",
    "AUD/USD": "AUDUSD=X",
    "USD/CAD": "CAD=X",
    "NZD/USD": "NZDUSD=X"
}

st.title("🤍 LOVE-SON")
st.caption("PLATEFORME D'ANALYSE DU MARCHÉ")

page = st.sidebar.radio(
    "MENU PRINCIPAL",
    ["Akèy", "Analiz EUR/USD", "7 Pè Lajan", "Grafik", "Istorik", "Paramèt"]
)

pair = st.sidebar.selectbox("Chwazi pè lajan", list(PAIRS.keys()))

@st.cache_data(ttl=60)
def get_data(ticker):
    df = yf.download(
        ticker,
        period="1d",
        interval="1m",
        auto_adjust=False,
        progress=False
    )
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    return df.dropna(subset=["Close"])

def calculate(df):
    df = df.copy()
    df["EMA9"] = df["Close"].ewm(span=9, adjust=False).mean()
    df["EMA20"] = df["Close"].ewm(span=20, adjust=False).mean()

    delta = df["Close"].diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)

    ag = gain.ewm(alpha=1/14, adjust=False).mean()
    al = loss.ewm(alpha=1/14, adjust=False).mean()

    rs = ag / al.replace(0, float("nan"))
    df["RSI"] = 100 - (100 / (1 + rs))
    return df

if page == "Akèy":
    st.header("Byenveni nan LOVE-SON")
    st.write("Zouti analiz edikatif pou mache Forex.")
    st.info("Chwazi yon paj nan meni agoch la.")

elif page == "Paramèt":
    st.header("Paramèt")
    st.write("Non aplikasyon: LOVE-SON")
    st.write("Tèm: Blan")
    st.write("Sous done: Yahoo Finance")
    st.write("Entèval done: 1 minit")

elif page == "Istorik":
    st.header("Istorik analiz")
    try:
        history = pd.read_csv("historique_eurusd.csv")
        st.dataframe(history, use_container_width=True)
    except FileNotFoundError:
        st.info("Pa gen fichye istorik EUR/USD nan aplikasyon an ankò.")

elif page == "7 Pè Lajan":
    st.header("Analiz 7 pè lajan")
    rows = []
    for name, ticker in PAIRS.items():
        try:
            df = get_data(ticker)
            if len(df) < 20:
                continue
            df = calculate(df)
            last = df.iloc[-1]
            rows.append({
                "Pè": name,
                "Pri": round(float(last["Close"]), 6),
                "EMA 9": round(float(last["EMA9"]), 6),
                "EMA 20": round(float(last["EMA20"]), 6),
                "RSI 14": round(float(last["RSI"]), 2),
                "Tandans": "HAUSSIÈRE" if last["EMA9"] > last["EMA20"] else "BAISSIÈRE"
            })
        except Exception:
            pass
    st.dataframe(pd.DataFrame(rows), use_container_width=True)

else:
    st.header("Analiz " + pair)
    try:
        df = get_data(PAIRS[pair])
        if len(df) < 20:
            st.warning("Pa gen ase done pou analiz.")
        else:
            df = calculate(df)
            last = df.iloc[-1]

            a, b, c = st.columns(3)
            a.metric("Pri", f"{float(last['Close']):.6f}")
            b.metric("EMA 9", f"{float(last['EMA9']):.6f}")
            c.metric("EMA 20", f"{float(last['EMA20']):.6f}")

            st.metric("RSI 14", f"{float(last['RSI']):.2f}")

            trend = "HAUSSIÈRE" if last["EMA9"] > last["EMA20"] else "BAISSIÈRE"
            st.subheader("Tandans obsève: " + trend)

            if page in ["Grafik", "Analiz EUR/USD"]:
                fig = go.Figure()
                fig.add_trace(go.Scatter(x=df.index, y=df["Close"], name="Pri"))
                fig.add_trace(go.Scatter(x=df.index, y=df["EMA9"], name="EMA 9"))
                fig.add_trace(go.Scatter(x=df.index, y=df["EMA20"], name="EMA 20"))
                st.plotly_chart(fig, use_container_width=True)

                rsi_fig = go.Figure()
                rsi_fig.add_trace(go.Scatter(x=df.index, y=df["RSI"], name="RSI 14"))
                rsi_fig.add_hline(y=70, line_dash="dash")
                rsi_fig.add_hline(y=30, line_dash="dash")
                st.plotly_chart(rsi_fig, use_container_width=True)

            st.caption("Done Yahoo Finance yo ka anreta. Analiz sa a se pou aprantisaj, li pa yon siyal pou parye.")
    except Exception as e:
        st.error("Pwoblèm pou jwenn done yo: " + str(e))
