"""
KG Agent V2 — Persistent Orchestrator
=======================================
The KG Agent is the central coordinator that:
1. INIT: Normalizes query, creates ElastiCache session, triggers pipeline
2. FINALIZE: Reads all agent outputs from ElastiCache, generates comprehensive output

It "stays running" by maintaining state in ElastiCache (Redis) between
its Init and Finalize Lambda invocations.

Architecture:
  KG Init → Literature → [Hypothesis | Contradiction | Regulatory] → Ranking → KG Finalize
"""

import os
import json
import time
import uuid
from datetime import datetime
from typing import Dict, Any, List, Optional
from loguru import logger

# AWS clients
from bedrock_client import invoke_with_prompt
from neptune_client import execute_cypher, get_drugs_for_disease
from elasticache_client import (
    create_session,
    get_session_state,
    update_session_state,
    store_kg_buffer,
    get_kg_buffer,
    get_all_agent_outputs,
    store_final_output,
    push_progress_event,
    cache_result,
    get_cached_result,
)


# ═══════════════════════════════════════════════════════════════════════════
# KG AGENT — INIT PHASE
# ═══════════════════════════════════════════════════════════════════════════

async def kg_init(event: Dict[str, Any]) -> Dict[str, Any]:
    """
    KG Agent Initialization Phase.
    
    1. Receives user disease query
    2. Normalizes to UMLS/MeSH using Bedrock (Claude Opus 4.6)
    3. Creates ElastiCache session
    4. Checks cache for existing results
    5. Returns normalized query for Literature Agent
    """
    disease_query = event.get("disease", "")
    query_id = event.get("query_id", f"NRX-{datetime.now().strftime('%Y-%m%d')}-{uuid.uuid4().hex[:8]}")
    
    logger.info(f"KG Agent INIT: disease='{disease_query}', query_id={query_id}")
    
    # Check cache first
    cached = get_cached_result(disease_query)
    if cached:
        logger.info(f"Cache hit for '{disease_query}' — returning cached result")
        return {
            "query_id": query_id,
            "cached": True,
            "result": cached,
        }
    
    # Normalize disease using Bedrock (Claude Opus 4.6)
    normalization_prompt = """You are a biomedical query normalizer.
For the given disease name, provide:
1. The normalized disease name (standardized)
2. UMLS CUI (if known)
3. MeSH term (if applicable)
4. Related disease names/aliases

Return ONLY valid JSON:
{
  "normalized_name": "...",
  "umls_cui": "...",
  "mesh_term": "...",
  "aliases": [...]
}"""
    
    try:
        response = await invoke_with_prompt(
            system_prompt=normalization_prompt,
            user_prompt=f"Normalize this disease name: {disease_query}",
        )
        
        # Parse JSON from response
        import re
        json_match = re.search(r'\{.*\}', response, re.DOTALL)
        if json_match:
            structured = json.loads(json_match.group())
        else:
            structured = {
                "normalized_name": disease_query,
                "umls_cui": "",
                "mesh_term": "",
                "aliases": [],
            }
    except Exception as e:
        logger.error(f"Normalization failed: {e}")
        structured = {
            "normalized_name": disease_query,
            "umls_cui": "",
            "mesh_term": "",
            "aliases": [],
        }
    
    normalized_name = structured.get("normalized_name", disease_query)
    umls_cui = structured.get("umls_cui", "")
    mesh_term = structured.get("mesh_term", "")
    
    # Create ElastiCache session
    create_session(query_id, normalized_name, umls_cui, mesh_term)
    
    # Store KG buffer with initial state
    store_kg_buffer(query_id, {
        "query_id": query_id,
        "user_query": disease_query,
        "normalized_name": normalized_name,
        "umls_cui": umls_cui,
        "mesh_term": mesh_term,
        "aliases": structured.get("aliases", []),
        "timestamp_start": datetime.now().isoformat(),
        "pipeline_state": "literature_pending",
    })
    
    # Push progress event
    push_progress_event(query_id, {
        "type": "agent_complete",
        "agent_id": "kg_init",
        "agent_name": "KG Agent (Init)",
        "label": f"Normalized: {normalized_name} | CUI: {umls_cui}",
        "data": {"normalized_name": normalized_name, "mesh_term": mesh_term},
    })
    
    logger.info(f"KG Agent INIT complete: {normalized_name} (CUI: {umls_cui})")
    
    return {
        "query_id": query_id,
        "cached": False,
        "disease": normalized_name,
        "umls_cui": umls_cui,
        "mesh_term": mesh_term,
        "aliases": structured.get("aliases", []),
    }


