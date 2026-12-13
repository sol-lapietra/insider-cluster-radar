# Insider Cluster-Buy Radar

Un proyecto para detectar cuando varios ejecutivos o directores de una misma empresa compran acciones de su propia compañía al mismo tiempo (ventana de 14 días) usando datos públicos de la SEC.

## Arquitectura
- **Baja y limpia datos (`src/ingest_sec.py`):** Agarra los Form 4 de la SEC y filtra solo las compras reales en mercado abierto (`code = 'P'`), sacando el ruido (bonos, opciones o planes automáticos 10b5-1).
- **Base de datos y clústeres (`sql/`):** Guarda todo en PostgreSQL (3 tablas: empresas, insiders y transacciones) y usa consultas SQL con ventanas móviles de 14 días para detectar cuando compran 3 o más personas distintas de la misma empresa.
- **Backtest (`src/backtest.py`):** Revisa con `yfinance` cómo le fue a esas acciones a 30, 60 y 90 días contra el S&P 500, contando desde la fecha en que se publicó el dato (`filing_date`) para no hacer trampa con el futuro.
- **Dashboard (`src/app.py`):** Una app simple en Streamlit para ver los últimos clústeres y los resultados.

## Herramientas
- Python (`requests`, `pandas`, `psycopg2`, `yfinance`, `streamlit`)
- PostgreSQL
- GitHub Actions