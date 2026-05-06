# 🏗️ DrugTrace AWS Cloud Architecture

## Complete Migration Plan: Local → AWS

---

## 📋 Architecture Overview

```
┌─────────────────────────────────────────────────────────────────────────────────────────┐
│                          DrugTrace AWS Architecture                                      │
├─────────────────────────────────────────────────────────────────────────────────────────┤
│                                                                                          │
│  ┌──────────────────────────────────────────────────────────────────────────────────┐   │
│  │                         FRONTEND (CloudFront + S3)                                │   │
│  │    React 18 + TypeScript → S3 Static Hosting → CloudFront CDN                    │   │
│  └──────────────────────────────────────────────────────────────────────────────────┘   │
│                                          │                                               │
│                                          ▼                                               │
│  ┌──────────────────────────────────────────────────────────────────────────────────┐   │
│  │                      API GATEWAY (REST + WebSocket)                                │   │
│  │    • REST API for /query, /health, /history                                       │   │
│  │    • WebSocket API for SSE streaming                                              │   │
│  └──────────────────────────────────────────────────────────────────────────────────┘   │
│                                          │                                               │
│                                          ▼                                               │
│  ┌──────────────────────────────────────────────────────────────────────────────────┐   │
│  │                    AWS STEP FUNCTIONS (Pipeline Orchestrator)                      │   │
│  │                                                                                    │   │
│  │    ┌──────────┐    ┌──────────┐    ┌──────────────────────────┐                  │   │
│  │    │ Zeroth   │───▶│   KG     │───▶│  Parallel Branch:        │                  │   │
│  │    │ Lambda   │    │  Lambda  │    │  • Literature Lambda     │                  │   │
│  │    └──────────┘    └──────────┘    │  • Contradiction Lambda  │                  │   │
│  │                                     │  • Regulatory Lambda     │                  │   │
│  │                                     └────────────┬─────────────┘                  │   │
│  │                                                  ▼                                 │   │
│  │                              ┌──────────────────────────────────┐                 │   │
│  │                              │  Ranking (SageMaker Endpoint)    │                 │   │
│  │                              └──────────────┬───────────────────┘                 │   │
│  │                                             ▼                                      │   │
│  │                              ┌──────────────────────────────────┐                 │   │
│  │                              │  Hypothesis Lambda               │                 │   │
│  │                              └──────────────────────────────────┘                 │   │
│  └──────────────────────────────────────────────────────────────────────────────────┘   │
│                                          │                                               │
│         ┌────────────────────────────────┼────────────────────────────────┐              │
│         ▼                                ▼                                ▼              │
│  ┌──────────────┐            ┌──────────────────┐            ┌──────────────────┐       │
│  │   Neptune    │            │     Bedrock      │            │   OpenSearch     │       │
│  │  (Graph DB)  │            │  (Claude Opus)   │            │  (Literature)    │       │
│  │              │            │  + Guardrails    │            │                  │       │
│  └──────────────┘            └──────────────────┘            └──────────────────┘       │
│                                                                       ▲                  │
│                                                                       │                  │
│  ┌──────────────┐            ┌──────────────────┐            ┌──────────────────┐       │
│  │      S3      │            │   CloudTrail     │            │    SageMaker     │       │
│  │  (Data Lake) │────────────│  (Audit Logs)    │            │   (Scoring ML)   │       │
│  │              │            │                  │            │                  │       │
│  └──────────────┘            └──────────────────┘            └──────────────────┘       │
│                                                                                          │
└─────────────────────────────────────────────────────────────────────────────────────────┘
```

---

## 🗺️ Service Mapping: Local → AWS