# ═══════════════════════════════════════════════════════════════════════════
# KG AGENT — FINALIZE PHASE
# ═══════════════════════════════════════════════════════════════════════════

async def kg_finalize(event: Dict[str, Any]) -> Dict[str, Any]:
    """
    KG Agent Finalization Phase.
    
    1. Reads ALL agent outputs from ElastiCache
    2. Queries Neptune for graph visualization data
    3. Generates comprehensive user-friendly report using Bedrock
    4. Produces enhanced NeoRx output format
    5. Saves to DynamoDB + S3
    6. Caches result for future queries
    """
    query_id = event.get("query_id", "")
    
    logger.info(f"KG Agent FINALIZE: query_id={query_id}")
    
    # Read KG buffer
    kg_buffer = get_kg_buffer(query_id)
    if not kg_buffer:
        logger.error(f"No KG buffer found for {query_id}")
        return {"error": "Session not found"}
    
    disease = kg_buffer.get("normalized_name", "")
    user_query = kg_buffer.get("user_query", disease)
    
    # Read all agent outputs from ElastiCache
    agent_outputs = get_all_agent_outputs(query_id)
    
    literature_data = agent_outputs.get("literature", {})
    hypothesis_data = agent_outputs.get("hypothesis", {})
    contradiction_data = agent_outputs.get("contradiction", {})
    regulatory_data = agent_outputs.get("regulatory", {})
    ranking_data = agent_outputs.get("ranking", {})
    
    ranked_candidates = ranking_data.get("ranked_candidates", [])
    
    # Build graph visualization data from Neptune
    graph_data = await _build_graph_data(disease, ranked_candidates)
    
    # Generate comprehensive report using Bedrock
    report_summary = await _generate_report(
        disease=disease,
        candidates=ranked_candidates,
        hypothesis_data=hypothesis_data,
        contradiction_data=contradiction_data,
        regulatory_data=regulatory_data,
    )
    
    # Build final enhanced output
    processing_time = time.time() - time.mktime(
        datetime.fromisoformat(kg_buffer.get("timestamp_start", datetime.now().isoformat())).timetuple()
    ) if kg_buffer.get("timestamp_start") else 0
    
    final_output = {
        "meta": {
            "application": "NeoRx",
            "version": "2.0.0",
            "query_id": query_id,
            "timestamp": datetime.now().isoformat(),
            "processing_time_seconds": round(processing_time, 1),
            "status": "success",
            "agents_executed": [
                "KGAgent_Init", "LiteratureAgent",
                "HypothesisAgent", "ContradictionAgent", "RegulatoryAgent",
                "RankingAgent", "KGAgent_Finalize"
            ],
            "infrastructure": {
                "orchestrator": "AWS Step Functions",
                "llm": "Bedrock Claude Opus 4.6",
                "graph_db": "Amazon Neptune",
                "search": "Amazon OpenSearch",
                "scoring": "Amazon SageMaker",
                "cache": "Amazon ElastiCache (Redis)",
                "storage": "Amazon S3 + DynamoDB",
            },
        },
        "input": {
            "user_query": user_query,
            "structured_query": disease,
            "mesh_term": kg_buffer.get("mesh_term"),
            "umls_cui": kg_buffer.get("umls_cui"),
        },
        "ranked_candidates": ranked_candidates,
        "hypothesis_evidence": hypothesis_data,
        "safety_summary": _build_safety_summary(ranked_candidates, contradiction_data),
        "provenance_summary": _build_provenance_summary(literature_data, ranked_candidates),
        "scoring_formula": {
            "formula": "Final = (0.35 × Evidence) + (0.25 × Safety) + (0.20 × Provenance) + (0.20 × Clinical)",
            "passing_threshold": 0.60,
            "weights": {
                "evidence_score": 0.35,
                "safety_score": 0.25,
                "provenance_score": 0.20,
                "clinical_score": 0.20,
            },
        },
        "recommended_next_steps": report_summary.get("next_steps", [
            "Expert biomedical review of top-ranked candidates",
            "Validate target engagement in disease-relevant cellular models",
            "Assess blood-brain barrier permeability for CNS targets",
            "Conduct dose-response studies for repurposing indications",
        ]),
        "disclaimer": (
            "NeoRx output is for research hypothesis generation only. "
            "Not medical advice. All repurposing candidates require "
            "rigorous clinical validation before therapeutic use."
        ),
        "graph_data": graph_data,
        "report_narrative": report_summary.get("narrative", ""),
        "data_sources": literature_data.get("sources_queried", []),
    }
    
    # Store final output in ElastiCache
    store_final_output(query_id, final_output)
    
    # Cache by disease name for future queries
    cache_result(disease, final_output)
    
    # Push completion event
    push_progress_event(query_id, {
        "type": "complete",
        "agent_id": "kg_finalize",
        "agent_name": "KG Agent (Finalize)",
        "label": f"Pipeline complete — {len(ranked_candidates)} candidates ranked",
        "data": {"total_candidates": len(ranked_candidates)},
    })
    
    update_session_state(query_id, "complete", "kg_finalize")
    
    logger.info(f"KG Agent FINALIZE complete: {len(ranked_candidates)} candidates")
    
    return final_output


