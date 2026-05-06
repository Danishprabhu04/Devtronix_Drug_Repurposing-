# 🧬 DrugTrace AWS — Cloud Deployment

> AI-powered drug repurposing platform deployed on AWS. Reads research papers from S3, analyzes them with Bedrock Claude Sonnet 4.6, scores drug candidates using a weighted formula, and serves results via a serverless API.

---

## 📋 Table of Contents

- [Live URLs](#live-urls)
- [Architecture](#architecture)
- [AWS Services Used](#aws-services-used)
- [Pipeline Flow](#pipeline-flow)
- [Scoring Formula](#scoring-formula)
- [API Endpoints](#api-endpoints)
- [Directory Structure](#directory-structure)
- [Deployment Guide](#deployment-guide)
- [Running Tests](#running-tests)
- [Configuration](#configuration)
- [Troubleshooting](#troubleshooting)

---

## 🌐 Live URLs

| Service | URL |
|---------|-----|
| **Frontend (Amplify)** | https://main.dw0ievksu6in3.amplifyapp.com |
| **Backend API (HTTP API)** | https://1tgv0a4qfd.execute-api.us-east-1.amazonaws.com |
| **Health Check** | https://1tgv0a4qfd.execute-api.us-east-1.amazonaws.com/health |
| **Query History** | https://1tgv0a4qfd.execute-api.us-east-1.amazonaws.com/query/history |

---

## 🏗️ Architecture

```
┌─────────────────────────────────────────────────────────────────────────┐
│                     DrugTrace AWS Architecture                           │
├─────────────────────────────────────────────────────────────────────────┤
│                                                                          │
│  ┌──────────────────────────────────────────────────────────────────┐   │
│  │           Frontend (AWS Amplify)                                  │   │
│  │           React 18 + TypeScript + TailwindCSS                     │   │
│  │           https://main.dw0ievksu6in3.amplifyapp.com               │   │
│  └──────────────────────────┬───────────────────────────────────────┘   │
│                              │                                           │
│                              ▼                                           │
│  ┌──────────────────────────────────────────────────────────────────┐   │
│  │           API Gateway (HTTP API v2)                               │   │
│  │           CORS enabled, routes to Lambda                          │   │
│  │           https://1tgv0a4qfd.execute-api.us-east-1.amazonaws.com  │   │
│  └──────────────────────────┬───────────────────────────────────────┘   │
│                              │                                           │
│                              ▼                                           │
│  ┌──────────────────────────────────────────────────────────────────┐   │
│  │           Lambda (drugtrace-pipeline)                             │   │
│  │           Python 3.12 | 2048 MB | 300s timeout                    │   │
│  │                                                                    │   │
│  │  ┌─────────┐  ┌───────────┐  ┌────────┐  ┌─────────┐            │   │
│  │  │ KG Init │→│ Literature │→│ Safety │→│ Ranking │            │   │
│  │  │(Bedrock)│  │ (S3+Bedrock)│  │(Bedrock)│  │(Formula)│            │   │
│  │  └─────────┘  └───────────┘  └────────┘  └─────────┘            │   │
│  └──────────────────────────┬───────────────────────────────────────┘   │
│                              │                                           │
│         ┌────────────────────┼────────────────────┐                     │
│         ▼                    ▼                    ▼                     │
│  ┌──────────────┐   ┌──────────────┐   ┌──────────────┐               │
│  │   Amazon S3  │   │   Bedrock    │   │  DynamoDB    │               │
│  │              │   │  Claude 4.6  │   │  (History)   │               │
│  │ alzheimer-*  │   │              │   │              │               │
│  │ parkinson-*  │   │  LLM Engine  │   │ drugtrace-   │               │
│  │ (PDFs)       │   │              │   │ sessions     │               │
│  └──────────────┘   └──────────────┘   └──────────────┘               │
│                                                                          │
│  ┌──────────────┐   ┌──────────────┐   ┌──────────────┐               │
│  │ ElastiCache  │   │Step Functions│   │  CloudTrail  │               │
│  │   (Redis)    │   │ (Orchestrate)│   │   (Audit)    │               │
│  │ Agent Memory │   │              │   │              │               │
│  └──────────────┘   └──────────────┘   └──────────────┘               │
│                                                                          │
└─────────────────────────────────────────────────────────────────────────┘
```

---

## ☁️ AWS Services Used

| Service | Resource | Purpose | Status |
|---------|----------|---------|--------|
| **Amplify** | `dw0ievksu6in3` | Frontend hosting (React SPA) | ✅ Active |
| **API Gateway v2** | `1tgv0a4qfd` | HTTP API with CORS | ✅ Active |
| **Lambda** | `drugtrace-pipeline` | Full pipeline execution | ✅ Active |
| **Bedrock** | Claude Sonnet 4.6 | LLM for PDF analysis, safety, regulatory | ✅ Active |
| **S3** | `alzheimer-388895253273` | Alzheimer research PDFs (3 papers) | ✅ Active |
| **S3** | `parkinson-388895253273` | Parkinson research PDFs (1 paper) | ✅ Active |
| **DynamoDB** | `drugtrace-sessions` | Persistent query history | ✅ Active |
| **ElastiCache** | `drugtrace-cache` | Redis for agent temp memory | ✅ Provisioned |
| **Step Functions** | `DrugTrace-Pipeline-V2` | Pipeline orchestration/monitoring | ✅ Created |
| **CloudTrail** | Account-level | Audit logging (auto-enabled) | ✅ Active |
| **IAM** | `DrugTraceLambdaRole` | Lambda execution permissions | ✅ Configured |
| **VPC** | `vpc-0e5e1c29426a7f378` | Network isolation | ✅ Available |

---

## 🔄 Pipeline Flow

The pipeline runs as a single Lambda function with 4 sequential agents:

```
User Query: "Alzheimer Disease"
         │
         ▼
┌─────────────────────────────────────────────────────────────┐
│ AGENT 1: KG Init                                            │
│ • Identifies matching S3 bucket (alzheimer-388895253273)    │
│ • Lists available PDF research papers                       │
│ Time: ~1s                                                   │
└─────────────────────────┬───────────────────────────────────┘
                          │
                          ▼
┌─────────────────────────────────────────────────────────────┐
│ AGENT 2: Literature (S3 + Bedrock)                          │
│ • Downloads PDFs from S3 bucket                             │
│ • Sends each PDF to Bedrock Claude Sonnet 4.6               │
│ • Extracts drug candidates: name, mechanism, target, gene   │
│ • De-duplicates across papers                               │
│ Time: ~60s (2 PDFs)                                         │
└─────────────────────────┬───────────────────────────────────┘
                          │
                          ▼
┌─────────────────────────────────────────────────────────────┐
│ AGENT 3: Safety + Regulatory (Bedrock)                      │
│ • Sends all drug names to Bedrock in single call            │
│ • Gets: risk level, safety score, phase, approval status    │
│ • Identifies contraindications and warnings                 │
│ Time: ~10s                                                  │
└─────────────────────────┬───────────────────────────────────┘
                          │
                          ▼
┌─────────────────────────────────────────────────────────────┐
│ AGENT 4: Ranking (Mathematical Formula)                     │
│ • Computes Evidence, Safety, Provenance, Clinical scores    │
│ • Applies weighted formula for final score                  │
│ • Ranks candidates by score                                 │
│ • Builds knowledge graph visualization data                 │
│ Time: <1s                                                   │
└─────────────────────────┬───────────────────────────────────┘
                          │
                          ▼
┌─────────────────────────────────────────────────────────────┐
│ OUTPUT                                                      │
│ • Saves to DynamoDB (persistent history)                    │
│ • Returns JSON with ranked candidates + graph data          │
│ • Total time: 40-90s depending on disease                   │
└─────────────────────────────────────────────────────────────┘
```

---

## 📊 Scoring Formula

```
Final Score = (0.35 × Evidence) + (0.25 × Safety) + (0.20 × Provenance) + (0.20 × Clinical)
```

### Evidence Score (35% weight)
```
overlap_factor = log₂(overlap_count + 1) / log₂(20)
diversity_bonus = min(0.1 × (num_genes + num_targets - 2), 0.2)
evidence = min(0.35 + overlap_factor × 0.4 + diversity_bonus + 0.1, 0.98)
```

### Safety Score (25% weight)
```
high risk    → 0.25
medium risk  → 0.60
low/unknown  → 0.85
```

### Provenance Score (20% weight)
```
provenance = 0.75 + 0.20 × min(overlap_count / total_candidates, 1.0)
```

### Clinical Score (20% weight)
```
phase_score = min(0.15 + phase × 0.2125, 0.85)
phase_bonus = 0.05 if phase ≥ 3
gene_bonus  = min(0.03 × (num_genes - 1), 0.1)
clinical    = min(phase_score + phase_bonus + gene_bonus, 0.95)
```

### Confidence Tiers
| Score | Tier |
|-------|------|
| ≥ 0.72 | High |
| ≥ 0.55 | Moderate |
| < 0.55 | Low |

---

## 🔌 API Endpoints

### `GET /health`
Returns service health status.

**Response:**
```json
{
  "status": "ok",
  "version": "2.0.0-aws",
  "services": {"lambda": "healthy", "bedrock": "healthy", "s3": "healthy"}
}
```

### `POST /query`
Runs the full drug repurposing pipeline.

**Request:**
```json
{"disease": "Alzheimer Disease"}
```

**Response:** Full `QueryResponse` object with `ranked_candidates`, `safety_summary`, `graph_data`, etc.

### `POST /query/stream`
Same as `/query` but returns SSE-formatted events for real-time progress.

**Response (text/event-stream):**
```
data: {"type": "agent_complete", "agent_id": "zeroth", ...}
data: {"type": "agent_complete", "agent_id": "kg", ...}
...
data: {"type": "complete", "result": {...}}
```

### `GET /query/history`
Returns list of past queries from DynamoDB.

**Response:**
```json
[
  {
    "query_id": "NRX-2026-0506-abc123",
    "disease": "Alzheimer Disease",
    "timestamp": "2026-05-06T16:54:14",
    "total_candidates": 15,
    "high_confidence": 3,
    "processing_time_seconds": 75.1,
    "top_drug": "Aducanumab",
    "top_score": 0.5767
  }
]
```

### `GET /query/history/{query_id}`
Returns full results for a specific past query.

---

## 📁 Directory Structure

```
aws/
├── README.md                          ← This file
├── ARCHITECTURE.md                    ← V1 architecture (reference)
├── ARCHITECTURE_V2.md                 ← V2 architecture with ElastiCache
├── deploy.sh                          ← Deployment automation script
│
├── lambda_v3/                         ← PRODUCTION Lambda code
│   └── handler.py                     ← Complete pipeline handler
│                                         • S3 PDF reading
│                                         • Bedrock LLM invocation
│                                         • Scoring formula
│                                         • API routing (all endpoints)
│                                         • DynamoDB history persistence
│
├── lambda/                            ← V2 Lambda modules (reference)
│   ├── bedrock_client.py              ← Bedrock Claude client
│   ├── elasticache_client.py          ← Redis session management
│   ├── kg_agent_v2.py                 ← KG Agent (Init + Finalize)
│   ├── literature_agent_v2.py         ← Literature Agent (6 sources)
│   ├── neptune_client.py              ← Neptune graph client
│   └── opensearch_client.py           ← OpenSearch full-text search
│
├── sagemaker/                         ← ML Ranking Model
│   ├── ranking_model.py               ← Scoring model (formula + ML hybrid)
│   ├── deploy_endpoint.py             ← SageMaker endpoint deployment
│   └── invoke_ranking.py              ← Client to invoke SageMaker
│
├── stepfunctions/                     ← Pipeline Orchestration
│   ├── pipeline.asl.json              ← V1 state machine definition
│   └── pipeline_v2.asl.json           ← V2 state machine (KG orchestrated)
│
├── cdk/                               ← Infrastructure as Code
│   ├── app.py                         ← CDK application entry point
│   └── requirements.txt               ← CDK dependencies
│
└── scripts/                           ← Migration & Utility Scripts
    └── migrate_neo4j_to_neptune.py    ← Neo4j → Neptune data migration
```

---

## 🚀 Deployment Guide

### Prerequisites

- AWS CLI configured with valid credentials
- Python 3.12+
- Node.js 20+ (for frontend build)
- Access to AWS account `388895253273`

### Step 1: Set Credentials

```bash
# Update .aws_credentials in project root with fresh session token
export $(grep -v '^#' .aws_credentials | xargs)
aws sts get-caller-identity  # Verify
```

### Step 2: Deploy Lambda

```bash
# Package
mkdir -p /tmp/deploy && cp aws/lambda_v3/handler.py /tmp/deploy/
cd /tmp/deploy && zip -r /tmp/lambda.zip .

# Deploy
aws lambda update-function-code \
  --function-name drugtrace-pipeline \
  --zip-file fileb:///tmp/lambda.zip \
  --region us-east-1
```

### Step 3: Deploy Frontend

```bash
# Build with API URL
cd frontend
VITE_API_URL=https://1tgv0a4qfd.execute-api.us-east-1.amazonaws.com \
  ./node_modules/.bin/vite build --outDir dist_aws

# Package
cd dist_aws && zip -r /tmp/frontend.zip .

# Deploy to Amplify
DEPLOY=$(aws amplify create-deployment --app-id dw0ievksu6in3 --branch-name main --region us-east-1)
JOB_ID=$(echo $DEPLOY | python3 -c "import sys,json; print(json.load(sys.stdin)['jobId'])")
URL=$(echo $DEPLOY | python3 -c "import sys,json; print(json.load(sys.stdin)['zipUploadUrl'])")
curl -T /tmp/frontend.zip "$URL"
aws amplify start-deployment --app-id dw0ievksu6in3 --branch-name main --job-id $JOB_ID --region us-east-1
```

### Step 4: Pre-load History

```bash
# Run pipeline for each disease to populate DynamoDB history
echo '{"disease":"Alzheimer Disease"}' > /tmp/p.json
aws lambda invoke --function-name drugtrace-pipeline \
  --cli-binary-format raw-in-base64-out \
  --payload file:///tmp/p.json \
  --cli-read-timeout 300 \
  --region us-east-1 /tmp/result.json

echo '{"disease":"Parkinson Disease"}' > /tmp/p.json
aws lambda invoke --function-name drugtrace-pipeline \
  --cli-binary-format raw-in-base64-out \
  --payload file:///tmp/p.json \
  --cli-read-timeout 300 \
  --region us-east-1 /tmp/result.json
```

---

## 🧪 Running Tests

### Test Health Endpoint
```bash
curl -s https://1tgv0a4qfd.execute-api.us-east-1.amazonaws.com/health
```

### Test History
```bash
curl -s https://1tgv0a4qfd.execute-api.us-east-1.amazonaws.com/query/history
```

### Test Full Pipeline (Direct Lambda Invoke)
```bash
echo '{"disease":"Alzheimer Disease"}' > /tmp/test.json
aws lambda invoke --function-name drugtrace-pipeline \
  --cli-binary-format raw-in-base64-out \
  --payload file:///tmp/test.json \
  --cli-read-timeout 300 \
  --region us-east-1 /tmp/output.json

# View results
python3 -c "
import json
with open('/tmp/output.json') as f: d=json.load(f)
body = json.loads(d.get('body','{}')) if 'body' in d else d
rc = body.get('ranked_candidates',[])
print(f'Candidates: {len(rc)}')
for c in rc[:5]:
    print(f'  #{c[\"rank\"]} {c[\"drug_name\"]} — {c[\"final_score\"]:.4f} ({c[\"confidence\"]})')
"
```

### Test via API Gateway
```bash
curl -s -X POST https://1tgv0a4qfd.execute-api.us-east-1.amazonaws.com/query \
  -H "Content-Type: application/json" \
  -d '{"disease":"Alzheimer Disease"}' \
  --max-time 120
```

### Verify S3 Data
```bash
aws s3 ls s3://alzheimer-388895253273/
aws s3 ls s3://parkinson-388895253273/
```

### Verify DynamoDB History
```bash
aws dynamodb scan --table-name drugtrace-sessions \
  --projection-expression "query_id,disease,total_candidates,top_drug" \
  --region us-east-1
```

---

## ⚙️ Configuration

### Lambda Environment Variables

| Variable | Value | Purpose |
|----------|-------|---------|
| `DEPLOY_REGION` | `us-east-1` | AWS region |
| `SELF_FUNCTION_NAME` | `drugtrace-pipeline` | For async self-invoke |
| `ELASTICACHE_ENDPOINT` | `drugtrace-cache.olcn9k.0001.use1.cache.amazonaws.com` | Redis endpoint |
| `ELASTICACHE_PORT` | `6379` | Redis port |

### Lambda Configuration

| Setting | Value |
|---------|-------|
| Runtime | Python 3.12 |
| Memory | 2048 MB |
| Timeout | 300 seconds |
| Layer | `drugtrace-deps:1` (loguru, redis, httpx, boto3) |

### S3 Bucket Structure

```
alzheimer-388895253273/
├── Monteiro_et_al_2023_AD_pathophysiology_biomarkers_disease_modifying_drugs.pdf
├── Safiri_et_al_2024_AD_comprehensive_review_epidemiology_risk_factors_diagnosis_management.pdf
└── Signal_Transduction_2024_AD_review.pdf

parkinson-388895253273/
└── Etiopathogenesis.pdf
```

### Adding New Diseases

To add support for a new disease:

1. Create an S3 bucket: `{disease}-388895253273`
2. Upload research PDFs to the bucket
3. Add the bucket to `DISEASE_BUCKETS` in `handler.py`:
   ```python
   DISEASE_BUCKETS = {
       "alzheimer": "alzheimer-388895253273",
       "parkinson": "parkinson-388895253273",
       "diabetes": "diabetes-388895253273",  # NEW
   }
   ```
4. Redeploy Lambda

---

## 🔒 Security

- **No external API calls** — all data from S3 + Bedrock
- **IAM roles** — Lambda uses `DrugTraceLambdaRole` with least-privilege
- **CORS** — configured to allow `*` (restrict in production)
- **No secrets in code** — all credentials via IAM roles
- **CloudTrail** — all API calls audited automatically
- **DynamoDB encryption** — at-rest encryption enabled by default

---

## 💰 Cost Estimate (Monthly)

| Service | Usage | Est. Cost |
|---------|-------|-----------|
| Lambda | ~100 invocations × 90s × 2GB | $2-5 |
| Bedrock (Claude Sonnet 4.6) | ~300 calls × 5K tokens | $15-30 |
| S3 | 15 MB storage + requests | $0.01 |
| DynamoDB | On-demand, ~200 reads/writes | $0.50 |
| API Gateway | ~500 requests | $0.50 |
| Amplify | Static hosting | $0 (free tier) |
| ElastiCache | cache.t3.micro | $12/month |
| **Total** | | **~$30-50/month** |

---

## 🐛 Troubleshooting

### "504 Gateway Timeout" from frontend
API Gateway HTTP API has a 30s timeout. The pipeline takes 40-90s. Solutions:
- Use direct Lambda invoke for pre-caching results
- Frontend polls `/query/history` for completed results
- Consider switching to Lambda Function URL (no timeout limit)

### "ExpiredToken" error
AWS session tokens expire after 1-12 hours. Refresh credentials:
```bash
# Get new credentials from AWS Console
# Update .aws_credentials file
export $(grep -v '^#' .aws_credentials | xargs)
```

### Lambda "Module not found" error
Ensure the Lambda Layer is attached:
```bash
aws lambda update-function-configuration \
  --function-name drugtrace-pipeline \
  --layers arn:aws:lambda:us-east-1:388895253273:layer:drugtrace-deps:1 \
  --region us-east-1
```

### Frontend shows empty history
Run the pipeline via direct invoke to populate DynamoDB:
```bash
echo '{"disease":"Alzheimer Disease"}' > /tmp/p.json
aws lambda invoke --function-name drugtrace-pipeline \
  --cli-binary-format raw-in-base64-out \
  --payload file:///tmp/p.json \
  --cli-read-timeout 300 /tmp/out.json
```

### "Cannot read properties of undefined (reading 'length')"
The Lambda response is missing required array fields. Ensure `handler.py` includes:
- `supporting_sources` (array)
- `safety_flags_detail` (array)
- `contraindicated_conditions` (array)
- `symptom_overlap` (array)
- `all_genes` (array)
- `all_targets` (array)

---

## 📊 Performance Benchmarks

| Disease | Papers | Candidates | Time | Top Drug |
|---------|--------|-----------|------|----------|
| Alzheimer Disease | 2 | 15 | 75s | Aducanumab |
| Alzheimer's disease | 2 | 15 | 72s | Aducanumab |
| Parkinson Disease | 1 | 8 | 40s | Levodopa |

### Breakdown by Agent

| Agent | Time | % of Total |
|-------|------|-----------|
| KG Init (S3 list) | ~1s | 1% |
| Literature (PDF → Bedrock) | ~60s | 80% |
| Safety + Regulatory (Bedrock) | ~10s | 13% |
| Ranking (formula) | <1s | 1% |
| DynamoDB save | ~1s | 1% |

---

## 🔮 Future Enhancements

- [ ] **Neptune** — Replace in-memory graph with Amazon Neptune for persistent KG
- [ ] **OpenSearch** — Index PDFs for faster full-text search
- [ ] **SageMaker** — Deploy ML ranking model for learned scoring
- [ ] **Bedrock Guardrails** — Add hallucination prevention
- [ ] **Lambda Function URL** — Remove API Gateway timeout limit
- [ ] **Provisioned Concurrency** — Eliminate cold starts
- [ ] **CloudFront** — CDN for frontend + API caching
- [ ] **Cognito** — User authentication
- [ ] **EventBridge** — Scheduled pipeline runs for new papers

---

## 👥 Team

- **Account ID:** 388895253273
- **Region:** us-east-1
- **Role:** WSParticipantRole (assumed-role)

---

## 📚 Related Documentation

- [Architecture V1](./ARCHITECTURE.md) — Original multi-Lambda design
- [Architecture V2](./ARCHITECTURE_V2.md) — KG Agent orchestrated with ElastiCache
- [SageMaker Model](./sagemaker/ranking_model.py) — ML scoring model code
- [Step Functions](./stepfunctions/pipeline_v2.asl.json) — State machine definition
- [Migration Script](./scripts/migrate_neo4j_to_neptune.py) — Neo4j → Neptune

---

*Last updated: May 6, 2026*
