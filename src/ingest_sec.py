import os
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
import psycopg2
from psycopg2.extras import execute_values
import requests
from dotenv import load_dotenv

load_dotenv()

# La SEC exige un User-Agent con nombre y email real; si no, bloquea con HTTP 403
HEADERS = {
    "User-Agent": os.getenv("SEC_USER_AGENT", "StudentResearchProject contact@example.com"),
    "Accept-Encoding": "gzip, deflate",
}
DATABASE_URL = os.getenv("DATABASE_URL")


def init_db(conn):
    """Ejecuta schema.sql y cluster_detection.sql para asegurar que tablas y vista existan."""
    with conn.cursor() as cur:
        for sql_file in ("sql/schema.sql", "sql/cluster_detection.sql"):
            if os.path.exists(sql_file):
                with open(sql_file, "r", encoding="utf-8") as f:
                    cur.execute(f.read())
    conn.commit()


def fetch_daily_form4_urls(target_date: datetime, max_filings: int = 80) -> list[tuple[str, str]]:
    """Obtiene URLs de archivos Form 4 desde el índice maestro diario de SEC EDGAR."""
    year = target_date.year
    quarter = (target_date.month - 1) // 3 + 1
    date_str = target_date.strftime("%Y%m%d")
    idx_url = f"https://www.sec.gov/Archives/edgar/daily-index/{year}/QTR{quarter}/master.{date_str}.idx"

    resp = requests.get(idx_url, headers=HEADERS, timeout=20)
    if resp.status_code != 200:
        print(f"Sin índice disponible para {date_str} (HTTP {resp.status_code})")
        return []

    filings = []
    for line in resp.text.splitlines():
        parts = line.split("|")
        if len(parts) == 5 and parts[2] == "4":
            accession_path = parts[4].strip()  # ej: edgar/data/123456/0001234567-26-000001.txt
            accession_num = os.path.basename(accession_path).replace(".txt", "")
            txt_url = f"https://www.sec.gov/Archives/{accession_path}"
            filings.append((accession_num, txt_url))
            if len(filings) >= max_filings:
                break
    return filings


def parse_form4_submission(accession_num: str, txt_url: str) -> dict | None:
    """Extrae el bloque XML del Form 4 y filtra compras discrecionales en mercado abierto ('P')."""
    resp = requests.get(txt_url, headers=HEADERS, timeout=20)
    if resp.status_code != 200:
        return None

    text = resp.text
    start = text.find("<ownershipDocument>")
    end = text.find("</ownershipDocument>")
    if start == -1 or end == -1:
        return None

    xml_str = text[start : end + len("</ownershipDocument>")]
    try:
        root = ET.fromstring(xml_str)
    except ET.ParseError:
        return None

    issuer_cik = (root.findtext("./issuer/issuerCik") or "").strip().zfill(10)
    issuer_name = (root.findtext("./issuer/issuerName") or "").strip()
    ticker = (root.findtext("./issuer/issuerTradingSymbol") or "").strip().upper()
    if not issuer_cik or not issuer_name:
        return None

    # Detectar si existe mención a regla 10b5-1 en el documento o notas al pie
    aff_10b5 = (root.findtext("./aff10b5One") or "").strip().lower() in ("1", "true")
    footnotes_text = " ".join(fn.text or "" for fn in root.findall("./footnotes/footnote")).lower()
    is_10b5_1 = aff_10b5 or ("10b5-1" in footnotes_text)

    owners = []
    is_officer = False
    is_director = False
    for owner in root.findall("./reportingOwner"):
        ocik = (owner.findtext("./reportingOwnerId/rptOwnerCik") or "").strip().zfill(10)
        oname = (owner.findtext("./reportingOwnerId/rptOwnerName") or "").strip()
        if ocik and oname:
            owners.append((ocik, oname))
        if (owner.findtext("./reportingOwnerRelationship/isOfficer") or "").strip() in ("1", "true"):
            is_officer = True
        if (owner.findtext("./reportingOwnerRelationship/isDirector") or "").strip() in ("1", "true"):
            is_director = True

    if not owners or not (is_officer or is_director):
        return None

    tx_rows = []
    for tx in root.findall("./nonDerivativeTable/nonDerivativeTransaction"):
        code = (tx.findtext("./transactionCoding/transactionCode") or "").strip().upper()
        acq_disp = (tx.findtext("./transactionAmounts/transactionAcquiredDisposedCode/value") or "").strip().upper()
        if code != "P" or acq_disp != "A":
            continue

        tx_date = (tx.findtext("./transactionDate/value") or "").strip()
        shares_str = (tx.findtext("./transactionAmounts/transactionShares/value") or "").strip()
        price_str = (tx.findtext("./transactionAmounts/transactionPricePerShare/value") or "").strip()

        try:
            shares = float(shares_str)
            price = float(price_str)
        except ValueError:
            continue

        if shares <= 0 or price <= 0 or not tx_date:
            continue

        # Usamos el primer reporting owner como titular principal de la fila
        primary_insider_cik = owners[0][0]
        tx_rows.append((
            accession_num,
            primary_insider_cik,
            issuer_cik,
            tx_date,
            code,
            is_officer,
            is_director,
            is_10b5_1,
            shares,
            price,
        ))

    if not tx_rows:
        return None

    return {
        "issuer": (issuer_cik, ticker or None, issuer_name),
        "insiders": owners,
        "transactions": tx_rows,
    }


