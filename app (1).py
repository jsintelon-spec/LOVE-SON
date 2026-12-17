import base64
import hashlib
import html
import os
import secrets
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from urllib.parse import urlencode, urlsplit, urlunsplit

import pandas as pd
import plotly.graph_objects as go
import requests
import streamlit as st
import yfinance as yf
from plotly.subplots import make_subplots


st.set_page_config(
    page_title="LOVE-SON PRO | Forex Academy",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded",
)

PAIRS = {
    "EUR/USD": "EURUSD=X",
    "GBP/USD": "GBPUSD=X",
    "USD/JPY": "JPY=X",
    "XAU/USD": "XAUUSD=X",
    "USD/CHF": "CHF=X",
    "AUD/USD": "AUDUSD=X",
    "USD/CAD": "CAD=X",
    "NZD/USD": "NZDUSD=X",
}

TIMEFRAMES = {
    "1 minute": ("1m", "1d"),
    "5 minutes": ("5m", "5d"),
    "15 minutes": ("15m", "1mo"),
    "1 hour": ("1h", "2y"),
    "1 day": ("1d", "5y"),
}

NEWS_FEEDS = [
    ("Banque centrale européenne", "https://www.ecb.europa.eu/rss/press.html"),
    ("Réserve fédérale américaine", "https://www.federalreserve.gov/feeds/press_all.xml"),
    ("Banque d'Angleterre", "https://www.bankofengland.co.uk/rss/news"),
]

st.markdown(
    """
    <style>
    :root { color-scheme: dark; }
    .stApp { background: #080d18; color: #e8edf7; }
    [data-testid="stSidebar"] { background: #0c1422; border-right: 1px solid #1b2940; }
    h1, h2, h3 { color: #f5f7fb; letter-spacing: -.025em; }
    [data-testid="stMetric"] {
      background: linear-gradient(145deg, #121e30, #0d1726);
      border: 1px solid #1b2b42; padding: 16px; border-radius: 12px;
    }
    [data-testid="stMetricLabel"] { color: #9aaac1; }
    div[data-testid="stAlert"] { border-radius: 10px; }
    .hero {
      padding: 26px 30px; border: 1px solid #20334d; border-radius: 16px;
      background: radial-gradient(ellipse at 85% 10%, #123a3a 0, transparent 38%),
                  linear-gradient(120deg, #111e30, #0c1422);
      margin: 8px 0 24px;
    }
    .hero-kicker { color: #44d6a1; font-weight: 700; font-size: .78rem;
      letter-spacing: .14em; text-transform: uppercase; }
    .hero h1 { margin: 8px 0 6px; font-size: clamp(2rem, 5vw, 3rem); }
    .hero p { color: #a7b6cb; margin: 0; }
    .source-note { color: #9aaac1; font-size: .82rem; }
    </style>
    """,
    unsafe_allow_html=True,
)


def secret_value(name):
    """Read deployment secrets without ever rendering their values."""
    try:
        value = st.secrets.get(name)
    except Exception:
        value = None
    return value or os.environ.get(name)


def supabase_config():
    url = secret_value("SUPABASE_URL")
    key = secret_value("SUPABASE_ANON_KEY")
    if not url or not key:
        return None
    url = url.rstrip("/")
    parsed_url = urlsplit(url)
    if parsed_url.scheme != "https" or not parsed_url.netloc:
        st.error("SUPABASE_URL doit être une URL HTTPS valide ; aucune donnée de compte ne sera envoyée.")
        return None
    return url, key


def app_redirect_url():
    current_url = getattr(st.context, "url", "")
    if not current_url:
        return ""
    parsed = urlsplit(current_url)
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", ""))


def auth_headers(api_key, access_token=None):
    return {
        "apikey": api_key,
        "Authorization": f"Bearer {access_token or api_key}",
        "Content-Type": "application/json",
    }


def save_session(auth_result):
    st.session_state["auth_session"] = {
        "access_token": auth_result["access_token"],
        "refresh_token": auth_result.get("refresh_token", ""),
        "user": auth_result.get("user", {}),
    }