| Local Component | AWS Service | Purpose |
|----------------|-------------|---------|
| Neo4j | **Amazon Neptune** | Graph database (Drug→Target→Gene→Disease) |
| NVIDIA NIM / Groq | **Amazon Bedrock** (Claude Opus 4.6) | LLM inference for all agents |
| FastAPI Backend | **AWS Lambda** + API Gateway | Serverless API |
| LangGraph Pipeline | **AWS Step Functions** | Agent orchestration & monitoring |
| Local filesystem (history) | **DynamoDB** | Query history storage |
| Research papers (local) | **Amazon S3** | Data lake for papers & synthetic data |
| PubMed search | **Amazon OpenSearch** | Full-text search over S3 data |
| Loguru logs | **AWS CloudTrail** | Audit trail & compliance |
| LLM responses (unvalidated) | **Bedrock Guardrails** | Hallucination prevention |
| Ranking formulas (Python) | **Amazon SageMaker** | ML-based scoring endpoint |
| React Frontend | **S3 + CloudFront** | Static hosting with CDN |
| Docker Compose | **AWS CDK / CloudFormation** | Infrastructure as Code |

---

## 🔧 Detailed Service Architecture

### 1. AWS Step Functions — Pipeline Orchestrator

**Replaces**: LangGraph workflow (`backend/pipeline/workflow.py`)

**Why Step Functions**:
- Visual workflow monitoring in AWS Console
- Built-in retry, error handling, and timeout management
- Parallel execution support (Literature + Contradiction + Regulatory)
- Execution history and audit trail
- Pay-per-state-transition pricing

**State Machine Definition**:

```json
{
  "Comment": "DrugTrace Multi-Agent Pipeline",
  "StartAt": "ZerothAgent",
  "States": {
    "ZerothAgent": {
      "Type": "Task",
      "Resource": "arn:aws:lambda:us-east-1:388895253273:function:drugtrace-zeroth",
      "TimeoutSeconds": 60,
      "Retry": [{"ErrorEquals": ["States.TaskFailed"], "MaxAttempts": 2}],
      "Next": "KGAgent"
    },
    "KGAgent": {
      "Type": "Task",
      "Resource": "arn:aws:lambda:us-east-1:388895253273:function:drugtrace-kg",
      "TimeoutSeconds": 120,
      "Next": "ParallelAgents"
    },
    "ParallelAgents": {
      "Type": "Parallel",
      "Branches": [
        {
          "StartAt": "LiteratureAgent",
          "States": {
            "LiteratureAgent": {
              "Type": "Task",
              "Resource": "arn:aws:lambda:us-east-1:388895253273:function:drugtrace-literature",
              "TimeoutSeconds": 90,
              "End": true
            }
          }
        },
        {
          "StartAt": "ContradictionAgent",
          "States": {
            "ContradictionAgent": {
              "Type": "Task",
              "Resource": "arn:aws:lambda:us-east-1:388895253273:function:drugtrace-contradiction",
              "TimeoutSeconds": 60,
              "End": true
            }
          }
        },
        {
          "StartAt": "RegulatoryAgent",
          "States": {
            "RegulatoryAgent": {
              "Type": "Task",
              "Resource": "arn:aws:lambda:us-east-1:388895253273:function:drugtrace-regulatory",
              "TimeoutSeconds": 60,
              "End": true
            }
          }
        }
      ],
      "Next": "RankingAgent"
    },
    "RankingAgent": {
      "Type": "Task",
      "Resource": "arn:aws:states:::sagemaker:invokeEndpoint",
      "Parameters": {
        "EndpointName": "drugtrace-ranking-endpoint",
        "Body.$": "$"
      },
      "TimeoutSeconds": 120,
      "Next": "HypothesisAgent"
    },
    "HypothesisAgent": {
      "Type": "Task",
      "Resource": "arn:aws:lambda:us-east-1:388895253273:function:drugtrace-hypothesis",
      "TimeoutSeconds": 90,
      "Next": "SaveResults"
    },
    "SaveResults": {
      "Type": "Task",
      "Resource": "arn:aws:lambda:us-east-1:388895253273:function:drugtrace-save-results",
      "End": true
    }
  }
}
```

---

### 2. Amazon S3 — Data Lake

**Replaces**: Local research papers, synthetic data, history files

**Bucket Structure**:

