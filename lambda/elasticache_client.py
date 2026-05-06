"""
ElastiCache (Redis) Client — Agent Temp Memory
================================================
Provides shared state between Lambda invocations using AWS ElastiCache Redis.
Each agent reads/writes to Redis so the KG Agent can accumulate all results.
"""

import os
import json
import time
import redis
from typing import Optional, Dict, Any, List
from loguru import logger

REDIS_HOST = os.getenv("ELASTICACHE_ENDPOINT", "")
REDIS_PORT = int(os.getenv("ELASTICACHE_PORT", "6379"))

SESSION_TTL = 3600
CACHE_TTL = 86400

_redis_client = None


def get_redis() -> redis.Redis:
    """Get or create Redis connection."""
    global _redis_client
    if _redis_client is None:
        if not REDIS_HOST:
            logger.warning("ELASTICACHE_ENDPOINT not set — using mock mode")
            return None
        _redis_client = redis.Redis(
            host=REDIS_HOST,
            port=REDIS_PORT,
            decode_responses=True,
            socket_timeout=5,
            socket_connect_timeout=5,
            retry_on_timeout=True,
        )
        logger.info(f"ElastiCache connected: {REDIS_HOST}:{REDIS_PORT}")
    return _redis_client


# In-memory fallback when Redis is not available (for testing)
_memory_store: Dict[str, Any] = {}


def _get(key: str) -> Optional[str]:
    r = get_redis()
    if r:
        return r.get(key)
    return _memory_store.get(key)


def _set(key: str, value: str, ttl: int = SESSION_TTL):
    r = get_redis()
    if r:
        r.set(key, value, ex=ttl)
    else:
        _memory_store[key] = value


def _hset(key: str, field: str, value: str):
    r = get_redis()
    if r:
        r.hset(key, field, value)
    else:
        if key not in _memory_store:
            _memory_store[key] = {}
        _memory_store[key][field] = value


def _hgetall(key: str) -> Dict[str, str]:
    r = get_redis()
    if r:
        return r.hgetall(key)
    return _memory_store.get(key, {})


def _rpush(key: str, value: str):
    r = get_redis()
    if r:
        r.rpush(key, value)
        r.expire(key, SESSION_TTL)
    else:
        if key not in _memory_store:
            _memory_store[key] = []
        _memory_store[key].append(value)


def _lrange(key: str, start: int, end: int) -> List[str]:
    r = get_redis()
    if r:
        return r.lrange(key, start, end)
    data = _memory_store.get(key, [])
    return data[start:] if end == -1 else data[start:end+1]


# ═══════════════════════════════════════════════════════════════════════════
# SESSION MANAGEMENT
# ═══════════════════════════════════════════════════════════════════════════

def create_session(query_id: str, disease: str, umls_cui: str = "", mesh_term: str = "") -> bool:
    """Create a new pipeline session."""
    key = f"session:{query_id}:state"
    data = {
        "query_id": query_id,
        "disease": disease,
        "umls_cui": umls_cui,
        "mesh_term": mesh_term,
        "state": "initializing",
        "agents_completed": json.dumps([]),
        "timestamp_start": str(int(time.time())),
    }
    for field, value in data.items():
        _hset(key, field, value)
    r = get_redis()
    if r:
        r.expire(key, SESSION_TTL)
    logger.info(f"Session created: {query_id}")
    return True


def get_session_state(query_id: str) -> Optional[Dict[str, Any]]:
    """Get current session state."""
    data = _hgetall(f"session:{query_id}:state")
    if data and "agents_completed" in data:
        data["agents_completed"] = json.loads(data["agents_completed"])
    return data if data else None


def update_session_state(query_id: str, state: str, agent_completed: str = None):
    """Update session state."""
    key = f"session:{query_id}:state"
    _hset(key, "state", state)
    if agent_completed:
        raw = _hgetall(key).get("agents_completed", "[]")
        completed = json.loads(raw) if isinstance(raw, str) else raw
        if agent_completed not in completed:
            completed.append(agent_completed)
        _hset(key, "agents_completed", json.dumps(completed))


# ═══════════════════════════════════════════════════════════════════════════
# AGENT OUTPUT STORAGE
# ═══════════════════════════════════════════════════════════════════════════

def store_agent_output(query_id: str, agent_name: str, output: Dict[str, Any]) -> bool:
    """Store an agent's output."""
    _set(f"session:{query_id}:{agent_name}", json.dumps(output, default=str), SESSION_TTL)
    update_session_state(query_id, f"{agent_name}_complete", agent_name)
    logger.info(f"Stored output for {agent_name}")
    return True


def get_agent_output(query_id: str, agent_name: str) -> Optional[Dict[str, Any]]:
    """Retrieve an agent's output."""
    data = _get(f"session:{query_id}:{agent_name}")
    return json.loads(data) if data else None


def get_all_agent_outputs(query_id: str) -> Dict[str, Any]:
    """Retrieve ALL agent outputs."""
    agents = ["literature", "hypothesis", "contradiction", "regulatory", "ranking"]
    outputs = {}
    for agent in agents:
        output = get_agent_output(query_id, agent)
        if output:
            outputs[agent] = output
    logger.info(f"Retrieved {len(outputs)}/{len(agents)} agent outputs")
    return outputs


# ═══════════════════════════════════════════════════════════════════════════
# KG AGENT BUFFER
# ═══════════════════════════════════════════════════════════════════════════

def store_kg_buffer(query_id: str, buffer_data: Dict[str, Any]) -> bool:
    _set(f"session:{query_id}:kg_buffer", json.dumps(buffer_data, default=str), SESSION_TTL)
    return True


def get_kg_buffer(query_id: str) -> Optional[Dict[str, Any]]:
    data = _get(f"session:{query_id}:kg_buffer")
    return json.loads(data) if data else None


# ═══════════════════════════════════════════════════════════════════════════
# PROGRESS & FINAL OUTPUT
# ═══════════════════════════════════════════════════════════════════════════

def push_progress_event(query_id: str, event: Dict[str, Any]) -> bool:
    _rpush(f"session:{query_id}:progress", json.dumps(event, default=str))
    return True


def get_progress_events(query_id: str, start: int = 0) -> List[Dict[str, Any]]:
    events = _lrange(f"session:{query_id}:progress", start, -1)
    return [json.loads(e) if isinstance(e, str) else e for e in events]


def store_final_output(query_id: str, output: Dict[str, Any]) -> bool:
    _set(f"session:{query_id}:final_output", json.dumps(output, default=str), CACHE_TTL)
    update_session_state(query_id, "complete")
    return True


def get_final_output(query_id: str) -> Optional[Dict[str, Any]]:
    data = _get(f"session:{query_id}:final_output")
    return json.loads(data) if data else None


def get_cached_result(disease: str) -> Optional[Dict[str, Any]]:
    data = _get(f"cache:disease:{disease.lower().strip()}")
    return json.loads(data) if data else None


def cache_result(disease: str, output: Dict[str, Any]) -> bool:
    _set(f"cache:disease:{disease.lower().strip()}", json.dumps(output, default=str), CACHE_TTL)
    return True
