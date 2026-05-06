# 🏗️ DrugTrace AWS Architecture V2 — Revised Pipeline

## New Agent Flow

The pipeline is restructured with the **KG Agent as the persistent orchestrator** that stays running throughout, and the **Literature Agent as the primary data gatherer** from all open sources.

---

## 📊 Revised Pipeline Flow

```
┌─────────────────────────────────────────────────────────────────────────────────┐
│                    DrugTrace V2 — Revised Agent Pipeline                         │
├─────────────────────────────────────────────────────────────────────────────────┤
│                                                                                  │
│  ┌────────────────────────────────────────────────────────────────────────────┐ │
│  │                    KG AGENT (Persistent Orchestrator)                       │ │
│  │                    Stays running • Holds buffer • Generates final output    │ │
│  │                    Uses ElastiCache (Redis) for temp memory                 │ │
│  └────────┬───────────────────────────────────────────────────────────────────┘ │
│           │                                                                      │
│           │ 1. Sends disease query                                               │
│           ▼                                                                      │
│  ┌────────────────────────────────────────────────────────────────────────────┐ │
│  │              LITERATURE AGENT (Primary Data Gatherer)                       │ │
│  │                                                                             │ │
│  │  Searches ALL open data sources:                                            │ │
│  │    • PubMed (research papers)                                               │ │
│  │    • DisGeNET (gene-disease associations)                                   │ │
│  │    • OpenFDA (drug labels, safety)                                          │ │
│  │    • ChEMBL (drug compounds, targets)                                       │ │
│  │    • OpenSearch (indexed S3 papers)                                         │ │
│  │                                                                             │ │
│  │  Output: Comprehensive drug-disease evidence package                        │ │
│  └────────┬───────────────────────────────────────────────────────────────────┘ │
│           │                                                                      │
│           │ 2. Literature output feeds into 3 parallel agents                    │
│           ▼                                                                      │
│  ┌────────────────────────────────────────────────────────────────────────────┐ │
│  │                     PARALLEL SCORING AGENTS                                 │ │
│  │                                                                             │ │
│  │  ┌──────────────────┐  ┌──────────────────┐  ┌──────────────────┐         │ │
│  │  │  HYPOTHESIS      │  │  CONTRADICTION   │  │  REGULATORY      │         │ │
│  │  │  AGENT           │  │  AGENT           │  │  AGENT           │         │ │
│  │  │                  │  │                  │  │                  │         │ │
│  │  │ • Mechanistic    │  │ • Safety signals │  │ • FDA approval   │         │ │
│  │  │   hypotheses     │  │ • Black-box warn │  │   status         │         │ │
│  │  │ • Pathway        │  │ • Drug-drug      │  │ • Clinical trial │         │ │
│  │  │   analysis       │  │   interactions   │  │   phase          │         │ │
│  │  │ • Plausibility   │  │ • Contraindicate │  │ • Indications    │         │ │
│  │  │   scoring        │  │   conditions     │  │ • Label data     │         │ │
│  │  └────────┬─────────┘  └────────┬─────────┘  └────────┬─────────┘         │ │
│  │           │                      │                      │                   │ │
│  └───────────┼──────────────────────┼──────────────────────┼───────────────────┘ │
│              │                      │                      │                     │
│              └──────────────────────┼──────────────────────┘                     │
│                                     │                                            │
│                                     ▼                                            │
│  ┌────────────────────────────────────────────────────────────────────────────┐ │
│  │              RANKING AGENT (SageMaker Endpoint)                             │ │
│  │                                                                             │ │
│  │  Inputs: Hypothesis scores + Contradiction flags + Regulatory data          │ │
│  │  Formula: Final = 0.35×Evidence + 0.25×Safety + 0.20×Provenance + 0.20×Clin│ │
│  │  Output: Ranked candidates with confidence tiers                            │ │
│  └────────┬───────────────────────────────────────────────────────────────────┘ │
│           │                                                                      │
│           │ 3. All scored results sent back to KG Agent                          │
│           ▼                                                                      │
│  ┌────────────────────────────────────────────────────────────────────────────┐ │
│  │              KG AGENT (Final Output Generation)                             │ │
│  │                                                                             │ │
│  │  • Receives all agent outputs from ElastiCache buffer                       │ │
│  │  • Generates comprehensive user-friendly report                             │ │
│  │  • Builds knowledge graph visualization data                                │ │
│  │  • Produces enhanced NeoRx output format                                    │ │
│  │  • Saves to DynamoDB + S3                                                   │ │
│  └────────────────────────────────────────────────────────────────────────────┘ │
│                                                                                  │
│  ┌────────────────────────────────────────────────────────────────────────────┐ │
│  │              ELASTICACHE (Redis) — Agent Temp Memory                        │ │
│  │                                                                             │ │
│  │  Key Pattern:                                                               │ │
│  │    session:{query_id}:kg_state      → KG Agent running state                │ │
│  │    session:{query_id}:literature    → Literature agent output               │ │
│  │    session:{query_id}:hypothesis   → Hypothesis agent output                │ │
│  │    session:{query_id}:contradiction → Contradiction agent output            │ │
│  │    session:{query_id}:regulatory   → Regulatory agent output                │ │
│  │    session:{query_id}:ranking      → Final ranked results                   │ │
│  │    session:{query_id}:final        → Complete output for user               │ │
│  │                                                                             │ │
│  │  TTL: 1 hour (auto-cleanup)                                                 │ │
│  └────────────────────────────────────────────────────────────────────────────┘ │
│                                                                                  │
└─────────────────────────────────────────────────────────────────────────────────┘
```

