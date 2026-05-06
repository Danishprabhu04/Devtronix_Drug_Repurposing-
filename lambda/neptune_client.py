"""
Neptune Client — Replaces Neo4j Client
========================================
Uses Amazon Neptune with openCypher queries.
Drop-in replacement for backend/services/neo4j_client.py

Neptune supports the same Cypher query language as Neo4j,
so existing queries work with minimal changes.
"""

import os
import json
import boto3
import asyncio
from typing import Optional, List, Dict, Any
from loguru import logger

# Neptune connection settings
NEPTUNE_ENDPOINT = os.getenv(
    "NEPTUNE_ENDPOINT",
    "drugtrace-neptune.cluster-xxxxx.us-east-1.neptune.amazonaws.com"
)
NEPTUNE_PORT = int(os.getenv("NEPTUNE_PORT", "8182"))

_http_client = None


def get_neptune_client():
    """Get Neptune HTTP client for openCypher queries."""
    global _http_client
    if _http_client is None:
        import httpx
        _http_client = httpx.AsyncClient(
            base_url=f"https://{NEPTUNE_ENDPOINT}:{NEPTUNE_PORT}",
            timeout=30.0,
            verify=True,
        )
        logger.info(f"Neptune client initialized: {NEPTUNE_ENDPOINT}:{NEPTUNE_PORT}")
    return _http_client


async def execute_cypher(query: str, parameters: Optional[dict] = None) -> List[Dict[str, Any]]:
    """
    Execute an openCypher query against Neptune.
    
    This is a drop-in replacement for the Neo4j execute_cypher function.
    Neptune's openCypher endpoint accepts the same query syntax.
    
    Args:
        query: openCypher query string
        parameters: Query parameters (same as Neo4j $param syntax)
    
    Returns:
        List of result records as dictionaries
    """
    import httpx
    
    # Neptune openCypher HTTP endpoint
    url = f"https://{NEPTUNE_ENDPOINT}:{NEPTUNE_PORT}/openCypher"
    
    # Build request payload
    payload = {
        "query": query,
    }
    if parameters:
        payload["parameters"] = json.dumps(parameters)
    
    try:
        # Use IAM auth via SigV4
        from botocore.auth import SigV4Auth
        from botocore.credentials import Credentials
        from botocore.awsrequest import AWSRequest
        
        session = boto3.Session()
        credentials = session.get_credentials().get_frozen_credentials()
        
        # Create signed request
        request = AWSRequest(
            method='POST',
            url=url,
            data=json.dumps(payload),
            headers={'Content-Type': 'application/json'}
        )
        SigV4Auth(credentials, 'neptune-db', 'us-east-1').add_auth(request)
        
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                url,
                content=json.dumps(payload),
                headers=dict(request.headers),
            )
            response.raise_for_status()
            
            result = response.json()
            records = result.get("results", [])
            
            logger.info(f"Neptune query returned {len(records)} records")
            return records
            
    except Exception as e:
        logger.error(f"Neptune query failed: {e}")
        raise


async def close_neptune_connection() -> None:
    """Close Neptune HTTP client."""
    global _http_client
    if _http_client:
        await _http_client.aclose()
        _http_client = None
        logger.info("Neptune connection closed")


async def get_drugs_for_disease(disease_name: str) -> list:
    """Get drugs associated with a disease via graph traversal."""
    query = """
    MATCH (d:Disease)
    WHERE toLower(d.name) CONTAINS toLower($disease_name)
    WITH d
    MATCH (dr:Drug)-[:TARGETS]->(t:Target)-[:ENCODED_BY]->(g:Gene)-[:ASSOCIATED_WITH]->(d)
    OPTIONAL MATCH (dr)-[af:APPROVED_FOR]->(d)
    RETURN DISTINCT
        dr.name AS drug_name,
        dr.chembl_id AS chembl_id,
        t.name AS target_name,
        g.symbol AS gene_symbol,
        dr.max_phase AS max_phase,
        dr.molecule_type AS molecule_type,
        af IS NOT NULL AS approved_for_disease
    ORDER BY dr.max_phase DESC
    LIMIT 20
    """
    return await execute_cypher(query, {"disease_name": disease_name})


async def test_neptune_connection() -> bool:
    """Test Neptune connectivity."""
    try:
        result = await execute_cypher("MATCH (n) RETURN count(n) AS count LIMIT 1")
        return len(result) > 0
    except Exception as e:
        logger.error(f"Neptune connection test failed: {e}")
        return False
