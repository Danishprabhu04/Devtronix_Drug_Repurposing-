"""
Literature Agent V2 — Primary Data Gatherer
=============================================
Searches ALL open data sources for drug-disease evidence:
  - PubMed (research papers)
  - DisGeNET (gene-disease associations)
  - OpenFDA (drug labels, safety)
  - ChEMBL (drug compounds, targets)
  - OpenSearch (indexed S3 papers)
  - Neptune (existing KG relationships)

Output feeds into: Hypothesis, Contradiction, Regulatory agents (parallel)
"""

import os
import json
import asyncio
import httpx
from typing import Dict, Any, List
from loguru import logger

from elasticache_client import (
    store_agent_output,
    get_kg_buffer,
    push_progress_event,
)
from bedrock_client import invoke_with_prompt
from neptune_client import execute_cypher
from opensearch_client import search_literature, search_literature_general

# External API settings
ENTREZ_EMAIL = os.getenv("ENTREZ_EMAIL", "")
ENTREZ_API_KEY = os.getenv("ENTREZ_API_KEY", "")
DISGENET_API_KEY = os.getenv("DISGENET_API_KEY", "")
OPENFDA_API_KEY = os.getenv("OPENFDA_API_KEY", "")


# ═══════════════════════════════════════════════════════════════════════════
# DATA SOURCE CLIENTS
# ═══════════════════════════════════════════════════════════════════════════

async def _search_pubmed(disease: str, max_results: int = 30) -> List[Dict]:
    """Search PubMed for disease-related papers."""
    base_url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
    params = {
        "db": "pubmed",
        "term": f'"{disease}" AND (drug repurposing OR drug repositioning OR therapeutic)',
        "retmode": "json",
        "retmax": max_results,
        "email": ENTREZ_EMAIL,
    }
    if ENTREZ_API_KEY:
        params["api_key"] = ENTREZ_API_KEY
    
    async with httpx.AsyncClient(timeout=20.0) as client:
        try:
            resp = await client.get(f"{base_url}/esearch.fcgi", params=params)
            resp.raise_for_status()
            data = resp.json()
            id_list = data.get("esearchresult", {}).get("idlist", [])
            
            if not id_list:
                return []
            
            # Fetch details
            detail_params = {
                "db": "pubmed",
                "id": ",".join(id_list),
                "retmode": "json",
                "email": ENTREZ_EMAIL,
            }
            if ENTREZ_API_KEY:
                detail_params["api_key"] = ENTREZ_API_KEY
            
            resp2 = await client.get(f"{base_url}/esummary.fcgi", params=detail_params)
            resp2.raise_for_status()
            details = resp2.json()
            
            articles = []
            result = details.get("result", {})
            for pmid in id_list:
                if str(pmid) in result:
                    art = result[str(pmid)]
                    articles.append({
                        "pmid": pmid,
                        "title": art.get("title", ""),
                        "authors": [a.get("name", "") for a in art.get("authors", [])[:3]],
                        "pubdate": art.get("pubdate", ""),
                        "journal": art.get("source", ""),
                        "source": "PubMed",
                    })
            
            return articles
        except Exception as e:
            logger.error(f"PubMed search failed: {e}")
            return []


async def _search_disgenet(disease_id: str) -> List[Dict]:
    """Search DisGeNET for gene-disease associations and drug-gene links."""
    if not DISGENET_API_KEY:
        return []
    
    headers = {"Authorization": f"Bearer {DISGENET_API_KEY}", "Accept": "application/json"}
    
    # Format disease ID
    formatted_id = disease_id
    if disease_id.startswith("C") and len(disease_id) <= 9 and disease_id[1:].isdigit():
        formatted_id = f"UMLS_{disease_id}"
    
    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
        try:
            url = "https://api.disgenet.com/api/v1/gda/summary"
            resp = await client.get(url, params={"disease": formatted_id}, headers=headers)
            
            if resp.status_code == 200:
                data = resp.json()
                associations = data.get("payload", [])
                
                results = []
                for assoc in associations[:30]:
                    gene_symbol = assoc.get("symbolOfGene") or assoc.get("gene_symbol", "")
                    results.append({
                        "gene_symbol": gene_symbol,
                        "gene_name": assoc.get("geneName", ""),
                        "score": assoc.get("score", 0),
                        "source": "DisGeNET",
                        "chemicals": assoc.get("chemsIncludedInEvidenceBySource", []),
                    })
                return results
            else:
                logger.warning(f"DisGeNET returned {resp.status_code}")
                return []
        except Exception as e:
            logger.error(f"DisGeNET search failed: {e}")
            return []