def process_oauth_callback(config):
    code = st.query_params.get("code")
    if not code:
        return

    expected_state = st.session_state.get("oauth_state")
    received_state = st.query_params.get("state")
    verifier = st.session_state.get("oauth_verifier")
    if not expected_state or not verifier or received_state != expected_state:
        st.error("Connexion Google interrompue : l'état de sécurité OAuth est invalide.")
        st.query_params.clear()
        return

    url, key = config
    response = requests.post(
        f"{url}/auth/v1/token",
        params={"grant_type": "pkce"},
        headers=auth_headers(key),
        json={"auth_code": code, "code_verifier": verifier},
        timeout=15,
    )
    if response.ok:
        save_session(response.json())
        st.session_state.pop("oauth_state", None)
        st.session_state.pop("oauth_verifier", None)
        st.query_params.clear()
        st.rerun()
    else:
        st.error("Connexion Google impossible. Vérifiez la configuration OAuth Supabase.")
        st.query_params.clear()


def create_oauth_url(config):
    redirect_url = app_redirect_url()
    if not redirect_url:
        st.error("URL de retour indisponible. Configurez l'URL de l'application dans Supabase.")
        return None

    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode("ascii")).digest()
    ).decode("ascii").rstrip("=")
    state = secrets.token_urlsafe(32)
    st.session_state["oauth_verifier"] = verifier
    st.session_state["oauth_state"] = state
    url, _ = config
    params = {
        "provider": "google",
        "redirect_to": redirect_url,
        "code_challenge": challenge,
        "code_challenge_method": "s256",
        "state": state,
    }
    return f"{url}/auth/v1/authorize?{urlencode(params)}"


def register_or_login(config, email, password, action):
    url, key = config
    if action == "Créer un compte":
        endpoint = f"{url}/auth/v1/signup"
    else:
        endpoint = f"{url}/auth/v1/token"
    params = {"grant_type": "password"} if action == "Se connecter" else None
    response = requests.post(
        endpoint,
        params=params,
        headers=auth_headers(key),
        json={"email": email, "password": password},
        timeout=15,
    )
    if not response.ok:
        try:
            detail = response.json().get("msg") or response.json().get("message")
        except ValueError:
            detail = None
        st.error(detail or "Authentification impossible. Vérifiez les informations et la configuration Supabase.")
        return
    result = response.json()
    if result.get("access_token"):
        save_session(result)
        st.rerun()
    st.success("Compte créé. Vérifiez votre courriel pour confirmer l'inscription.")


def logout():
    session = st.session_state.pop("auth_session", None)
    config = supabase_config()
    if session and config and session.get("access_token"):
        try:
            requests.post(
                f"{config[0]}/auth/v1/logout",
                headers=auth_headers(config[1], session["access_token"]),
                timeout=10,
            )
        except requests.RequestException:
            st.warning("La session locale est fermée, mais Supabase n'a pas confirmé la déconnexion.")
    st.rerun()


@st.cache_data(ttl=60, show_spinner=False)
def get_market_data(ticker, interval, period):
    data = yf.download(
        ticker,
        period=period,
        interval=interval,
        auto_adjust=False,
        progress=False,
        threads=False,
    )
    if data.empty:
        return pd.DataFrame()
    if isinstance(data.columns, pd.MultiIndex):
        data.columns = data.columns.get_level_values(0)
    required = ["Open", "High", "Low", "Close"]
    if not all(column in data.columns for column in required):
        return pd.DataFrame()
    return data.dropna(subset=required).copy()


def load_market_data(ticker, interval, period):
    try:
        return get_market_data(ticker, interval, period)
    except Exception as error:
        st.error(f"Erreur lors de la récupération de la source marché : {error}")
        return pd.DataFrame()


