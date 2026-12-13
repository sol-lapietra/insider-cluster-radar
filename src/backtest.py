import os
from datetime import timedelta
import pandas as pd
import psycopg2
import yfinance as yf
from dotenv import load_dotenv

load_dotenv()
DATABASE_URL = os.getenv("DATABASE_URL")


def load_clusters() -> pd.DataFrame:
    if not DATABASE_URL:
        raise RuntimeError("Falta la variable de entorno DATABASE_URL.")
    conn = psycopg2.connect(DATABASE_URL)
    query = """
        SELECT
            issuer_cik,
            ticker,
            company_name,
            cluster_signal_date,
            distinct_insiders,
            total_cluster_usd,
            buyers
        FROM insider_clusters
        WHERE ticker IS NOT NULL AND ticker <> ''
        ORDER BY cluster_signal_date DESC;
    """
    df = pd.read_sql(query, conn)
    conn.close()
    return df


def compute_forward_return(prices: pd.Series, signal_date: pd.Timestamp, horizon_days: int) -> float | None:
    """Calcula el retorno porcentual desde el primer día hábil >= signal_date hasta +horizon_days."""
    future_prices = prices[prices.index >= signal_date]
    if len(future_prices) < 2:
        return None

    entry_date = future_prices.index[0]
    entry_price = float(future_prices.iloc[0])
    target_date = entry_date + timedelta(days=horizon_days)

    exit_prices = prices[prices.index >= target_date]
    if exit_prices.empty:
        return None

    exit_price = float(exit_prices.iloc[0])
    return (exit_price - entry_price) / entry_price


def run_event_study(horizons: tuple[int, ...] = (30, 60, 90)) -> pd.DataFrame:
    clusters = load_clusters()
    if clusters.empty:
        print("No hay clústeres con ticker válido en la base de datos todavía.")
        return pd.DataFrame()

    clusters["cluster_signal_date"] = pd.to_datetime(clusters["cluster_signal_date"])
    min_date = clusters["cluster_signal_date"].min() - timedelta(days=5)
    max_date = clusters["cluster_signal_date"].max() + timedelta(days=max(horizons) + 10)

    tickers = sorted(clusters["ticker"].unique().tolist()) + ["^GSPC"]
    raw_data = yf.download(tickers, start=min_date.strftime("%Y-%m-%d"), end=max_date.strftime("%Y-%m-%d"), progress=False)

    close_df = raw_data["Close"] if isinstance(raw_data.columns, pd.MultiIndex) else raw_data[["Close"]]
    if "^GSPC" not in close_df.columns:
        raise RuntimeError("No se pudieron descargar precios del benchmark S&P 500 (^GSPC).")

    spy_series = close_df["^GSPC"].dropna()
    results = []

    for _, row in clusters.iterrows():
        ticker = row["ticker"]
        sig_date = row["cluster_signal_date"]
        if ticker not in close_df.columns:
            continue

        stock_series = close_df[ticker].dropna()
        record = {
            "ticker": ticker,
            "company_name": row["company_name"],
            "signal_date": sig_date.date(),
            "distinct_insiders": row["distinct_insiders"],
            "total_cluster_usd": float(row["total_cluster_usd"]),
        }

        for h in horizons:
            r_stock = compute_forward_return(stock_series, sig_date, h)
            r_spy = compute_forward_return(spy_series, sig_date, h)
            record[f"stock_ret_{h}d"] = round(r_stock * 100, 2) if r_stock is not None else None
            record[f"spy_ret_{h}d"] = round(r_spy * 100, 2) if r_spy is not None else None
            record[f"excess_ret_{h}d"] = (
                round((r_stock - r_spy) * 100, 2) if (r_stock is not None and r_spy is not None) else None
            )

        results.append(record)

    return pd.DataFrame(results)


if __name__ == "__main__":
    df_bt = run_event_study()
    if not df_bt.empty:
        print(df_bt.head(15).to_string(index=False))
        for h in (30, 60, 90):
            col = f"excess_ret_{h}d"
            valid = df_bt[col].dropna()
            if not valid.empty:
                win_rate = (valid > 0).mean() * 100
                print(f"Horizonte {h}d -> Alpha promedio: {valid.mean():.2f}% | Win-rate vs S&P 500: {win_rate:.1f}% (n={len(valid)})")