async def _search_openfda(disease: str) -> List[Dict]:
    """Search OpenFDA for drugs with indications matching the disease."""
    params = {
        "search": f'indications_and_usage:"{disease}"',
        "limit": 20,
    }
    if OPENFDA_API_KEY:
        params["api_key"] = OPENFDA_API_KEY
    
    async with httpx.AsyncClient(timeout=15.0) as client:
        try:
            resp = await client.get("https://api.fda.gov/drug/label.json", params=params)
            if resp.status_code == 200:
                data = resp.json()
                results = []
                for label in data.get("results", []):
                    openfda = label.get("openfda", {})
                    results.append({
                        "brand_name": openfda.get("brand_name", ["N/A"])[0],
                        "generic_name": openfda.get("generic_name", ["N/A"])[0],
                        "indications": (label.get("indications_and_usage", [""])[0])[:300],
                        "warnings": (label.get("warnings", [""])[0])[:200],
                        "source": "OpenFDA",
                    })
                return results
            return []
        except Exception as e:
            logger.error(f"OpenFDA search failed: {e}")
            return []


async def _search_chembl(disease: str) -> List[Dict]:
    """Search ChEMBL for drug compounds targeting disease-related proteins."""
    async with httpx.AsyncClient(timeout=20.0) as client:
        try:
            # Search for disease-related targets
            url = f"https://www.ebi.ac.uk/chembl/api/data/search.json"
            params = {"q": disease, "limit": 20}
            resp = await client.get(url, params=params)
            
            if resp.status_code == 200:
                data = resp.json()
                results = []
                for item in data.get("molecules", [])[:20]:
                    results.append({
                        "chembl_id": item.get("molecule_chembl_id", ""),
                        "name": item.get("pref_name", ""),
                        "molecule_type": item.get("molecule_type", "Small molecule"),
                        "max_phase": item.get("max_phase", 0),
                        "source": "ChEMBL",
                    })
                return results
            return []
        except Exception as e:
            logger.warning(f"ChEMBL search failed: {e}")
            return []


async def _search_neptune(disease: str) -> List[Dict]:
    """Query Neptune knowledge graph for existing drug-disease relationships."""
    query = """
    MATCH (disease:Disease)
    WHERE toLower(disease.name) CONTAINS toLower($disease_name)
    WITH disease
    MATCH (drug:Drug)-[:TARGETS]->(target:Target)-[:ENCODED_BY]->(gene:Gene)-[:ASSOCIATED_WITH]->(disease)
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
    LIMIT 30
    """
    
    try:
        records = await execute_cypher(query, {"disease_name": disease})
        for r in records:
            r["source"] = "Neptune"
        return records
    except Exception as e:
        logger.error(f"Neptune query failed: {e}")
        return []


# ═══════════════════════════════════════════════════════════════════════════
# MAIN LITERATURE AGENT
# ═══════════════════════════════════════════════════════════════════════════

