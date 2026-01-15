# Lyftr AI - Backend Assignment

A production-ready FastAPI service that ingests WhatsApp-like messages via a webhook, validates HMAC signatures, handles idempotency using SQLite, and provides analytics endpoints.


## Setup Used
- **IDE:** VS Code
- **Tech Stack:** Python 3.11, FastAPI, SQLAlchemy (Async), SQLite, Docker
- **AI Tools:** Used coding assistants (ChatGPT/Gemini) for boilerplate code generation (Pydantic models) and debugging Docker configuration.


## How to Run

### Prerequisites
- Docker & Docker Compose installed.

### Commands

1. **Start the application:**
   ```bash
   make up
   # OR
   docker compose up -d --build
   ```

The API will be available at http://localhost:8000.

2. **Check Logs:**
```bash
   make logs
```

3. **Stop the application:**
```bash
  make down
```
 

 ## Environment Variables

The service is configured entirely via environment variables:  
- DATABASE_URL: SQLite database connection string    
   Example: sqlite:////data/app.db  
- WEBHOOK_SECRET: Secret used to validate HMAC signatures (required)  
- LOG_LEVEL: Logging level (INFO or DEBUG)


## Health Checks

The service exposes standard Kubernetes-style health probes:

- GET /health/live  
  Returns 200 if the application process is running.

- GET /health/ready  
  Returns 200 only if the database is reachable and WEBHOOK_SECRET is set.
  Otherwise returns 503.


### Design Decisions

1. **HMAC Signature Verification**
- The signature is verified in the POST /webhook endpoint using hmac.compare_digest to prevent timing attacks.
Important: The signature is computed over the exact raw request body bytes before JSON parsing to ensure accuracy.
If the signature header is missing or invalid, the request is rejected with 401 Unauthorized before processing.

2. **Idempotency & Persistence**
- Idempotency is enforced at the Database level:
The message_id is defined as the PRIMARY KEY.
If a duplicate message arrives (same ID), the database throws an IntegrityError.
The application catches this error, logs it as a duplicate event, and returns 200 OK as required by the specification.

3. **Data Validation**
- Strict validation rules are applied using Pydantic:
Timestamps: Must be valid ISO-8601 strings (e.g., 2025-01-15T10:00:00Z).
Phone Numbers: Must follow E.164 format (start with + followed by digits).
Environment Variables: The application will fail to start if WEBHOOK_SECRET is missing.

4. **Pagination & Filtering**
- The /messages endpoint supports:
limit (max 100) & offset for pagination.
Filters: from (exact match), since (timestamp), and q (text search).

5. **Stats & Metrics**
- /stats: Uses efficient SQL aggregation (COUNT, COUNT DISTINCT) to compute:
  total messages, unique senders, top senders, and min/max timestamps.

- /metrics: Exposes Prometheus-style metrics, including:
  - http_requests_total{path, status}
  - webhook_requests_total{result}
  - request latency buckets (milliseconds)



### Project Structure
app/: Contains all application code.
   1. main.py: Entry point, routes, and middleware.  
   2. models.py: Pydantic schemas and validation logic.  
   3. storage.py: Database connection and SQLAlchemy models.  
   4. config.py: Environment variable management.  
   Dockerfile: Multi-stage build to keep the runtime image size small.  
   docker-compose.yml: Orchestrates the API service and persists data via Docker volumes.