---

## 🔄 Step Functions State Machine (V2)

```
┌──────────────┐
│  KG Agent    │ ← Starts, initializes ElastiCache session
│  (Init)      │
└──────┬───────┘
       │
       ▼
┌──────────────┐
│  Literature  │ ← Gathers ALL data (PubMed, DisGeNET, OpenFDA, ChEMBL)
│  Agent       │
└──────┬───────┘
       │
       ▼
┌──────────────────────────────────────────────┐
│           PARALLEL BRANCH                     │
│                                               │
│  ┌────────────┐ ┌────────────┐ ┌──────────┐ │
│  │ Hypothesis │ │Contradiction│ │Regulatory│ │
│  │   Agent    │ │   Agent    │ │  Agent   │ │
│  └─────┬──────┘ └─────┬──────┘ └────┬─────┘ │
│        │               │              │       │
└────────┼───────────────┼──────────────┼───────┘
         │               │              │
         └───────────────┼──────────────┘
                         │
                         ▼
              ┌──────────────────┐
              │  Ranking Agent   │ ← SageMaker scores all 3 outputs
              │  (SageMaker)     │
              └────────┬─────────┘
                       │
                       ▼
              ┌──────────────────┐
              │  KG Agent        │ ← Reads all from ElastiCache, generates final output
              │  (Finalize)      │
              └──────────────────┘
```

---

## 🧠 ElastiCache (Redis) — Agent Temp Memory

### Why ElastiCache