# ═══════════════════════════════════════════════════════════════════════════
# HELPER FUNCTIONS
# ═══════════════════════════════════════════════════════════════════════════

async def _build_graph_data(disease: str, candidates: List[Dict]) -> Dict[str, Any]:
    """Build knowledge graph visualization data from Neptune."""
    nodes = [{"id": f"disease_{disease}", "label": disease, "type": "Disease"}]
    edges = []
    seen_nodes = {f"disease_{disease}"}
    
    for c in candidates[:20]:
        drug_name = c.get("drug_name", "")
        drug_id = f"drug_{drug_name}"
        
        if drug_id not in seen_nodes:
            nodes.append({
                "id": drug_id,
                "label": drug_name,
                "type": "Drug",
                "phase": c.get("max_phase", 0),
                "chembl": c.get("chembl_id", ""),
            })
            seen_nodes.add(drug_id)
        
        for gene in c.get("all_genes", []):
            gene_id = f"gene_{gene}"
            if gene_id not in seen_nodes:
                nodes.append({"id": gene_id, "label": gene, "type": "Gene"})
                seen_nodes.add(gene_id)
            edges.append({"from": gene_id, "to": f"disease_{disease}", "relation": "ASSOCIATED_WITH"})
        
        for target in c.get("all_targets", []):
            target_id = f"target_{target}"
            if target_id not in seen_nodes:
                nodes.append({"id": target_id, "label": target, "type": "Target"})
                seen_nodes.add(target_id)
            edges.append({"from": drug_id, "to": target_id, "relation": "TARGETS"})
    
    return {
        "nodes": nodes,
        "edges": edges,
        "disease": disease,
        "nodeCount": len(nodes),
        "edgeCount": len(edges),
    }