def calculate_indicators(data):
    result = data.copy()
    close = result["Close"].astype(float)
    result["EMA9"] = close.ewm(span=9, adjust=False).mean()
    result["EMA20"] = close.ewm(span=20, adjust=False).mean()

    delta = close.diff()
    average_gain = delta.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
    average_loss = -delta.clip(upper=0).ewm(alpha=1 / 14, adjust=False).mean()
    relative_strength = average_gain / average_loss.replace(0, float("nan"))
    result["RSI14"] = 100 - (100 / (1 + relative_strength))
    result.loc[(average_loss == 0) & (average_gain > 0), "RSI14"] = 100

    result["MACD"] = close.ewm(span=12, adjust=False).mean() - close.ewm(
        span=26, adjust=False
    ).mean()
    result["MACD_SIGNAL"] = result["MACD"].ewm(span=9, adjust=False).mean()
    result["MACD_HIST"] = result["MACD"] - result["MACD_SIGNAL"]
    return result


def trend_description(last):
    if last["EMA9"] > last["EMA20"]:
        return "Haussière", "Les cours récents sont au-dessus de leur moyenne courte."
    if last["EMA9"] < last["EMA20"]:
        return "Baissière", "Les cours récents sont sous leur moyenne courte."
    return "Neutre", "Les EMA 9 et 20 sont proches ; la tendance est peu marquée."


def format_price(pair, value):
    digits = 3 if "JPY" in pair else (2 if pair == "XAU/USD" else 5)
    return f"{float(value):,.{digits}f}"


def plot_market(data, pair, timeframe):
    chart = make_subplots(
        rows=3,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.045,
        row_heights=[0.58, 0.21, 0.21],
        subplot_titles=("Prix et moyennes mobiles", "MACD (12, 26, 9)", "RSI (14)"),
    )
    chart.add_trace(
        go.Candlestick(
            x=data.index,
            open=data["Open"],
            high=data["High"],
            low=data["Low"],
            close=data["Close"],
            name=pair,
            increasing_line_color="#2fd39a",
            decreasing_line_color="#ff6b78",
        ),
        row=1,
        col=1,
    )
    chart.add_trace(
        go.Scatter(x=data.index, y=data["EMA9"], name="EMA 9", line={"color": "#f0b84c", "width": 1.4}),
        row=1,
        col=1,
    )
    chart.add_trace(
        go.Scatter(x=data.index, y=data["EMA20"], name="EMA 20", line={"color": "#5ca8ff", "width": 1.4}),
        row=1,
        col=1,
    )
    chart.add_trace(
        go.Bar(x=data.index, y=data["MACD_HIST"], name="Histogramme MACD", marker_color="#607d9e"),
        row=2,
        col=1,
    )
    chart.add_trace(go.Scatter(x=data.index, y=data["MACD"], name="MACD", line={"color": "#48c6ef"}), row=2, col=1)
    chart.add_trace(go.Scatter(x=data.index, y=data["MACD_SIGNAL"], name="Signal", line={"color": "#ba8cff"}), row=2, col=1)
    chart.add_trace(go.Scatter(x=data.index, y=data["RSI14"], name="RSI 14", line={"color": "#44d6a1"}), row=3, col=1)
    chart.add_hline(y=70, line_dash="dash", line_color="#ff6b78", row=3, col=1)
    chart.add_hline(y=30, line_dash="dash", line_color="#5ca8ff", row=3, col=1)
    chart.update_layout(
        template="plotly_dark",
        height=740,
        margin={"l": 8, "r": 8, "t": 48, "b": 8},
        paper_bgcolor="#0c1422",
        plot_bgcolor="#0c1422",
        xaxis_rangeslider_visible=False,
        legend={"orientation": "h", "y": 1.04, "x": 0},
        title={"text": f"{pair} · {timeframe}", "x": 0.02},
    )
    chart.update_xaxes(showgrid=True, gridcolor="#1b2940")
    chart.update_yaxes(showgrid=True, gridcolor="#1b2940")
    return chart