async def literature_agent(event: Dict[str, Any]) -> Dict[str, Any]:
    """
    Literature Agent V2 — Primary Data Gatherer.
    
    Searches ALL sources in parallel, merges results, and stores in ElastiCache.
    """
    query_id = event.get("query_id", "")
    disease = event.get("disease", "")
    umls_cui = event.get("umls_cui", "")
    mesh_term = event.get("mesh_term", "")
    
    logger.info(f"Literature Agent: Searching all sources for '{disease}'")
    
    # Push progress
    push_progress_event(query_id, {
        "type": "start",
        "agent_id": "literature",
        "agent_name": "Literature Agent",
        "label": f"Searching PubMed, DisGeNET, OpenFDA, ChEMBL, Neptune for '{disease}'",
    })
    
    # Search ALL sources in parallel
    results = await asyncio.gather(
        _search_pubmed(disease),
        _search_disgenet(umls_cui or disease),
        _search_openfda(disease),
        _search_chembl(disease),
        _search_neptune(disease),
        search_literature_general(disease),  # OpenSearch
        return_exceptions=True,
    )
    
    pubmed_results = results[0] if not isinstance(results[0], Exception) else []
    disgenet_results = results[1] if not isinstance(results[1], Exception) else []
    openfda_results = results[2] if not isinstance(results[2], Exception) else []
    chembl_results = results[3] if not isinstance(results[3], Exception) else []
    neptune_results = results[4] if not isinstance(results[4], Exception) else []
    opensearch_results = results[5] if not isinstance(results[5], Exception) else []
    
    # Log any failures
    for i, r in enumerate(results):
        if isinstance(r, Exception):
            sources = ["PubMed", "DisGeNET", "OpenFDA", "ChEMBL", "Neptune", "OpenSearch"]
            logger.warning(f"{sources[i]} search failed: {r}")
    
    # Merge into unified candidate list
    candidates = _merge_candidates(
        neptune_results=neptune_results,
        disgenet_results=disgenet_results,
        openfda_results=openfda_results,
        chembl_results=chembl_results,
        pubmed_results=pubmed_results,
        opensearch_results=opensearch_results,
        disease=disease,
    )
    
    # Build output
    output = {
        "disease": disease,
        "candidates": candidates,
        "total_candidates": len(candidates),
        "sources_queried": ["PubMed", "DisGeNET", "OpenFDA", "ChEMBL", "OpenSearch", "Neptune"],
        "source_counts": {
            "pubmed_papers": len(pubmed_results),
            "disgenet_associations": len(disgenet_results),
            "openfda_labels": len(openfda_results),
            "chembl_compounds": len(chembl_results),
            "neptune_kg_paths": len(neptune_results),
            "opensearch_papers": len(opensearch_results),
        },
        "raw_literature": pubmed_results[:20] + opensearch_results[:10],
    }
    
    # Store in ElastiCache
    store_agent_output(query_id, "literature", output)
    
    # Push progress
    push_progress_event(query_id, {
        "type": "agent_complete",
        "agent_id": "literature",
        "agent_name": "Literature Agent",
        "label": f"Found {len(candidates)} candidates from {len(output['sources_queried'])} sources",
        "data": {"candidates_found": len(candidates)},
    })
    
    logger.info(f"Literature Agent complete: {len(candidates)} candidates from all sources")
    
    return output


