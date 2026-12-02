# CSV Medallion Data Pipeline

A local learning project that accepts CSV uploads through a FastAPI endpoint, stores the source files in Azurite Blob Storage, and processes them into bronze, silver, and gold layers. The ingestion script writes both files to Blob Storage and column-shaped JSON documents to Azure Cosmos DB for NoSQL.

## Contents

- [Architecture](#architecture)
- [Technologies](#technologies)
- [Project structure](#project-structure)
- [Prerequisites](#prerequisites)
- [Setup](#setup)
- [Run the services](#run-the-services)
- [Upload and ingest a CSV](#upload-and-ingest-a-csv)
- [Data layers](#data-layers)
- [Cosmos DB document model](#cosmos-db-document-model)
- [Configuration](#configuration)
- [API reference](#api-reference)
- [Troubleshooting](#troubleshooting)
- [Security notes](#security-notes)
- [Docker note](#docker-note)

## Architecture

```mermaid
flowchart LR
    U[User / Swagger UI] -->|POST /upload| API[FastAPI app2.py]
    API -->|Original CSV| BZ[(Azurite Blob Storage<br/>bronze/)]
    BZ --> ING[Azure/ingest_csv.py]
    ING -->|Cleaned CSV| BS[(Blob Storage<br/>silver/)]
    ING -->|Column profile JSON| BG[(Blob Storage<br/>gold/)]
    ING -->|Raw row documents| CB[(Cosmos DB<br/>bronze container)]
    ING -->|Clean typed row documents| CS[(Cosmos DB<br/>silver container)]
    ING -->|Date/product aggregates| CG[(Cosmos DB<br/>gold container)]
```

Uploading and ingestion are separate steps. The API uploads the original file to the bronze Blob Storage prefix. Running the ingestion command reads bronze files and produces the silver and gold outputs in Blob Storage and Cosmos DB.

## Technologies

- **Python** — API and ingestion code.
- **FastAPI** — CSV upload endpoint and interactive API documentation.
- **Azurite** — local Azure Blob Storage emulator.
- **Azure Cosmos DB for NoSQL** — local document database for the three medallion layers.
- **Azure Python SDKs** — Blob Storage and Cosmos DB clients.

## Project structure

```text
.
├── app2.py                  # Upload API, token endpoint, and demo authentication
├── requirements.txt         # Python dependencies
├── Azure/
│   ├── __init__.py
│   ├── azurite_crud.py      # Small standalone Blob Storage CRUD example
│   ├── blob_storage.py      # Shared Azurite connection and container helper
│   ├── cosmos_crud.py       # Small standalone Cosmos DB CRUD example
│   ├── cosmos_layers.py     # Cosmos database, containers, and layer documents
│   └── ingest_csv.py        # Reads bronze CSV and writes silver/gold outputs
├── app.py                   # Separate Day 1 FastAPI example used by Docker
├── Dockerfile
├── compose.yaml
└── frontend/                # Separate Day 1 sample frontend
```

## Prerequisites

1. Python 3.11 or newer.
2. Visual Studio Code or another editor (optional).
3. Azurite installed and running. Its Blob service must be reachable at the configured endpoint, which defaults to `127.0.0.1:10000`.
4. Azure Cosmos DB Emulator running locally. The Cosmos code defaults to `http://localhost:8081` and the emulator's standard local development key.
5. A UTF-8 encoded `.csv` file with a header row.

The VS Code **Azurite** and **Azure Storage** extensions are optional. Azurite must be running, but you can upload and process data from the API and command line without the Storage extension.

## Setup

Run these commands from the project root (`day1_lab`).

### Windows PowerShell

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

If PowerShell activation is restricted, call the environment's Python directly:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### Git Bash

```bash
python -m venv .venv
source .venv/Scripts/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

## Run the services

Start **Azurite Blob Storage** and the **Cosmos DB Emulator**. Keep both running while using the project. If you use VS Code's Azurite extension, start its Blob service from the Command Palette or the Azure view.

In a terminal at the project root, start the CSV API:

```bash
python -m uvicorn app2:app --reload
```

Open the interactive API documentation at [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs).

## Upload and ingest a CSV

### 1. Get a bearer token

In `/docs`, expand **POST `/token`**, select **Try it out**, and submit the demo credentials:

```json
{
  "username": "admin",
  "password": "admin123"
}
```

Copy only the `access_token` value from the response. Select **Authorize**, paste the token into the HTTP bearer field, and authorize. If the field expects the scheme explicitly, enter `Bearer ` followed by the token.

### 2. Upload the CSV

Expand **POST `/upload`**, select **Try it out**, choose a `.csv` file, and execute the request. The endpoint accepts files up to 50 MiB and requires a UTF-8 CSV with a non-empty header row.

A successful response resembles:

```json
{
  "message": "CSV uploaded",
  "container": "day2-demo",
  "bronze_blob": "bronze/<generated-id>_dataset.csv"
}
```

The `bronze_blob` value identifies the original file in Azurite.

### 3. Run ingestion

Leave the API terminal running. Open another terminal at the project root and run:

```bash
python -m Azure.ingest_csv
```

The command processes every CSV under `bronze/`. To process just one uploaded file, pass its exact blob name from the API response:

```bash
python -m Azure.ingest_csv "bronze/<generated-id>_dataset.csv"
```

On completion, the command prints the Blob Storage output names and the numbers of Cosmos DB items written for each layer. The Cosmos writes use deterministic IDs and upserts, so processing the same bronze blob again updates its documents instead of adding duplicate documents for that same source.

## Data layers

### Bronze

- **Blob Storage:** `day2-demo/bronze/<generated-id>_<filename>.csv`
- **Cosmos DB:** `day2_lab` database, `bronze` container.
- Holds the uploaded source CSV and one Cosmos item for each parsed source row. CSV values remain strings in bronze documents.

### Silver

- **Blob Storage:** `day2-demo/silver/<generated-id>_<filename>.csv`
- **Cosmos DB:** `day2_lab` database, `silver` container.
- Trims whitespace from headers and values, makes blank or duplicate headers unique, and skips completely blank data rows.
- Cosmos silver documents convert numeric and boolean values to JSON number and boolean types. Empty cells become `null`.

### Gold

- **Blob Storage:** `day2-demo/gold/<generated-id>_<filename>_profile.json`
- **Cosmos DB:** `day2_lab` database, `gold` container.
- The Blob JSON is a dataset profile: row and column counts, distinct and non-empty counts, top values, and numeric min/max/sum/mean where available.
- Cosmos gold documents aggregate numeric columns by `Date` and `Product_ID`. The current implementation requires headers spelled exactly `Date` and `Product_ID`; it writes each matching date/product group with a row count and numeric sums and means.
- If those two headers are missing, the Blob profile is still created, but the current Cosmos gold aggregation produces no documents.

## Cosmos DB document model

The ingestion script creates the `day2_lab` database and the `bronze`, `silver`, and `gold` containers when they do not exist. Each layer container uses `/category` as its partition key.

Bronze and silver items contain metadata plus one property per CSV column. For example:

```json
{
  "id": "<source-hash>-0000001",
  "category": "silver",
  "dataset": "<generated-id>_demand_forecasting_data",
  "source_blob": "bronze/<generated-id>_demand_forecasting_data.csv",
  "source_row": 1,
  "Date": "2023-01-01",
  "Product_ID": "P002",
  "Base_Sales": 65,
  "Public_Holiday": false,
  "Demand": 60570
}
```

Gold items have `Date`, `Product_ID`, `row_count`, and numeric properties such as `Demand_sum` and `Demand_mean`. Each row/group is a JSON document; Cosmos DB does not store CSV files inside the containers.

To view the items, open the local Cosmos DB Data Explorer, select database **day2_lab**, expand the **bronze**, **silver**, or **gold** container, and open **Items**. In VS Code Storage Explorer, expand Azurite → Blob Containers → **day2-demo** to view the Blob Storage files. These emulator objects do not appear in the normal VS Code workspace file list unless downloaded.

Example Cosmos SQL queries for the Data Explorer:

```sql
SELECT TOP 10 * FROM c WHERE c.category = "silver"
```

```sql
SELECT TOP 10 * FROM c WHERE c.category = "gold"
```

## Configuration

The Blob Storage and Cosmos clients read these environment variables. Defaults are intended for local development only.

| Variable | Default | Purpose |
| --- | --- | --- |
| `AZURE_STORAGE_CONNECTION_STRING` | Azurite development connection string in `Azure/blob_storage.py` | Blob Storage account and endpoint |
| `AZURE_STORAGE_CONTAINER` | `day2-demo` | Blob container name |
| `COSMOS_ENDPOINT` | `http://localhost:8081` | Cosmos DB Emulator endpoint |
| `COSMOS_KEY` | Standard local emulator key in `Azure/cosmos_layers.py` and `Azure/cosmos_crud.py` | Cosmos DB credential |
| `COSMOS_DATABASE` | `day2_lab` | Cosmos DB database name |

Example PowerShell overrides for an alternate local endpoint/container:

```powershell
$env:AZURE_STORAGE_CONTAINER = "day2-demo"
$env:COSMOS_ENDPOINT = "http://localhost:8081"
$env:COSMOS_DATABASE = "day2_lab"
```

Set `AZURE_STORAGE_CONNECTION_STRING` or `COSMOS_KEY` only when using a different account. Do not commit real account credentials or `.env` files.

## API reference

| Method | Path | Purpose | Authentication |
| --- | --- | --- | --- |
| `POST` | `/token` | Issues a one-hour demo bearer token | Username/password JSON body |
| `GET` | `/protected` | Demonstrates a protected route | Bearer token |
| `POST` | `/upload` | Validates and uploads a CSV to Blob Storage bronze | Bearer token |

The `/upload` route does not run the ingestion pipeline. Run `Azure.ingest_csv` separately after upload.

## Troubleshooting

### `403 Forbidden` on `/upload`

The request is missing the bearer token. Request a new token from `/token`, then use **Authorize** on the docs page before calling `/upload`. Tokens expire after one hour.

### Blob Storage connection refused

Confirm Azurite's Blob service is running on the endpoint in `AZURE_STORAGE_CONNECTION_STRING`. The default endpoint is `127.0.0.1:10000`.

### Cosmos connection or authorization error

Confirm the Cosmos DB Emulator is running, and check `COSMOS_ENDPOINT`, `COSMOS_KEY`, and `COSMOS_DATABASE`. The defaults point to a local emulator, not an Azure-hosted Cosmos account.

### No silver or gold items appear

Uploading only creates the bronze Blob. Run the ingestion command and wait for its `Ingested ... Cosmos bronze/silver/gold items: ...` output. Then refresh the relevant Cosmos database/container view.

### Output blobs do not appear in the workspace

Blob and Cosmos data are stored in the local emulators, not as files under the project directory. Use the relevant Storage Explorer or Cosmos Data Explorer. Download a blob if you need a local file copy.

## Security notes

- The `/token` endpoint currently uses the demo credentials `admin` / `admin123`, and the JWT signing secret is hard-coded in `app2.py`. This is educational sample authentication, not production identity management.
- The default Azurite and Cosmos emulator credentials are local development credentials. Do not use them for production services.
- Before making the repository public, replace demo passwords and secrets with environment-based configuration. For a deployed Azure service, use Microsoft Entra ID, managed identities, and least-privilege access instead of sharing account keys with users.
- This project currently has no application-level role-based access control. Any valid token can call `/upload`.

## Docker note

The existing `Dockerfile` and `compose.yaml` are for the separate Day 1 sample: Docker starts `app.py` and the frontend. The CSV upload pipeline is in `app2.py` and currently runs locally with Uvicorn. The Compose setup does not start Azurite or Cosmos DB and does not expose the medallion upload route.