def persist_analysis(pair, timeframe, last, trend):
    config = supabase_config()
    session = st.session_state.get("auth_session")
    if not config or not session:
        return False
    row = {
        "user_id": session.get("user", {}).get("id"),
        "pair": pair,
        "timeframe": timeframe,
        "price": float(last["Close"]),
        "rsi14": float(last["RSI14"]) if pd.notna(last["RSI14"]) else None,
        "trend": trend,
    }
    response = requests.post(
        f"{config[0]}/rest/v1/analysis_history",
        headers={**auth_headers(config[1], session["access_token"]), "Prefer": "return=minimal"},
        json=row,
        timeout=12,
    )
    if not response.ok:
        st.error("Impossible d'enregistrer l'analyse. Vérifiez la configuration de la table Supabase.")
        return False
    return True


def load_saved_history():
    config = supabase_config()
    session = st.session_state.get("auth_session")
    if not config or not session:
        return []
    response = requests.get(
        f"{config[0]}/rest/v1/analysis_history",
        params={"select": "pair,timeframe,price,rsi14,trend,created_at", "order": "created_at.desc", "limit": "100"},
        headers=auth_headers(config[1], session["access_token"]),
        timeout=12,
    )
    if not response.ok:
        st.error("Impossible de charger l'historique Supabase. Vérifiez le schéma et les politiques RLS.")
        return []
    return response.json()


@st.cache_data(ttl=900, show_spinner=False)
def get_economic_news():
    articles = []
    unavailable_sources = []
    for source, feed_url in NEWS_FEEDS:
        try:
            response = requests.get(
                feed_url,
                headers={"User-Agent": "LOVE-SON-PRO/1.0 (economic education)"},
                timeout=10,
            )
            response.raise_for_status()
            root = ET.fromstring(response.content)
            for item in root.iter():
                fields = {}
                for child in list(item):
                    tag = child.tag.rsplit("}", 1)[-1].lower()
                    if tag in {"title", "link", "description", "pubdate", "published", "updated"}:
                        fields[tag] = (child.text or "").strip()
                title = fields.get("title")
                link = fields.get("link")
                if title and link:
                    summary = html.unescape(fields.get("description", ""))
                    articles.append(
                        {
                            "source": source,
                            "title": title,
                            "link": link,
                            "summary": summary[:450],
                            "published": fields.get("pubdate") or fields.get("published") or fields.get("updated", ""),
                        }
                    )
        except (requests.RequestException, ET.ParseError, ValueError):
            unavailable_sources.append(source)
    return articles[:30], unavailable_sources


COURSES = {
    "Français": [
        ("Les bases du Forex", "Une paire compare deux devises : la première est la devise de base, la seconde celle de cotation. Le taux indique combien vaut une unité de la devise de base. Le marché des changes comporte des risques, notamment l'effet de levier."),
        ("Lire les chandeliers japonais", "Chaque bougie représente une période. Le corps relie ouverture et clôture ; les mèches montrent les extrêmes. Une bougie isolée ne prédit pas la suite : lisez-la dans son contexte et sur plusieurs périodes."),
        ("EMA 9 et EMA 20", "Une moyenne mobile exponentielle pondère davantage les cours récents. Comparer EMA 9 et EMA 20 aide à décrire une dynamique, mais un croisement peut être tardif ou produire de faux signaux."),
        ("RSI 14", "Le RSI mesure la vitesse des variations sur 14 périodes. Les zones 70 et 30 sont des repères souvent étudiés, pas des ordres automatiques d'achat ou de vente."),
        ("MACD", "Le MACD compare les EMA 12 et 26 ; sa ligne de signal est une EMA 9 du MACD. L'histogramme représente leur écart. Cet indicateur peut aider à étudier le momentum, sans garantir une direction."),
    ],
    "Kreyòl ayisyen": [
        ("Baz Forex la", "Yon pè lajan konpare de lajan: premye a se lajan baz la, dezyèm nan se lajan kotasyon an. Pri a montre valè premye lajan an an rapò ak dezyèm nan. Forex gen risk, sitou lè gen levye."),
        ("Li chandèl Japonè yo", "Chak chandèl reprezante yon peryòd. Kò a montre ouvèti ak fèmti; mèch yo montre pi wo ak pi ba pri yo. Yon sèl chandèl pa ka predi sa k ap vini."),
        ("EMA 9 ak EMA 20", "Mwayèn mobil eksponansyèl bay pri resan yo plis pwa. Konpare EMA 9 ak EMA 20 ka ede dekri tandans lan, men kwazman an pa yon garanti."),
        ("RSI 14", "RSI mezire vitès chanjman pri yo sou 14 peryòd. Nivo 70 ak 30 se referans pou aprann, se pa lòd otomatik pou achte oswa vann."),
        ("MACD", "MACD konpare EMA 12 ak EMA 26. Liy siyal la se yon EMA 9 sou MACD a; istogram nan montre diferans lan. Endikatè a pa garanti direksyon mache a."),
    ],
}


