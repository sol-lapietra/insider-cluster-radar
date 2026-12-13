import os
import pandas as pd
import psycopg2
import streamlit as st
from dotenv import load_dotenv
from backtest import run_event_study

load_dotenv()
DATABASE_URL = os.getenv("DATABASE_URL")

st.set_page_config(page_title="Insider Cluster-Buy Radar", layout="wide")
st.title("Insider Cluster-Buy Radar (SEC Form 4)")
st.caption("Detección de compras discrecionales coordinadas (≥ 3 insiders en 14 días) y evaluación de retorno excedente vs. S&P 500.")


@st.cache_data(ttl=600)
def get_clusters_from_db() -> pd.DataFrame:
    if not DATABASE_URL:
        return pd.DataFrame()
    conn = psycopg2.connect(DATABASE_URL)
    df = pd.read_sql("SELECT * FROM insider_clusters;", conn)
    conn.close()
    return df


if not DATABASE_URL:
    st.error("Configurá la variable de entorno DATABASE_URL en tu archivo .env para conectar con PostgreSQL.")
    st.stop()

clusters_df = get_clusters_from_db()

if clusters_df.empty:
    st.warning("No se encontraron clústeres todavía. Ejecutá `python src/ingest_sec.py` para poblar la base de datos.")
    st.stop()

# Filtros laterales
st.sidebar.header("Filtros de Señal")
min_insiders = st.sidebar.slider("Mínimo de insiders distintos", min_value=3, max_value=10, value=3)
min_usd = st.sidebar.number_input("Monto mínimo del clúster (USD)", min_value=10000, value=50000, step=10000)

filtered = clusters_df[
    (clusters_df["distinct_insiders"] >= min_insiders)
    & (clusters_df["total_cluster_usd"] >= min_usd)
].copy()

# KPIs principales
col1, col2, col3 = st.columns(3)
col1.metric("Clústeres Detectados", len(filtered))
col2.metric("Empresas Únicas", filtered["issuer_cik"].nunique())
col3.metric("Volumen Total (USD)", f"${filtered['total_cluster_usd'].sum():,.0f}")

st.subheader("Últimas Señales de Compra en Clúster")
st.dataframe(
    filtered[["cluster_signal_date", "ticker", "company_name", "distinct_insiders", "total_cluster_usd", "buyers"]],
    use_container_width=True,
    hide_index=True,
)

st.subheader("Event-Study Backtest (Retorno Excedente vs. S&P 500)")
if st.button("Calcular Backtest (30 / 60 / 90 días)"):
    with st.spinner("Descargando precios históricos desde yfinance..."):
        bt_df = run_event_study()
    if bt_df.empty:
        st.info("No hay suficientes datos históricos posteriores a las señales para calcular retornos.")
    else:
        b1, b2, b3 = st.columns(3)
        for col, h in zip((b1, b2, b3), (30, 60, 90)):
            serie = bt_df[f"excess_ret_{h}d"].dropna()
            if not serie.empty:
                col.metric(f"Alpha Promedio {h}d", f"{serie.mean():.2f}%", f"Win-rate: {(serie > 0).mean()*100:.1f}%")
            else:
                col.metric(f"Alpha Promedio {h}d", "N/A")
        st.dataframe(bt_df, use_container_width=True, hide_index=True)