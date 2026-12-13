# PulseOps AI

PulseOps AI is an operational analytics, monitoring, and feedback-processing backend system designed around containerized infrastructure, relational persistence, and vector search. The platform separates core API request handling from stateful storage layers so application instances can be built, updated, and orchestrated cleanly via Docker.

---

## System Architecture

At a high level, the system follows a multi-service containerized architecture:

* **Application / API Layer (`api` / `pulseops_api`):** Built from the project `Dockerfile` using Python and FastAPI, configured with runtime environment variables (`.env` plus internal service host overrides `POSTGRES_HOST` and `QDRANT_HOST`), while mounting `./models` and `./data` for local model artifacts and datasets.
* **Relational Storage Layer (`postgres` / `pulseops_postgres`):** Runs `postgres:16-alpine` with persistent volume storage (`pgdata`) and a health check (`pg_isready`) that gates API startup until the database is ready.
* **Vector Storage Layer (`qdrant` / `qdrant/qdrant:latest`):** Runs `pulseops_qdrant` with persistent storage (`qdrant_storage`) and TCP readiness verification before dependent services start.

---

## Architecture Diagram

```text
+-------------------------------------------------------------------+
|                        Host / Client Layer                        |
|        Client / Dashboard / HTTP Requests  <--->  API Endpoint    |
+---------------------------------+---------------------------------+
                                  |
                                  v
+-------------------------------------------------------------------+
|                     Docker Compose Network                        |
|                                                                   |
|  +-------------------------------------------------------------+  |
|  |                    api (pulseops_api)                       |  |
|  |  - Built via Dockerfile (Python / FastAPI / Uvicorn)        |  |
|  |  - Loads .env + service host env vars                       |  |
|  |  - Mounts: ./models -> /app/models , ./data -> /app/data    |  |
|  |  - Waits for postgres & qdrant healthchecks                 |  |
|  +--------------+-------------------------------+--------------+  |
|                 |                               |                 |
|     POSTGRES_HOST=postgres              QDRANT_HOST=qdrant      |
|                 |                               |                 |
|                 v                               v                 |
|  +-----------------------------+  +-----------------------------+  |
|  |   postgres                  |  |   qdrant                    |  |
|  |   (pulseops_postgres)       |  |   (pulseops_qdrant)         |  |
|  |   Image: postgres:16-alpine |  |   Image: qdrant/qdrant      |  |
|  |   Volume: pgdata            |  |   Volume: qdrant_storage    |  |
|  +-----------------------------+  +-----------------------------+  |
+-------------------------------------------------------------------+
```

---

## Databases & Storage

The project splits persistence responsibilities across two dedicated database engines and two named Docker volumes:

| Component | Engine / Image | Role in Architecture | Persistence | Startup Gating |
| :--- | :--- | :--- | :--- | :--- |
| **Relational DB** | `postgres:16-alpine` (`pulseops_postgres`) | Stores structured operational records, entities, and application state | `pgdata` volume (`/var/lib/postgresql/data`) | `pg_isready` healthcheck |
| **Vector DB** | `qdrant/qdrant:latest` (`pulseops_qdrant`) | Stores embeddings and supports vector similarity queries | `qdrant_storage` volume (`/qdrant/storage`) | TCP readiness healthcheck |
| **Models & Data** | Host bind mounts | Provides local model files and project datasets to the API container | `./models` -> `/app/models`, `./data` -> `/app/data` | Mounted at container start |

---

## Docker & Runtime Topology

* **Orchestration:** Managed via `docker-compose.yml`, defining `postgres`, `qdrant`, and `api` as interconnected services on a shared Compose network.
* **Dependency Ordering:** The `api` service uses `depends_on` with `condition: service_healthy` for both `postgres` and `qdrant`, preventing race conditions during cold starts.
* **Environment Injection:** Reads base configuration from `.env` and injects internal service DNS names (`POSTGRES_HOST: postgres` and `QDRANT_HOST: qdrant`) so the API resolves database hosts inside the container network.

---

## Tech Stack & Libraries

The runtime stack spans containerization, database engines, web/API serving, and AI/data processing components:

* **Containerization & Orchestration:** Docker, Docker Compose, multi-service healthchecks, and named volumes (`pgdata`, `qdrant_storage`).
* **Databases & Storage:** PostgreSQL (`postgres:16-alpine`) for relational data and Qdrant (`qdrant/qdrant:latest`) for vector storage and similarity search, plus bind-mounted artifacts in `./models` and `./data`.
* **Backend & API Framework:** Python, FastAPI, and Uvicorn inside the `api` container (built via `Dockerfile`).
* **Project Dependencies:** Managed via `requirements.txt` / `pyproject.toml`, covering database connectivity, vector search client integration, and AI/data processing modules under `src/`.

---

## Project Structure

```text
pulseops-ai/
├── docker-compose.yml   # Multi-service definition (postgres, qdrant, api) and volumes
├── Dockerfile           # Container build recipe for the API service
├── .env                 # Local environment configuration (not committed with secrets)
├── src/                 # Core application source code and service modules
├── models/              # Model artifacts mounted to /app/models
└── data/                # Datasets and working files mounted to /app/data
```

---

## Step-by-Step Setup (Windows & Linux)

The `docker compose` commands below work identically on both Windows (PowerShell / Command Prompt / WSL2) and Linux. Make sure Docker is installed and running, and ensure case-sensitive folder names (`models`, `data`, `src`) match on Linux.

### 1. Prepare Environment Configuration
Make sure a `.env` file exists in the project root with your required environment variables (any omitted variable falls back to the defaults defined in `docker-compose.yml`). If you keep a template file such as `.env.example`, copy it to `.env` before starting the stack:

* **Linux / macOS / Git Bash:**
  ```bash
  cp .env.example .env
  ```
* **Windows (PowerShell):**
  ```powershell
  Copy-Item .env.example .env
  ```

### 2. Build Images and Start All Services
Build the `api` image and start `postgres`, `qdrant`, and `api` in dependency order:

```bash
docker compose up -d --build
```

### 3. Verify Running Containers and Health Status
Check that `pulseops_postgres`, `pulseops_qdrant`, and `pulseops_api` are running and healthy:

```bash
docker compose ps
```

### 4. Inspect Service Logs
View live logs from the `api` service (or replace `api` with `postgres` or `qdrant`) to confirm startup and troubleshoot issues:

```bash
docker compose logs -f api
```

### 5. Stop Services
Stop the running containers while preserving persistent volumes (`pgdata` and `qdrant_storage`):

```bash
docker compose down
```