def assistant_reply(question, pair, last=None):
    text = question.lower()
    if any(term in text for term in ("rsi", "surachat", "survente")):
        answer = "Le RSI 14 mesure le momentum. Des valeurs au-dessus de 70 ou en dessous de 30 sont des repères, pas des preuves de retournement : une tendance forte peut persister."
    elif any(term in text for term in ("ema", "moyenne mobile")):
        answer = "Les EMA donnent plus de poids aux cours récents. EMA 9 au-dessus d'EMA 20 décrit une dynamique courte plus forte ; cela ne prédit pas le prochain mouvement."
    elif "macd" in text:
        answer = "Le MACD compare les EMA 12 et 26 ; sa ligne de signal lisse le MACD sur 9 périodes. Les croisements et l'histogramme décrivent le momentum, avec des retards et de faux signaux possibles."
    elif any(term in text for term in ("chandelier", "bougie")):
        answer = "Une bougie résume ouverture, plus haut, plus bas et clôture d'une période. Interprétez le corps et les mèches avec le contexte, le timeframe et les autres éléments du graphique."
    elif any(term in text for term in ("tendance", "marché", "prix", "mouvement")):
        if last is not None:
            label, detail = trend_description(last)
            answer = f"Pour {pair}, les dernières données reçues suggèrent une lecture EMA {label.lower()} : {detail} RSI 14 à {last['RSI14']:.1f}. Ce constat décrit les données disponibles, pas une prévision."
        else:
            answer = "Pour analyser un mouvement, comparez le prix aux EMA 9/20, étudiez le RSI et le MACD, puis vérifiez le timeframe et les nouvelles. Aucun indicateur ne garantit un résultat."
    else:
        answer = "Je peux expliquer les chandeliers, les EMA 9/20, le RSI 14, le MACD et les risques des nouvelles économiques. Posez une question précise sur l'un de ces sujets."
    return answer + " Contenu éducatif uniquement, sans conseil financier ni bénéfice garanti."


def render_auth_page():
    st.header("Compte et confidentialité")
    config = supabase_config()
    session = st.session_state.get("auth_session")
    if not config:
        st.warning(
            "Supabase n'est pas configuré. Ajoutez SUPABASE_URL et SUPABASE_ANON_KEY "
            "aux secrets de déploiement pour activer les comptes et l'historique privé."
        )
        st.markdown(
            "Dans Supabase, exécutez `supabase/schema.sql` dans le SQL Editor. "
            "Configurez ensuite Google dans **Authentication → Providers** et ajoutez "
            "l'URL de cette application aux URL de redirection autorisées."
        )
        st.caption("Utilisez uniquement la clé anon/publishable dans SUPABASE_ANON_KEY. Ne placez jamais la clé service_role dans les secrets de l'application.")
        return

    if session:
        user = session.get("user", {})
        st.success(f"Connecté : {user.get('email', 'compte LOVE-SON PRO')}")
        st.caption("L'historique de vos analyses est enregistré dans votre espace Supabase privé.")
        if st.button("Se déconnecter", type="secondary"):
            logout()
        return

    st.write("Créez un compte ou connectez-vous. Les mots de passe sont transmis directement à Supabase via HTTPS.")
    callback_url = app_redirect_url()
    if callback_url:
        st.caption(f"URL de retour OAuth à autoriser dans Supabase : {callback_url}")
    auth_tab, google_tab = st.tabs(["Courriel", "Google"])
    with auth_tab:
        action = st.radio("Action", ["Se connecter", "Créer un compte"], horizontal=True)
        with st.form("supabase_email_auth"):
            email = st.text_input("Adresse courriel", autocomplete="email")
            password = st.text_input("Mot de passe", type="password", autocomplete="current-password")
            submit = st.form_submit_button(action, type="primary")
        if submit:
            if not email or not password:
                st.error("Saisissez une adresse courriel et un mot de passe.")
            else:
                try:
                    register_or_login(config, email.strip(), password, action)
                except requests.RequestException:
                    st.error("Supabase est temporairement inaccessible. Réessayez plus tard.")
    with google_tab:
        st.caption("Le fournisseur Google OAuth doit être activé dans le projet Supabase.")
        oauth_url = create_oauth_url(config)
        if oauth_url:
            st.link_button("Continuer avec Google", oauth_url, type="primary")