def upsert_records(conn, filing_date: str, parsed_items: list[dict]):
    issuers = {}
    insiders = {}
    transactions = []

    for item in parsed_items:
        icik, ticker, iname = item["issuer"]
        issuers[icik] = (icik, ticker, iname)
        for ocik, oname in item["insiders"]:
            insiders[ocik] = (ocik, oname)
        for tx in item["transactions"]:
            acc, incik, iscik, tx_date, code, off, dir_, plan, shares, price = tx
            transactions.append((
                acc, incik, iscik, filing_date, tx_date, code, off, dir_, plan, shares, price
            ))

    with conn.cursor() as cur:
        execute_values(
            cur,
            """
            INSERT INTO issuers (cik, ticker, company_name)
            VALUES %s
            ON CONFLICT (cik) DO UPDATE
            SET ticker = COALESCE(EXCLUDED.ticker, issuers.ticker),
                company_name = EXCLUDED.company_name;
            """,
            list(issuers.values()),
        )
        execute_values(
            cur,
            """
            INSERT INTO insiders (insider_cik, full_name)
            VALUES %s
            ON CONFLICT (insider_cik) DO UPDATE
            SET full_name = EXCLUDED.full_name;
            """,
            list(insiders.values()),
        )
        execute_values(
            cur,
            """
            INSERT INTO transactions (
                accession_number, insider_cik, issuer_cik, filing_date, transaction_date,
                transaction_code, is_officer, is_director, is_10b5_1, shares, price_per_share
            )
            VALUES %s
            ON CONFLICT DO NOTHING;
            """,
            transactions,
        )
    conn.commit()
    print(f"[{filing_date}] Insertadas {len(transactions)} compras discrecionales ('P').")


def run_ingestion(days_back: int = 14, max_filings_per_day: int = 80):
    if not DATABASE_URL:
        raise RuntimeError("Falta la variable de entorno DATABASE_URL.")

    conn = psycopg2.connect(DATABASE_URL)
    init_db(conn)

    today = datetime.utcnow().date()
    for offset in range(1, days_back + 1):
        target = today - timedelta(days=offset)
        if target.weekday() >= 5:  # Saltar fines de semana (SEC cerrada)
            continue

        filings = fetch_daily_form4_urls(datetime.combine(target, datetime.min.time()), max_filings_per_day)
        parsed_batch = []
        for acc_num, url in filings:
            time.sleep(0.15)  # Respetar límite de 10 req/seg de la SEC
            parsed = parse_form4_submission(acc_num, url)
            if parsed:
                parsed_batch.append(parsed)

        if parsed_batch:
            upsert_records(conn, target.isoformat(), parsed_batch)

    conn.close()


if __name__ == "__main__":
    run_ingestion(days_back=14, max_filings_per_day=80)