```
s3://drugtrace-data-lake/
├── research-papers/
│   ├── pubmed/
│   │   ├── alzheimer/
│   │   │   ├── PMID_12345678.json
│   │   │   └── PMID_87654321.json
│   │   └── parkinson/
│   ├── arxiv/
│   └── clinical-trials/
├── synthetic-data/
│   ├── drug-target-mappings.json
│   ├── gene-disease-associations.json
│   ├── pathway-data.json
│   └── chembl-compounds.json
├── knowledge-graph/
│   ├── nodes/
│   │   ├── drugs.csv
│   │   ├── targets.csv
│   │   ├── genes.csv
│   │   ├── diseases.csv
│   │   └── pathways.csv
│   └── edges/
│       ├── drug_targets.csv
│       ├── target_encoded_by.csv
│       ├── gene_associated_with.csv
│       └── drug_approved_for.csv
├── query-results/
│   └── {query_id}.json
└── model-artifacts/
    └── ranking-model/
        ├── model.tar.gz
        └── inference.py
```

---

### 3. Amazon OpenSearch — Literature Search

**Replaces**: Direct PubMed API calls + local search

**Why OpenSearch**:
- Full-text search over millions of research papers stored in S3
- Semantic search with vector embeddings (k-NN)
- Real-time indexing of new papers
- Faster than PubMed API (no rate limits)
- Custom relevance scoring

**Index Schema**:

```json
{
  "mappings": {
    "properties": {
      "pmid": { "type": "keyword" },
      "title": { "type": "text", "analyzer": "biomedical" },
      "abstract": { "type": "text", "analyzer": "biomedical" },
      "authors": { "type": "keyword" },
      "pubdate": { "type": "date" },
      "mesh_terms": { "type": "keyword" },
      "chemicals": { "type": "keyword" },
      "genes_mentioned": { "type": "keyword" },
      "drugs_mentioned": { "type": "keyword" },
      "diseases_mentioned": { "type": "keyword" },
      "doi": { "type": "keyword" },
      "journal": { "type": "keyword" },
      "embedding": { "type": "knn_vector", "dimension": 768 }
    }
  }
}
```

**Data Pipeline**: S3 → Lambda (parser) → OpenSearch

---

### 4. Amazon Neptune — Knowledge Graph

**Replaces**: Neo4j 5.15

**Why Neptune**:
- Fully managed, no operational overhead
- Supports openCypher (same query language as Neo4j)
- Multi-AZ high availability
- Automatic backups
- Scales to billions of edges

**Migration Strategy**:

Your existing Cypher queries work **directly** on Neptune with minimal changes:

```cypher
-- This exact query works on Neptune (openCypher)
MATCH (disease:Disease)
WHERE toLower(disease.name) CONTAINS toLower($disease_name)
WITH disease

MATCH (drug:Drug)-[:TARGETS]->(target:Target)
      -[:ENCODED_BY]->(gene:Gene)
      -[:ASSOCIATED_WITH]->(disease)

OPTIONAL MATCH (drug)-[af:APPROVED_FOR]->(disease)

RETURN DISTINCT
    drug.name AS drug_name,
    drug.chembl_id AS chembl_id,
    target.name AS target_name,
    gene.symbol AS gene_symbol,
    drug.max_phase AS max_phase,
    drug.molecule_type AS molecule_type,
    af IS NOT NULL AS approved_for_disease
ORDER BY drug.max_phase DESC
LIMIT 20
```

**Neptune Client** (replaces `neo4j_client.py`):

```python
from gremlin_python.driver import client as gremlin_client
# OR use openCypher via Neptune's Bolt-compatible endpoint
from neo4j import GraphDatabase  # Same driver works!

# Neptune supports Bolt protocol
driver = GraphDatabase.driver(
    "bolt://drugtrace-neptune.cluster-xxxxx.us-east-1.neptune.amazonaws.com:8182",
    auth=("", ""),  # IAM auth instead
)
```

---

### 5. AWS Lambda — FastAPI Backend

**Replaces**: FastAPI running in Docker

**Why Lambda**:
- Zero infrastructure management
- Auto-scales to thousands of concurrent requests
- Pay only for execution time
- 15-minute max timeout (sufficient for pipeline)

**Lambda Functions**:

| Function | Memory | Timeout | Purpose |
|----------|--------|---------|---------|
| `drugtrace-api` | 512 MB | 30s | API Gateway handler (health, history) |
| `drugtrace-zeroth` | 256 MB | 60s | Query normalization |
| `drugtrace-kg` | 512 MB | 120s | Neptune graph queries |
| `drugtrace-literature` | 256 MB | 90s | OpenSearch literature search |
| `drugtrace-contradiction` | 256 MB | 60s | Safety signal checking |
| `drugtrace-regulatory` | 256 MB | 60s | OpenFDA queries |
| `drugtrace-ranking` | 1024 MB | 120s | Scoring (or SageMaker) |
| `drugtrace-hypothesis` | 512 MB | 90s | Hypothesis generation |
| `drugtrace-save-results` | 256 MB | 30s | Save to DynamoDB + S3 |

**Lambda Handler** (using Mangum for FastAPI):

```python
from mangum import Mangum
from app.main import app

handler = Mangum(app, lifespan="off")
```

---

### 6. Amazon Bedrock — LLM (Claude Opus 4.6)

**Replaces**: NVIDIA NIM (LLaMA 3.1 70B) + Groq (LLaMA 3.3 70B)

**Why Bedrock + Claude Opus 4.6**:
- Best-in-class reasoning for biomedical tasks
- Native AWS integration (no API keys to manage)
- Built-in Guardrails for hallucination prevention
- No rate limit concerns (provisioned throughput available)
- HIPAA eligible

**Bedrock Client** (replaces `nvidia_client.py`):

```python
import boto3
import json

bedrock = boto3.client('bedrock-runtime', region_name='us-east-1')

async def invoke_with_prompt(system_prompt: str, user_prompt: str) -> str:
    response = bedrock.invoke_model(
        modelId="anthropic.claude-opus-4-6-20250514",
        body=json.dumps({
            "anthropic_version": "bedrock-2023-05-31",
            "max_tokens": 4096,
            "temperature": 0.2,
            "system": system_prompt,
            "messages": [
                {"role": "user", "content": user_prompt}
            ]
        })
    )
    result = json.loads(response['body'].read())
    return result['content'][0]['text']
```

---

### 7. Bedrock Guardrails — Hallucination Prevention

**Replaces**: Manual LLM output validation

**Why Guardrails**:
- Prevents hallucinated drug names, gene symbols, or disease associations
- Blocks harmful medical advice
- Enforces factual grounding
- Content filtering for safety

**Guardrail Configuration**:

```json
{
  "name": "DrugTraceGuardrail",
  "description": "Prevents hallucination in drug repurposing outputs",
  "contentPolicyConfig": {
    "filtersConfig": [
      {
        "type": "HATE",
        "inputStrength": "HIGH",
        "outputStrength": "HIGH"
      },
      {
        "type": "VIOLENCE",
        "inputStrength": "HIGH",
        "outputStrength": "HIGH"
      }
    ]
  },
  "topicPolicyConfig": {
    "topicsConfig": [
      {
        "name": "MedicalAdvice",
        "definition": "Direct medical advice or treatment recommendations to patients",
        "type": "DENY"
      }
    ]
  },
  "wordPolicyConfig": {
    "wordsConfig": [
      {"text": "guaranteed cure"},
      {"text": "100% effective"},
      {"text": "no side effects"}
    ]
  },
  "contextualGroundingPolicyConfig": {
    "filtersConfig": [
      {
        "type": "GROUNDING",
        "threshold": 0.7
      },
      {
        "type": "RELEVANCE",
        "threshold": 0.7
      }
    ]
  }
}
```

**Usage with Bedrock**:

```python
response = bedrock.invoke_model(
    modelId="anthropic.claude-opus-4-6-20250514",
    guardrailIdentifier="drugtrace-guardrail-id",
    guardrailVersion="1",
    body=json.dumps({...})
)
```

---

### 8. AWS CloudTrail — Audit Logging

**Replaces**: Loguru file-based logging

**Why CloudTrail**:
- Immutable audit trail
- Compliance (HIPAA, SOC2)
- Real-time alerting via EventBridge
- 90-day free event history
- Integration with CloudWatch for dashboards

