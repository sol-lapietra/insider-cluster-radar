CREATE TABLE IF NOT EXISTS issuers (
    cik VARCHAR(10) PRIMARY KEY,
    ticker VARCHAR(12),
    company_name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS insiders (
    insider_cik VARCHAR(10) PRIMARY KEY,
    full_name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS transactions (
    accession_number VARCHAR(25) NOT NULL,
    insider_cik VARCHAR(10) NOT NULL REFERENCES insiders(insider_cik),
    issuer_cik VARCHAR(10) NOT NULL REFERENCES issuers(cik),
    filing_date DATE NOT NULL,
    transaction_date DATE NOT NULL,
    transaction_code VARCHAR(4) NOT NULL,
    is_officer BOOLEAN DEFAULT FALSE,
    is_director BOOLEAN DEFAULT FALSE,
    is_10b5_1 BOOLEAN DEFAULT FALSE,    
    shares NUMERIC(18, 4) NOT NULL,
    price_per_share NUMERIC(14, 4),
    total_value NUMERIC(18, 2) GENERATED ALWAYS AS (shares * price_per_share) STORED,
    PRIMARY KEY (accession_number, insider_cik, transaction_date, shares, price_per_share)
);

CREATE INDEX IF NOT EXISTS idx_tx_issuer_filing
    ON transactions (issuer_cik, filing_date)
    WHERE transaction_code = 'P' AND is_10b5_1 = FALSE;