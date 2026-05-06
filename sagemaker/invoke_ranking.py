#!/usr/bin/env python3
"""
Invoke DrugTrace SageMaker Ranking Endpoint
=============================================
Client code to call the deployed SageMaker endpoint from Lambda or locally.

This is what the Step Functions RankingAgent state calls.
"""

import os
import json
import boto3
from typing import List, Dict, Any

ENDPOINT_NAME = os.getenv("SAGEMAKER_ENDPOINT", "drugtrace-ranking-endpoint")
REGION = os.getenv("AWS_DEFAULT_REGION", "us-east-1")


async def invoke_sagemaker_ranking(
    candidates: List[Dict[str, Any]],
    contradiction_flags: str = "",
    disease: str = "",
) -> Dict[str, Any]:
    """
    Invoke the SageMaker ranking endpoint.
    
    This is the function called by the ranking Lambda in Step Functions.
    
    Args:
        candidates: List of drug candidates from KG agent
        contradiction_flags: Safety data from contradiction agent
        disease: Target disease name
    
    Returns:
        Ranked candidates with scores
    """
    import asyncio
    
    runtime = boto3.client("sagemaker-runtime", region_name=REGION)
    
    payload = {
        "candidates": candidates,
        "contradiction_flags": contradiction_flags,
        "disease": disease,
    }
    
    # Invoke endpoint (run in thread since boto3 is sync)
    response = await asyncio.to_thread(
        runtime.invoke_endpoint,
        EndpointName=ENDPOINT_NAME,
        ContentType="application/json",
        Body=json.dumps(payload),
    )
    
    result = json.loads(response["Body"].read())
    return result


def invoke_sagemaker_ranking_sync(
    candidates: List[Dict[str, Any]],
    contradiction_flags: str = "",
    disease: str = "",
) -> Dict[str, Any]:
    """Synchronous version for Lambda handler."""
    runtime = boto3.client("sagemaker-runtime", region_name=REGION)
    
    payload = {
        "candidates": candidates,
        "contradiction_flags": contradiction_flags,
        "disease": disease,
    }
    
    response = runtime.invoke_endpoint(
        EndpointName=ENDPOINT_NAME,
        ContentType="application/json",
        Body=json.dumps(payload),
    )
    
    return json.loads(response["Body"].read())


# ═══════════════════════════════════════════════════════════════════════════
# LAMBDA HANDLER — Ranking Agent (calls SageMaker)
# ═══════════════════════════════════════════════════════════════════════════

def lambda_handler(event, context):
    """
    Lambda handler for the Ranking Agent in Step Functions.
    
    Receives state from parallel agents, calls SageMaker endpoint,
    returns ranked results.
    
    Input (from Step Functions):
    {
        "zeroth_result": {...},
        "kg_result": {...},
        "parallel_results": [
            {...literature...},
            {...contradiction...},
            {...regulatory...}
        ]
    }
    """
    # Extract data from Step Functions state
    kg_result = event.get("kg_result", {})
    parallel_results = event.get("parallel_results", [{}, {}, {}])
    
    # Parse candidates from KG result
    candidates = []
    kg_evidence = kg_result.get("kg_evidence", "")
    if isinstance(kg_evidence, str):
        try:
            kg_data = json.loads(kg_evidence)
            candidates = kg_data.get("candidates", [])
        except json.JSONDecodeError:
            pass
    elif isinstance(kg_evidence, dict):
        candidates = kg_evidence.get("candidates", [])
    
    # Extract contradiction flags
    contradiction_flags = ""
    if len(parallel_results) > 1:
        contradiction_flags = parallel_results[1].get("contradiction_flags", "")
    
    # Extract disease name
    disease = event.get("zeroth_result", {}).get("structured_query", "")
    if isinstance(disease, str):
        try:
            sq = json.loads(disease)
            disease = sq.get("normalized_name", disease)
        except:
            pass
    
    if not candidates:
        return {
            "statusCode": 200,
            "ranked_candidates": [],
            "total": 0,
            "message": "No candidates to rank",
        }
    
    # Call SageMaker endpoint
    result = invoke_sagemaker_ranking_sync(
        candidates=candidates,
        contradiction_flags=contradiction_flags,
        disease=disease,
    )
    
    return {
        "statusCode": 200,
        **result,
    }


# ═══════════════════════════════════════════════════════════════════════════
# LOCAL TEST
# ═══════════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    """Test locally without SageMaker (uses formula model directly)."""
    from ranking_model import DrugRankingModel
    
    model = DrugRankingModel()
    
    test_candidates = [
        {
            "drug_name": "Aspirin",
            "chembl_id": "CHEMBL25",
            "overlap_count": 5,
            "max_phase": 4,
            "all_genes": ["APP", "COX1"],
            "all_targets": ["Amyloid-beta precursor protein", "COX-1"],
            "literature_count": 12,
            "approved_for_disease": True,
            "gene_disease_strength": 0.75,
            "pathway_overlap_score": 0.6,
            "source": "Neptune",
            "molecule_type": "Small molecule",
            "safety_flags_detail": [],
        },
        {
            "drug_name": "Metformin",
            "chembl_id": "CHEMBL99",
            "overlap_count": 3,
            "max_phase": 4,
            "all_genes": ["PPARG"],
            "all_targets": ["PPAR-gamma"],
            "literature_count": 5,
            "approved_for_disease": False,
            "gene_disease_strength": 0.55,
            "pathway_overlap_score": 0.4,
            "source": "Neptune",
            "molecule_type": "Small molecule",
            "safety_flags_detail": [],
        },
        {
            "drug_name": "Imatinib",
            "chembl_id": "CHEMBL1909221",
            "overlap_count": 2,
            "max_phase": 4,
            "all_genes": ["ERBB2"],
            "all_targets": ["BCR-ABL"],
            "literature_count": 2,
            "approved_for_disease": False,
            "gene_disease_strength": 0.45,
            "pathway_overlap_score": 0.3,
            "source": "Neptune",
            "molecule_type": "Small molecule",
            "safety_flags_detail": [{"type": "warning", "description": "Hepatotoxicity risk"}],
        },
    ]
    
    print("=" * 80)
    print("DrugTrace SageMaker Ranking — Local Test")
    print("=" * 80)
    
    ranked = model.rank_candidates(test_candidates, contradiction_flags="")
    
    print(f"\nScoring Method: {ranked[0].get('scoring_method', 'formula')}")
    print(f"Formula: Final = (0.35 × Evidence) + (0.25 × Safety) + (0.20 × Provenance) + (0.20 × Clinical)")
    print(f"\n{'Rank':<5} {'Drug':<15} {'Final':<8} {'Evidence':<10} {'Safety':<8} {'Provenance':<12} {'Clinical':<10} {'Confidence'}")
    print("-" * 90)
    
    for c in ranked:
        print(f"#{c['rank']:<4} {c['drug_name']:<15} {c['final_score']:<8.4f} "
              f"{c['evidence_score']:<10.4f} {c['safety_score']:<8.4f} "
              f"{c['provenance_score']:<12.4f} {c['clinical_score']:<10.4f} {c['confidence']}")
    
    print("\n✅ Local test complete!")