**What Gets Logged**:
- Every API call (who, what, when, from where)
- Lambda invocations
- Bedrock model calls
- Neptune queries
- S3 data access
- Step Functions state transitions

**CloudTrail + CloudWatch Integration**:

```json
{
  "Trail": {
    "Name": "drugtrace-audit-trail",
    "S3BucketName": "drugtrace-audit-logs",
    "IsMultiRegionTrail": false,
    "EnableLogFileValidation": true,
    "CloudWatchLogsLogGroupArn": "arn:aws:logs:us-east-1:388895253273:log-group:drugtrace-audit",
    "EventSelectors": [
      {
        "ReadWriteType": "All",
        "IncludeManagementEvents": true,
        "DataResources": [
          {
            "Type": "AWS::S3::Object",
            "Values": ["arn:aws:s3:::drugtrace-data-lake/"]
          },
          {
            "Type": "AWS::Lambda::Function",
            "Values": ["arn:aws:lambda:us-east-1:388895253273:function:drugtrace-*"]
          }
        ]
      }
    ]
  }
}
```

---

### 9. Ranking: SageMaker vs Lambda — My Recommendation

#### **Option A: SageMaker Endpoint (Recommended for Production)**

**Why SageMaker is better for ranking**:

1. **ML Model Training**: You can train a proper ML model on historical drug repurposing outcomes
2. **Feature Engineering**: SageMaker Feature Store for drug/gene/disease features
3. **A/B Testing**: Built-in model variant testing
4. **Real-time Inference**: Sub-100ms latency for scoring
5. **Model Versioning**: Track scoring formula changes over time
6. **GPU Support**: If you want to use embeddings for similarity scoring

**SageMaker Scoring Model**:

```python
# training/ranking_model.py
import numpy as np
from sklearn.ensemble import GradientBoostingRegressor
import joblib

class DrugRankingModel:
    """
    ML-based ranking model that learns from:
    - Historical drug repurposing successes/failures
    - Gene-disease association strengths
    - Clinical trial outcomes
    - Literature citation patterns
    """
    
    def __init__(self):
        self.model = GradientBoostingRegressor(
            n_estimators=200,
            max_depth=6,
            learning_rate=0.1,
        )
    
    def extract_features(self, candidate: dict) -> np.array:
        """Extract features from a drug candidate."""
        return np.array([
            candidate.get("overlap_count", 0),
            candidate.get("max_phase", 0),
            len(candidate.get("all_genes", [])),
            len(candidate.get("all_targets", [])),
            candidate.get("literature_count", 0),
            1.0 if candidate.get("approved_for_disease") else 0.0,
            candidate.get("gene_disease_strength", 0),
            candidate.get("pathway_overlap_score", 0),
            # Source encoding
            1.0 if candidate.get("source") == "Neo4j" else 0.7,
            # Molecule type encoding
            {"Small molecule": 1.0, "Protein": 0.8, "Antibody": 0.9}.get(
                candidate.get("molecule_type", ""), 0.5
            ),
        ])
    
    def predict(self, candidates: list) -> list:
        """Score all candidates."""
        features = np.array([self.extract_features(c) for c in candidates])
        scores = self.model.predict(features)
        return scores.tolist()
```

**SageMaker Endpoint Deployment**:

```python
import sagemaker
from sagemaker.sklearn import SKLearnModel

model = SKLearnModel(
    model_data="s3://drugtrace-data-lake/model-artifacts/ranking-model/model.tar.gz",
    role="arn:aws:iam::388895253273:role/SageMakerExecutionRole",
    framework_version="1.2-1",
    entry_point="inference.py",
)

predictor = model.deploy(
    instance_type="ml.m5.large",
    initial_instance_count=1,
    endpoint_name="drugtrace-ranking-endpoint",
)
```

#### **Option B: Lambda with Current Formulas (Simpler, Good for MVP)**

Keep the existing mathematical formulas in a Lambda function. This is simpler and works well if you don't have training data yet.

#### **My Recommendation**:

