# Auxchamps Agentic ETL Pipeline

**Zero-error, cloud-native ETL pipeline** that automates daily extraction of pricing and article data from the Auxchamps corporate dashboard and appends it to a SharePoint-hosted Excel file.

## Architecture

```mermaid
graph LR
    A[Playwright<br>Browser Automation] --> B[Gemini 2.5 Flash<br>Multimodal Extraction]
    B --> C{Pydantic<br>Validation}
    C -->|Valid| D[Microsoft Graph API<br>Excel Append]
    C -->|Invalid| E[Self-Healing<br>Correction Loop]
    E --> B
    D --> F[SharePoint<br>Excel File]
```

### Tech Stack

| Layer | Technology |
|---|---|
| Orchestration | LangGraph (stateful, self-healing) |
| Browser Automation | Playwright (async, headless Chromium) |
| AI Extraction | Gemini 2.5 Flash via Vertex AI |
| Data Validation | Pydantic (strict schema enforcement) |
| Excel Update | Microsoft Graph API + MSAL |
| Observability | LangSmith + structlog |
| Deployment | Docker + GCP Cloud Run |

## Project Structure

```
src/
├── config/settings.py          # Environment variable validation
├── extraction/browser.py       # Playwright dashboard scraping
├── transformation/
│   ├── schemas.py              # Pydantic data models
│   └── llm_extractor.py        # Gemini 2.5 Flash invocation
├── loading/
│   ├── auth.py                 # MSAL OAuth2 authentication
│   └── graph_api.py            # Graph API Excel operations
├── graph/
│   ├── state.py                # LangGraph state definition
│   ├── nodes.py                # Pipeline node implementations
│   └── workflow.py             # Graph assembly
└── observability/logging.py    # Structured JSON logging
```

## Setup

### 1. Clone and install

```bash
git clone <repo-url>
cd Naciri-etl-
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
playwright install chromium
```

### 2. Configure environment

```bash
cp .env.example .env
# Edit .env with your credentials
```

Required credentials:
- **Dashboard**: URL, username, password
- **GCP**: Service account key, project ID
- **Azure**: Tenant ID, client ID, client secret
- **SharePoint**: Site ID, Excel file item ID, worksheet/table names
- **LangSmith**: API key

### 3. Run

```bash
python main.py
```

### 4. Run tests

```bash
pytest tests/ -v
```

## Docker Deployment

```bash
# Build
docker build -t auxchamps-etl .

# Run
docker run --env-file .env auxchamps-etl

# Deploy to GCP Cloud Run
gcloud run deploy auxchamps-etl \
  --image gcr.io/PROJECT_ID/auxchamps-etl \
  --platform managed \
  --region europe-west1 \
  --no-allow-unauthenticated
```

## Pipeline Flow

1. **Extract**: Playwright logs into dashboard, handles pagination, captures full HTML + screenshot
2. **Transform**: Gemini 2.5 Flash extracts structured data from HTML + screenshot (multimodal)
3. **Validate**: Pydantic enforces strict schema — if validation fails, LangGraph loops back to Gemini with error context (max 3 retries)
4. **Completeness Check**: Extracted row count is verified against dashboard total
5. **Load**: Validated data is appended to SharePoint Excel via Microsoft Graph API

## Key Design Decisions

- **Decimal for prices**: Financial precision — never use float for money
- **Multimodal extraction**: HTML + screenshot — resilient to DOM changes
- **Self-healing retries**: LangGraph correction loop feeds validation errors back to the LLM
- **Extra fields catch-all**: New/unexpected dashboard columns are captured, not dropped
- **Workbook sessions**: Graph API sessions prevent file locking conflicts