async def _generate_report(
    disease: str,
    candidates: List[Dict],
    hypothesis_data: Dict,
    contradiction_data: Dict,
    regulatory_data: Dict,
) -> Dict[str, Any]:
    """Generate comprehensive narrative report using Bedrock."""
    
    top_candidates = candidates[:5] if candidates else []
    
    prompt = f"""You are a biomedical research report writer.
Generate a concise executive summary for a drug repurposing analysis.

Disease: {disease}
Top Candidates: {json.dumps([{'drug': c.get('drug_name'), 'score': c.get('final_score'), 'confidence': c.get('confidence')} for c in top_candidates])}
Total Candidates Found: {len(candidates)}

Provide a JSON response with:
- "narrative": A 3-4 sentence executive summary of findings
- "next_steps": Array of 4 recommended next steps
- "key_finding": One-sentence key finding

Return ONLY valid JSON."""

    try:
        response = await invoke_with_prompt(
            system_prompt="You are a biomedical report writer. Respond only with valid JSON.",
            user_prompt=prompt,
        )
        import re
        json_match = re.search(r'\{.*\}', response, re.DOTALL)
        if json_match:
            return json.loads(json_match.group())
    except Exception as e:
        logger.warning(f"Report generation failed: {e}")
    
    return {
        "narrative": f"Analysis identified {len(candidates)} drug repurposing candidates for {disease}.",
        "next_steps": [
            "Expert biomedical review of top-ranked candidates",
            "Validate target engagement in disease-relevant models",
            "Assess pharmacokinetic properties for target indication",
            "Design proof-of-concept clinical study",
        ],
        "key_finding": f"Top candidate shows {top_candidates[0].get('confidence', 'moderate')} confidence." if top_candidates else "No strong candidates identified.",
    }


def _build_safety_summary(candidates: List[Dict], contradiction_data: Dict) -> Dict[str, Any]:
    """Build safety summary from ranked candidates and contradiction data."""
    excluded = [c["drug_name"] for c in candidates if c.get("safety_score", 1) < 0.3]
    caution = [c["drug_name"] for c in candidates if 0.3 <= c.get("safety_score", 1) < 0.6]
    clear = [c["drug_name"] for c in candidates if c.get("safety_score", 1) >= 0.6 and c["drug_name"] not in excluded]
    
    return {
        "total_flags": len(excluded) + len(caution),
        "excluded_drugs": excluded,
        "excluded_reason": "Black-box warnings or severe contraindications",
        "caution_drugs": caution,
        "clear_drugs": clear[:10],
    }


def _build_provenance_summary(literature_data: Dict, candidates: List[Dict]) -> Dict[str, Any]:
    """Build provenance summary from literature and candidate data."""
    return {
        "sources_queried": literature_data.get("sources_queried", []),
        "total_papers_found": len(literature_data.get("candidates", [{}])[0].get("literature", []) if literature_data.get("candidates") else []),
        "neo4j_kg_paths": len(candidates),
        "pubmed_citations": sum(c.get("literature_count", 0) for c in candidates),
        "total_evidence_nodes": sum(len(c.get("all_genes", [])) + len(c.get("all_targets", [])) for c in candidates),
    }


# ═══════════════════════════════════════════════════════════════════════════
# LAMBDA HANDLERS
# ═══════════════════════════════════════════════════════════════════════════

def lambda_handler_init(event, context):
    """Lambda handler for KG Agent Init phase."""
    import asyncio
    
    # Parse input
    if isinstance(event.get("body"), str):
        body = json.loads(event["body"])
    else:
        body = event
    
    result = asyncio.get_event_loop().run_until_complete(kg_init(body))
    
    return {
        "statusCode": 200,
        "body": json.dumps(result),
        "headers": {"Content-Type": "application/json"},
    }


def lambda_handler_finalize(event, context):
    """Lambda handler for KG Agent Finalize phase."""
    import asyncio
    
    # Parse input (comes from Step Functions with all previous state)
    if isinstance(event.get("body"), str):
        body = json.loads(event["body"])
    else:
        body = event
    
    # Extract query_id from the pipeline state
    query_id = (
        body.get("query_id") or
        body.get("kg_init", {}).get("query_id") or
        body.get("ranking", {}).get("query_id", "")
    )
    
    body["query_id"] = query_id
    
    result = asyncio.get_event_loop().run_until_complete(kg_finalize(body))
    
    return {
        "statusCode": 200,
        "body": json.dumps(result, default=str),
        "headers": {"Content-Type": "application/json"},
    }
