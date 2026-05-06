"""
OpenSearch Client — Replaces PubMed Direct API
================================================
Searches research papers stored in S3 and indexed in OpenSearch.

This replaces backend/services/pubmed_client.py for local data.
Still falls back to PubMed API for real-time searches.
"""

import os
import json
import boto3
import asyncio
from typing import Optional, List, Dict, Any
from loguru import logger

OPENSEARCH_ENDPOINT = os.getenv(
    "OPENSEARCH_ENDPOINT",
    "https://drugtrace-search.us-east-1.es.amazonaws.com"
)
INDEX_NAME = "research-papers"

_os_client = None


def get_opensearch_client():
    """Get OpenSearch client with IAM auth."""
    global _os_client
    if _os_client is None:
        from opensearchpy import OpenSearch, RequestsHttpConnection
        from requests_aws4auth import AWS4Auth
        
        session = boto3.Session()
        credentials = session.get_credentials().get_frozen_credentials()
        region = os.getenv("AWS_DEFAULT_REGION", "us-east-1")
        
        awsauth = AWS4Auth(
            credentials.access_key,
            credentials.secret_key,
            region,
            'es',
            session_token=credentials.token
        )
        
        _os_client = OpenSearch(
            hosts=[{'host': OPENSEARCH_ENDPOINT.replace('https://', ''), 'port': 443}],
            http_auth=awsauth,
            use_ssl=True,
            verify_certs=True,
            connection_class=RequestsHttpConnection,
        )
        logger.info(f"OpenSearch client initialized: {OPENSEARCH_ENDPOINT}")
    return _os_client


async def search_literature(drug_name: str, disease_name: str, max_results: int = 15) -> List[Dict[str, Any]]:
    """
    Search research papers in OpenSearch for drug-disease associations.
    
    Replaces PubMed API calls with local indexed data from S3.
    
    Args:
        drug_name: Drug to search for
        disease_name: Disease to search for
        max_results: Maximum results to return
    
    Returns:
        List of matching research papers
    """
    client = get_opensearch_client()
    
    # Multi-match query across title, abstract, chemicals, diseases
    query = {
        "size": max_results,
        "query": {
            "bool": {
                "must": [
                    {
                        "multi_match": {
                            "query": drug_name,
                            "fields": ["title^3", "abstract^2", "chemicals", "drugs_mentioned"],
                            "type": "best_fields"
                        }
                    },
                    {
                        "multi_match": {
                            "query": disease_name,
                            "fields": ["title^3", "abstract^2", "mesh_terms", "diseases_mentioned"],
                            "type": "best_fields"
                        }
                    }
                ]
            }
        },
        "sort": [
            {"_score": "desc"},
            {"pubdate": "desc"}
        ],
        "_source": ["pmid", "title", "authors", "pubdate", "journal", "doi", "abstract"]
    }
    
    try:
        response = await asyncio.to_thread(
            client.search,
            index=INDEX_NAME,
            body=query
        )
        
        hits = response.get("hits", {}).get("hits", [])
        results = []
        
        for hit in hits:
            source = hit.get("_source", {})
            results.append({
                "pmid": source.get("pmid", "N/A"),
                "title": source.get("title", ""),
                "authors": source.get("authors", []),
                "pubdate": source.get("pubdate", ""),
                "source": source.get("journal", ""),
                "doi": source.get("doi", ""),
                "url": f"https://pubmed.ncbi.nlm.nih.gov/{source.get('pmid', '')}/",
                "relevance_score": hit.get("_score", 0),
            })
        
        logger.info(f"OpenSearch: Found {len(results)} papers for '{drug_name}' + '{disease_name}'")
        return results
        
    except Exception as e:
        logger.error(f"OpenSearch query failed: {e}")
        return []


async def search_literature_general(disease_name: str, max_results: int = 15) -> List[Dict[str, Any]]:
    """Search for general literature about a disease."""
    client = get_opensearch_client()
    
    query = {
        "size": max_results,
        "query": {
            "multi_match": {
                "query": disease_name,
                "fields": ["title^3", "abstract^2", "mesh_terms^2", "diseases_mentioned"],
                "type": "best_fields"
            }
        },
        "sort": [
            {"_score": "desc"},
            {"pubdate": "desc"}
        ],
        "_source": ["pmid", "title", "authors", "pubdate", "journal", "doi"]
    }
    
    try:
        response = await asyncio.to_thread(
            client.search,
            index=INDEX_NAME,
            body=query
        )
        
        hits = response.get("hits", {}).get("hits", [])
        results = []
        
        for hit in hits:
            source = hit.get("_source", {})
            results.append({
                "pmid": source.get("pmid", "N/A"),
                "title": source.get("title", ""),
                "authors": source.get("authors", []),
                "pubdate": source.get("pubdate", ""),
                "source": source.get("journal", ""),
                "doi": source.get("doi", ""),
                "url": f"https://pubmed.ncbi.nlm.nih.gov/{source.get('pmid', '')}/",
            })
        
        logger.info(f"OpenSearch: Found {len(results)} general papers for '{disease_name}'")
        return results
        
    except Exception as e:
        logger.error(f"OpenSearch general search failed: {e}")
        return []


async def index_paper(paper: Dict[str, Any]) -> bool:
    """Index a single research paper into OpenSearch."""
    client = get_opensearch_client()
    
    try:
        doc_id = paper.get("pmid", paper.get("id"))
        await asyncio.to_thread(
            client.index,
            index=INDEX_NAME,
            id=doc_id,
            body=paper,
        )
        return True
    except Exception as e:
        logger.error(f"Failed to index paper: {e}")
        return False