- **Shared state** between Lambda invocations (agents can read each other's output)
- **Sub-millisecond latency** for read/write
- **TTL-based cleanup** (sessions expire after 1 hour)
- **KG Agent persistence** — stays "running" by reading/writing to Redis between invocations

### Redis Key Schema

```
session:{query_id}:state          → "initializing" | "literature" | "scoring" | "finalizing" | "complete"
session:{query_id}:disease        → normalized disease name
session:{query_id}:kg_buffer      → KG Agent's accumulated knowledge (JSON)
session:{query_id}:literature     → Literature Agent full output (JSON)
session:{query_id}:hypothesis     → Hypothesis Agent output (JSON)
session:{query_id}:contradiction  → Contradiction Agent output (JSON)
session:{query_id}:regulatory     → Regulatory Agent output (JSON)
session:{query_id}:ranking        → SageMaker ranked results (JSON)
session:{query_id}:final_output   → Complete user-facing output (JSON)
session:{query_id}:progress       → Real-time progress events (List)
```

### TTL Policy

```
All keys: TTL = 3600 seconds (1 hour)
After final output generated: TTL = 86400 seconds (24 hours) for caching
```

---

## 📋 Detailed Agent Specifications (V2)

### 1. KG Agent (Persistent Orchestrator)

**Role**: Central coordinator that stays "alive" via ElastiCache

**Phase 1 — Initialization**:
- Receives user query
- Normalizes disease (UMLS/MeSH) using Bedrock
- Stores initial state in ElastiCache
- Triggers Literature Agent

**Phase 2 — Finalization** (after all agents complete):
- Reads ALL agent outputs from ElastiCache
- Queries Neptune for graph visualization data
- Generates comprehensive user-friendly report using Bedrock
- Produces enhanced NeoRx output format
- Saves to DynamoDB + S3

**Buffer Contents** (stored in ElastiCache):
```json
{
  "query_id": "NRX-2026-0506-001",
  "disease": "Alzheimer Disease",
  "umls_cui": "C0002395",
  "mesh_term": "Alzheimer Disease",
  "pipeline_state": "finalizing",
  "agents_completed": ["literature", "hypothesis", "contradiction", "regulatory", "ranking"],
  "timestamp_start": "2026-05-06T10:00:00Z",
  "timestamp_end": "2026-05-06T10:01:23Z"
}
```

---

### 2. Literature Agent (Primary Data Gatherer)

**Role**: Searches ALL open data sources for drug-disease evidence

**Data Sources**:

| Source | What It Gets | API/Method |
|--------|-------------|------------|
| **PubMed** | Research papers, clinical studies | NCBI E-utilities |
| **DisGeNET** | Gene-disease associations, drug-gene links | DisGeNET REST API |
| **OpenFDA** | Drug labels, adverse events, recalls | OpenFDA API |
| **ChEMBL** | Drug compounds, targets, bioactivity | ChEMBL REST API |
| **OpenSearch** | Indexed papers from S3 data lake | OpenSearch query |
| **Neptune** | Existing KG relationships | openCypher query |

**Output Format** (stored in ElastiCache):
```json
{
  "disease": "Alzheimer Disease",
  "candidates": [
    {
      "drug_name": "Aspirin",
      "chembl_id": "CHEMBL25",
      "sources": ["PubMed", "ChEMBL", "Neptune"],
      "targets": ["Amyloid-beta precursor protein"],
      "genes": ["APP", "COX1"],
      "max_phase": 4,
      "molecule_type": "Small molecule",
      "literature": [
        {"pmid": "12345678", "title": "Aspirin and AD risk", "year": 2022}
      ],
      "gene_disease_associations": [
        {"gene": "APP", "score": 0.85, "source": "DisGeNET"}
      ],
      "fda_data": {
        "approved": true,
        "indications": ["Pain", "Inflammation"],
        "warnings": []
      }
    }
  ],
  "total_candidates": 15,
  "sources_queried": ["PubMed", "DisGeNET", "OpenFDA", "ChEMBL", "OpenSearch", "Neptune"]
}
```

---

### 3. Hypothesis Agent

**Input**: Literature Agent output (from ElastiCache)

**Role**: Generate mechanistic hypotheses for each drug-disease pair

**Output**:
```json
{
  "hypotheses": [
    {
      "drug": "Aspirin",
      "primary_mechanism": "COX-1 inhibition reduces neuroinflammation...",
      "supporting_pathways": ["Amyloid-beta clearance", "Inflammatory response"],
      "testable_predictions": ["Measure CSF amyloid levels post-treatment"],
      "plausibility_score": 78
    }
  ]
}
```

---

### 4. Contradiction Agent

**Input**: Literature Agent output (from ElastiCache)

**Role**: Check safety signals, contraindications, adverse events

**Output**:
```json
{
  "safety_analysis": [
    {
      "drug": "Aspirin",
      "risk_level": "low",
      "black_box_warnings": [],
      "contraindications": ["Active GI bleeding"],
      "drug_interactions": ["Warfarin"],
      "safety_score": 0.88
    }
  ]
}
```

---

### 5. Regulatory Agent

**Input**: Literature Agent output (from ElastiCache)

**Role**: Check FDA approval status, clinical trial phases, regulatory history

**Output**:
```json
{
  "regulatory_data": [
    {
      "drug": "Aspirin",
      "fda_approved": true,
      "approved_indications": ["Pain", "Fever", "Cardiovascular prevention"],
      "clinical_phase_for_target": 2,
      "nct_trials": ["NCT00123456"],
      "regulatory_score": 0.85
    }
  ]
}
```

---

### 6. Ranking Agent (SageMaker)

**Input**: All three parallel agent outputs

**Role**: Compute final weighted scores

**Formula**:
```
Final = (0.35 × Evidence) + (0.25 × Safety) + (0.20 × Provenance) + (0.20 × Clinical)
```

**Output**: Ranked candidates with full score breakdown

---

## 🔧 Step Functions Definition (V2)

```json
{
  "Comment": "DrugTrace V2 — KG Agent Orchestrated Pipeline",
  "StartAt": "KGAgent_Init",
  "States": {
    "KGAgent_Init": {
      "Type": "Task",
      "Resource": "arn:aws:lambda:us-east-1:388895253273:function:drugtrace-kg-init",
      "Comment": "KG Agent initializes session, normalizes query, stores in ElastiCache",
      "TimeoutSeconds": 60,
      "ResultPath": "$.kg_init",
      "Next": "LiteratureAgent"
    },

    "LiteratureAgent": {
      "Type": "Task",
      "Resource": "arn:aws:lambda:us-east-1:388895253273:function:drugtrace-literature-v2",
      "Comment": "Gathers ALL data from PubMed, DisGeNET, OpenFDA, ChEMBL, OpenSearch, Neptune",
      "TimeoutSeconds": 180,
      "ResultPath": "$.literature",
      "Next": "ParallelScoring"
    },

    "ParallelScoring": {
      "Type": "Parallel",
      "Comment": "Hypothesis + Contradiction + Regulatory run in parallel on literature output",
      "Branches": [
        {
          "StartAt": "HypothesisAgent",
          "States": {
            "HypothesisAgent": {
              "Type": "Task",
              "Resource": "arn:aws:lambda:us-east-1:388895253273:function:drugtrace-hypothesis-v2",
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
              "Resource": "arn:aws:lambda:us-east-1:388895253273:function:drugtrace-contradiction-v2",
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
              "Resource": "arn:aws:lambda:us-east-1:388895253273:function:drugtrace-regulatory-v2",
              "TimeoutSeconds": 60,
              "End": true
            }
          }
        }
      ],
      "ResultPath": "$.parallel_results",
      "Next": "RankingAgent"
    },

    "RankingAgent": {
      "Type": "Task",
      "Resource": "arn:aws:lambda:us-east-1:388895253273:function:drugtrace-ranking-v2",
      "Comment": "SageMaker endpoint scores and ranks all candidates",
      "TimeoutSeconds": 120,
      "ResultPath": "$.ranking",
      "Next": "KGAgent_Finalize"
    },

    "KGAgent_Finalize": {
      "Type": "Task",
      "Resource": "arn:aws:lambda:us-east-1:388895253273:function:drugtrace-kg-finalize",
      "Comment": "KG Agent reads all from ElastiCache, generates comprehensive output",
      "TimeoutSeconds": 120,
      "ResultPath": "$.final_output",
      "Next": "PipelineSuccess"
    },

    "PipelineSuccess": {
      "Type": "Succeed"
    }
  }
}
```

---

## 🗄️ ElastiCache Client