> **Start with Lambda (current formulas) → Migrate to SageMaker when you have training data.**
>
> The current weighted scoring formula is solid for an MVP. Once you collect real-world feedback (which drugs actually got validated), train a SageMaker model that learns from outcomes. This gives you:
> - Immediate deployment with Lambda
> - Future ML-powered scoring with SageMaker
> - A/B testing between formula-based and ML-based scoring

---

## 💰 Cost Estimation (Monthly)

| Service | Configuration | Est. Cost |
|---------|--------------|-----------|
| **Lambda** | 8 functions, ~10K invocations/month | $5-15 |
| **Step Functions** | ~10K executions/month | $2-5 |
| **Neptune** | db.r5.large (single instance) | $280-350 |
| **Bedrock** (Claude Opus) | ~50K input + 20K output tokens/query × 1K queries | $150-300 |
| **OpenSearch** | t3.small.search (1 node) | $35-50 |
| **S3** | 50 GB storage + requests | $2-5 |
| **DynamoDB** | On-demand, ~10K reads/writes | $2-5 |
| **CloudFront** | 10 GB transfer | $1-2 |
| **CloudTrail** | Management events (free tier) | $0 |
| **Guardrails** | Included with Bedrock calls | $0 |
| **SageMaker** | ml.m5.large endpoint (if used) | $100-150 |
| **API Gateway** | 10K requests/month | $3-5 |
| **Total** | | **$580-890/month** |

**Cost Optimization Tips**:
- Use Neptune Serverless (pay-per-query) instead of provisioned
- Use Bedrock on-demand (no provisioned throughput initially)
- Skip SageMaker initially, use Lambda for ranking
- Use OpenSearch Serverless for auto-scaling

---

## 🚀 Migration Phases

### Phase 1: Foundation (Week 1-2)
- [ ] Set up VPC, subnets, security groups
- [ ] Deploy S3 buckets with data
- [ ] Set up Neptune cluster + load graph data
- [ ] Configure Bedrock access + Guardrails
- [ ] Deploy CloudTrail

### Phase 2: Core Pipeline (Week 3-4)
- [ ] Create Lambda functions for each agent
- [ ] Build Step Functions state machine
- [ ] Replace Neo4j client with Neptune client
- [ ] Replace NVIDIA/Groq with Bedrock client
- [ ] Set up DynamoDB for history

### Phase 3: Data & Search (Week 5-6)
- [ ] Upload research papers to S3
- [ ] Set up OpenSearch cluster
- [ ] Build S3 → OpenSearch indexing pipeline
- [ ] Replace PubMed API with OpenSearch queries
- [ ] Load synthetic data into S3

### Phase 4: Frontend & API (Week 7-8)
- [ ] Deploy frontend to S3 + CloudFront
- [ ] Set up API Gateway
- [ ] Configure WebSocket for streaming
- [ ] Set up custom domain + SSL

### Phase 5: ML & Optimization (Week 9-10)
- [ ] Deploy SageMaker ranking endpoint
- [ ] A/B test formula vs ML scoring
- [ ] Set up CloudWatch dashboards
- [ ] Performance optimization
- [ ] Load testing

---

## 📁 Project Structure (AWS)

```
aws/
├── ARCHITECTURE.md              ← This file
├── cdk/                         ← Infrastructure as Code
│   ├── app.py
│   ├── stacks/
│   │   ├── network_stack.py
│   │   ├── neptune_stack.py
│   │   ├── lambda_stack.py
│   │   ├── stepfunctions_stack.py
│   │   ├── opensearch_stack.py
│   │   ├── frontend_stack.py
│   │   └── monitoring_stack.py
│   └── requirements.txt
├── lambda/                      ← Lambda function code
│   ├── zeroth/
│   ├── kg/
│   ├── literature/
│   ├── contradiction/
│   ├── regulatory/
│   ├── ranking/
│   ├── hypothesis/
│   └── api/
├── sagemaker/                   ← ML model code
│   ├── training/
│   └── inference/
├── opensearch/                  ← Index schemas
│   └── mappings/
├── stepfunctions/               ← State machine definitions
│   └── pipeline.asl.json
└── scripts/                     ← Migration scripts
    ├── migrate_neo4j_to_neptune.py
    ├── upload_papers_to_s3.py
    └── index_opensearch.py
```