def render_settings():
    st.header("Paramètres")
    st.write("**Nom de l'application :** LOVE-SON PRO")
    st.write("**Affichage :** mode sombre")
    st.write("**Données de marché :** Yahoo Finance ; les cours peuvent être différés et ne sont pas garantis en temps réel.")
    st.write("**Actualités :** flux des banques centrales européennes, américaine et britannique.")
    st.write("**Comptes et stockage :** Supabase (activé uniquement lorsque les secrets de déploiement sont définis).")
    if st.button("Actualiser les données en cache"):
        get_market_data.clear()
        get_economic_news.clear()
        st.success("Le cache de marché et d'actualités a été vidé.")
    st.caption("Tous les indicateurs sont descriptifs et éducatifs. Ils ne constituent pas des conseils financiers.")


def render_dashboard():
    st.markdown(
        """
        <div class="hero">
          <div class="hero-kicker">Marchés · Analyse · Apprentissage</div>
          <h1>LOVE-SON PRO</h1>
          <p>Un espace clair pour observer le Forex, comprendre les indicateurs et apprendre à votre rythme.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )
    pair = st.selectbox("Paire à suivre", list(PAIRS), key="dashboard_pair")
    timeframe = st.selectbox("Timeframe", list(TIMEFRAMES), index=2, key="dashboard_tf")
    interval, period = TIMEFRAMES[timeframe]
    with st.spinner("Chargement des données du fournisseur…"):
        data = load_market_data(PAIRS[pair], interval, period)
    if data.empty:
        st.warning("Aucune donnée de marché n'est disponible auprès de Yahoo Finance pour cette paire et cette période. Aucun prix de remplacement n'est affiché.")
        return
    data = calculate_indicators(data)
    last = data.iloc[-1]
    trend, detail = trend_description(last)
    columns = st.columns(4)
    columns[0].metric(pair, format_price(pair, last["Close"]))
    columns[1].metric("EMA 9", format_price(pair, last["EMA9"]))
    columns[2].metric("RSI 14", f"{last['RSI14']:.1f}" if pd.notna(last["RSI14"]) else "N/D")
    columns[3].metric("Tendance EMA", trend)
    st.plotly_chart(plot_market(data, pair, timeframe), use_container_width=True)
    st.caption(
        f"{detail} Données fournies par Yahoo Finance, susceptibles d'être différées. "
        f"Dernière bougie : {data.index[-1]}. L'analyse est éducative et non un signal de trading."
    )


def render_analysis(pair):
    st.header(f"Analyse du marché · {pair}")
    timeframe = st.selectbox("Timeframe", list(TIMEFRAMES), index=2, key=f"analysis_tf_{pair}")
    interval, period = TIMEFRAMES[timeframe]
    with st.spinner(f"Récupération des données {pair}…"):
        data = load_market_data(PAIRS[pair], interval, period)
    if data.empty:
        st.warning("La source ne fournit actuellement aucune donnée pour cette paire/timeframe. Aucun indicateur n'est calculé sur des données absentes.")
        return None
    data = calculate_indicators(data)
    if len(data) < 26:
        st.warning("L'historique disponible est court : les indicateurs et la tendance peuvent être incomplets.")
    last = data.iloc[-1]
    trend, explanation = trend_description(last)
    left, middle, right = st.columns(3)
    left.metric("Dernier prix", format_price(pair, last["Close"]))
    middle.metric("RSI 14", f"{last['RSI14']:.2f}" if pd.notna(last["RSI14"]) else "N/D")
    right.metric("Tendance EMA 9/20", trend)
    st.caption(explanation)
    st.plotly_chart(plot_market(data, pair, timeframe), use_container_width=True)
    with st.expander("Comprendre ces indicateurs"):
        st.markdown(
            "- **EMA 9 / EMA 20** : moyennes mobiles exponentielles, utilisées pour observer la dynamique récente.\n"
            "- **RSI 14** : oscillateur de momentum ; 70 et 30 sont des repères usuels, pas des ordres.\n"
            "- **MACD (12, 26, 9)** : comparaison de moyennes mobiles pour étudier le momentum.\n"
            "- **Chandeliers** : ouverture, plus haut, plus bas et clôture de chaque période."
        )
    st.caption("Les cours peuvent être différés ou incomplets. Cette analyse éducative ne constitue pas un conseil financier ni une promesse de bénéfice.")
    if st.session_state.get("auth_session") and st.button("Enregistrer dans mon historique", type="secondary"):
        try:
            if persist_analysis(pair, timeframe, last, trend):
                st.success("Analyse ajoutée à votre historique privé.")
        except requests.RequestException:
            st.error("Supabase est inaccessible ; l'analyse n'a pas été enregistrée.")
    return data


def render_pairs():
    st.header("Paires suivies")
    timeframe = st.selectbox("Période d'analyse", list(TIMEFRAMES), index=2, key="pairs_tf")
    interval, period = TIMEFRAMES[timeframe]
    rows = []
    unavailable = []
    with st.spinner("Lecture des cotations disponibles…"):
        for pair, ticker in PAIRS.items():
            try:
                data = get_market_data(ticker, interval, period)
                if data.empty:
                    unavailable.append(pair)
                    continue
                data = calculate_indicators(data)
                last = data.iloc[-1]
                trend, _ = trend_description(last)
                rows.append(
                    {
                        "Paire": pair,
                        "Dernier prix": format_price(pair, last["Close"]),
                        "EMA 9": format_price(pair, last["EMA9"]),
                        "EMA 20": format_price(pair, last["EMA20"]),
                        "RSI 14": round(float(last["RSI14"]), 2) if pd.notna(last["RSI14"]) else None,
                        "Tendance": trend,
                    }
                )
            except Exception:
                unavailable.append(pair)
                continue
    if rows:
        st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)
    else:
        st.warning("Aucune cotation n'est disponible pour les paires suivies.")
    if unavailable:
        st.caption("Données indisponibles pour : " + ", ".join(unavailable))
    st.caption("Source : Yahoo Finance. Les cotations peuvent être différées. Une ligne absente signifie que la source n'a pas fourni de donnée exploitable.")


def render_history():
    st.header("Historique des analyses")
    session = st.session_state.get("auth_session")
    if session:
        try:
            saved = load_saved_history()
            if saved:
                st.subheader("Historique privé Supabase")
                st.dataframe(pd.DataFrame(saved), hide_index=True, use_container_width=True)
            else:
                st.info("Aucune analyse enregistrée dans votre compte.")
        except requests.RequestException:
            st.error("Impossible de joindre Supabase pour charger votre historique.")
    else:
        st.info("Connectez-vous pour enregistrer et consulter un historique privé dans Supabase.")
    try:
        legacy = pd.read_csv("historique_eurusd.csv")
        st.subheader("Historique local existant")
        st.dataframe(legacy, use_container_width=True)
    except FileNotFoundError:
        st.caption("Aucun fichier historique_eurusd.csv local n'est présent.")
    except pd.errors.ParserError:
        st.error("Le fichier historique local existe, mais son format CSV est illisible.")


def render_academy():
    st.header("LOVE-SON Academy")
    language = st.radio("Langue / Lang", list(COURSES), horizontal=True)
    for title, lesson in COURSES[language]:
        with st.expander(title):
            st.write(lesson)
    st.info("Ces leçons sont des ressources d'apprentissage et ne constituent pas une recommandation d'investissement.")


def render_news():
    st.header("Actualités économiques")
    st.write("Flux d'actualités publiés par des banques centrales. Une annonce peut accroître la volatilité, mais son impact dépend du contexte et des attentes du marché.")
    with st.spinner("Chargement des flux officiels…"):
        articles, unavailable_sources = get_economic_news()
    if not articles:
        st.warning("Les flux ne sont pas accessibles pour le moment. Aucun calendrier ou titre de remplacement n'est affiché.")
    if unavailable_sources:
        st.caption("Flux temporairement indisponibles : " + ", ".join(unavailable_sources))
    for article in articles:
        st.markdown(f"**[{article['title']}]({article['link']})**")
        st.caption(f"{article['source']} · {article['published']}")
        if article["summary"]:
            st.write(article["summary"])
    st.info("Calendrier économique : aucune source de calendrier en temps réel n'est configurée. Consultez les sites officiels des banques centrales pour les dates et annonces.")
    st.caption("Les nouvelles ne prédisent pas à elles seules la direction d'une paire. Vérifiez toujours la source et la date de publication.")


def render_assistant(pair, latest_data):
    st.header("Assistant LOVE-SON")
    st.write("Assistant pédagogique pour comprendre les indicateurs et les notions de marché. Il ne prédit pas les prix et ne donne pas de signaux d'achat ou de vente.")
    question = st.text_input("Votre question", placeholder="Ex. Que signifie le RSI 14 ?")
    if st.button("Expliquer", type="primary", disabled=not question.strip()):
        last = latest_data.iloc[-1] if latest_data is not None and not latest_data.empty else None
        st.markdown("**LOVE-SON AI**")
        st.write(assistant_reply(question, pair, last))
    st.caption("Les réponses sont pédagogiques et fondées sur des explications générales et les données de l'analyse en cours, si disponibles. Pas de bénéfice garanti.")


def main():
    config = supabase_config()
    if config:
        try:
            process_oauth_callback(config)
        except requests.RequestException:
            st.error("Supabase n'a pas pu terminer la connexion OAuth.")

    st.sidebar.markdown("## 📈 LOVE-SON PRO")
    st.sidebar.caption("Forex · Analyse · Apprentissage")
    page = st.sidebar.radio(
        "Navigation",
        [
            "Dashboard",
            "Analyse",
            "Paires",
            "Historique",
            "Academy",
            "Actualités",
            "LOVE-SON AI",
            "Compte",
            "Paramètres",
        ],
        label_visibility="collapsed",
    )
    pair = st.sidebar.selectbox("Paire de marché", list(PAIRS), index=0)
    session = st.session_state.get("auth_session")
    if session:
        st.sidebar.success(f"Connecté · {session.get('user', {}).get('email', '')}")
    else:
        st.sidebar.caption("Mode visiteur · Connexion facultative")

    st.sidebar.markdown("---")
    st.sidebar.caption("Données de marché : Yahoo Finance · possibles délais")
    st.sidebar.caption(f"Mise à jour : {datetime.now(timezone.utc).strftime('%H:%M UTC')}")

    latest = None
    if page == "Dashboard":
        render_dashboard()
    elif page == "Analyse":
        latest = render_analysis(pair)
    elif page == "Paires":
        render_pairs()
    elif page == "Historique":
        render_history()
    elif page == "Academy":
        render_academy()
    elif page == "Actualités":
        render_news()
    elif page == "LOVE-SON AI":
        interval, period = TIMEFRAMES["15 minutes"]
        latest = load_market_data(PAIRS[pair], interval, period)
        if not latest.empty:
            latest = calculate_indicators(latest)
        else:
            latest = None
        render_assistant(pair, latest)
    elif page == "Compte":
        render_auth_page()
    else:
        render_settings()


main()