def _merge_candidates(
    neptune_results: List[Dict],
    disgenet_results: List[Dict],
    openfda_results: List[Dict],
    chembl_results: List[Dict],
    pubmed_results: List[Dict],
    opensearch_results: List[Dict],
    disease: str,
) -> List[Dict]:
    """
    Merge candidates from all sources into a unified list.
    De-duplicates by drug name, aggregates evidence.
    """
    drug_map: Dict[str, Dict] = {}
    
    # 1. Neptune results (highest priority — direct KG evidence)
    for r in neptune_results:
        name = r.get("drug_name", "")
        if not name:
            continue
        if name not in drug_map:
            drug_map[name] = {
                "drug_name": name,
                "chembl_id": r.get("chembl_id", "N/A"),
                "targets": [],
                "genes": [],
                "max_phase": r.get("max_phase", 0),
                "molecule_type": r.get("molecule_type", "Small molecule"),
                "sources": ["Neptune"],
                "literature": [],
                "gene_disease_associations": [],
                "fda_data": {},
                "overlap_count": 1,
                "approved_for_disease": r.get("approved_for_disease", False),
            }
        else:
            drug_map[name]["overlap_count"] += 1
            if "Neptune" not in drug_map[name]["sources"]:
                drug_map[name]["sources"].append("Neptune")
        
        target = r.get("target_name", "")
        gene = r.get("gene_symbol", "")
        if target and target not in drug_map[name]["targets"]:
            drug_map[name]["targets"].append(target)
        if gene and gene not in drug_map[name]["genes"]:
            drug_map[name]["genes"].append(gene)
    
    # 2. DisGeNET results (gene-disease + drug-gene associations)
    for assoc in disgenet_results:
        gene = assoc.get("gene_symbol", "")
        chemicals = assoc.get("chemicals", [])
        
        for chem in chemicals:
            name = chem.get("chemPrefName", "")
            if not name:
                continue
            if name not in drug_map:
                drug_map[name] = {
                    "drug_name": name,
                    "chembl_id": chem.get("chemID", "N/A"),
                    "targets": [],
                    "genes": [],
                    "max_phase": 0,
                    "molecule_type": "Small molecule",
                    "sources": ["DisGeNET"],
                    "literature": [],
                    "gene_disease_associations": [],
                    "fda_data": {},
                    "overlap_count": 1,
                    "approved_for_disease": False,
                }
            else:
                if "DisGeNET" not in drug_map[name]["sources"]:
                    drug_map[name]["sources"].append("DisGeNET")
            
            if gene and gene not in drug_map[name]["genes"]:
                drug_map[name]["genes"].append(gene)
            
            drug_map[name]["gene_disease_associations"].append({
                "gene": gene,
                "score": assoc.get("score", 0),
                "source": "DisGeNET",
            })
    
    # 3. ChEMBL results
    for compound in chembl_results:
        name = compound.get("name", "")
        if not name:
            continue
        if name not in drug_map:
            drug_map[name] = {
                "drug_name": name,
                "chembl_id": compound.get("chembl_id", "N/A"),
                "targets": [],
                "genes": [],
                "max_phase": compound.get("max_phase", 0),
                "molecule_type": compound.get("molecule_type", "Small molecule"),
                "sources": ["ChEMBL"],
                "literature": [],
                "gene_disease_associations": [],
                "fda_data": {},
                "overlap_count": 1,
                "approved_for_disease": False,
            }
        else:
            if "ChEMBL" not in drug_map[name]["sources"]:
                drug_map[name]["sources"].append("ChEMBL")
            # Update phase if higher
            if compound.get("max_phase", 0) > drug_map[name]["max_phase"]:
                drug_map[name]["max_phase"] = compound["max_phase"]
    
    # 4. OpenFDA results (match by name)
    for label in openfda_results:
        generic = label.get("generic_name", "").lower()
        brand = label.get("brand_name", "").lower()
        
        for name, candidate in drug_map.items():
            if name.lower() == generic or name.lower() == brand:
                candidate["fda_data"] = {
                    "brand_name": label.get("brand_name"),
                    "indications": label.get("indications", ""),
                    "warnings": label.get("warnings", ""),
                }
                if "OpenFDA" not in candidate["sources"]:
                    candidate["sources"].append("OpenFDA")
    
    # 5. PubMed results (match drug names in titles)
    for article in pubmed_results:
        title_lower = article.get("title", "").lower()
        for name, candidate in drug_map.items():
            if name.lower() in title_lower:
                candidate["literature"].append({
                    "pmid": article.get("pmid"),
                    "title": article.get("title"),
                    "year": article.get("pubdate", "")[:4],
                    "source": "PubMed",
                })
                if "PubMed" not in candidate["sources"]:
                    candidate["sources"].append("PubMed")
    
    # Convert to list and sort by overlap_count + max_phase
    candidates = list(drug_map.values())
    candidates.sort(key=lambda x: (x["overlap_count"], x["max_phase"]), reverse=True)
    
    # Add literature_count
    for c in candidates:
        c["literature_count"] = len(c.get("literature", []))
        c["all_genes"] = c.get("genes", [])
        c["all_targets"] = c.get("targets", [])
    
    return candidates[:50]  # Top 50 candidates


# ═══════════════════════════════════════════════════════════════════════════
# LAMBDA HANDLER
# ═══════════════════════════════════════════════════════════════════════════

def lambda_handler(event, context):
    """Lambda handler for Literature Agent V2."""
    import asyncio
    
    if isinstance(event.get("body"), str):
        body = json.loads(event["body"])
    else:
        body = event
    
    # Get query info from KG Init output
    query_id = body.get("query_id", "")
    disease = body.get("disease", "")
    umls_cui = body.get("umls_cui", "")
    mesh_term = body.get("mesh_term", "")
    
    result = asyncio.get_event_loop().run_until_complete(
        literature_agent({
            "query_id": query_id,
            "disease": disease,
            "umls_cui": umls_cui,
            "mesh_term": mesh_term,
        })
    )
    
    return {
        "statusCode": 200,
        "body": json.dumps(result, default=str),
        "headers": {"Content-Type": "application/json"},
    }
