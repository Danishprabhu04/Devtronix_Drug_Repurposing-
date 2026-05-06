"""
Bedrock Client — Replaces NVIDIA NIM / Groq
=============================================
Uses Claude Opus 4.6 via Amazon Bedrock with Guardrails
for hallucination prevention.

This is the AWS replacement for:
- backend/services/nvidia_client.py
- backend/services/groq_client.py
"""

import json
import boto3
import asyncio
from typing import Optional
from loguru import logger

# Initialize Bedrock client
_bedrock_client = None
_guardrail_id = None
_guardrail_version = "DRAFT"


def get_bedrock_client():
    """Get or create Bedrock runtime client."""
    global _bedrock_client
    if _bedrock_client is None:
        _bedrock_client = boto3.client(
            'bedrock-runtime',
            region_name='us-east-1'
        )
        logger.info("Bedrock client initialized (Claude Opus 4.6)")
    return _bedrock_client


def set_guardrail(guardrail_id: str, version: str = "DRAFT"):
    """Configure Bedrock Guardrails for hallucination prevention."""
    global _guardrail_id, _guardrail_version
    _guardrail_id = guardrail_id
    _guardrail_version = version
    logger.info(f"Guardrail configured: {guardrail_id} v{version}")


async def invoke_with_prompt(
    system_prompt: str,
    user_prompt: str,
    max_retries: int = 3,
    timeout: float = 60.0,
    max_tokens: int = 4096,
    temperature: float = 0.2,
) -> str:
    """
    Invoke Claude Opus 4.6 via Bedrock with Guardrails.
    
    This is a drop-in replacement for the NVIDIA/Groq invoke_with_prompt.
    
    Args:
        system_prompt: System instructions for the model
        user_prompt: User message/query
        max_retries: Number of retry attempts
        timeout: Request timeout in seconds
        max_tokens: Maximum response tokens
        temperature: Sampling temperature (0.0 = deterministic)
    
    Returns:
        Model response text
    """
    bedrock = get_bedrock_client()
    
    # Build request body
    request_body = {
        "anthropic_version": "bedrock-2023-05-31",
        "max_tokens": max_tokens,
        "temperature": temperature,
        "system": system_prompt,
        "messages": [
            {
                "role": "user",
                "content": user_prompt
            }
        ]
    }
    
    # Build invoke parameters
    invoke_params = {
        "modelId": "anthropic.claude-opus-4-6-20250514",
        "body": json.dumps(request_body),
        "contentType": "application/json",
        "accept": "application/json",
    }
    
    # Add Guardrails if configured (hallucination prevention)
    if _guardrail_id:
        invoke_params["guardrailIdentifier"] = _guardrail_id
        invoke_params["guardrailVersion"] = _guardrail_version
    
    for attempt in range(max_retries):
        try:
            # Run synchronous boto3 call in thread pool
            response = await asyncio.wait_for(
                asyncio.to_thread(
                    bedrock.invoke_model,
                    **invoke_params
                ),
                timeout=timeout
            )
            
            # Parse response
            response_body = json.loads(response['body'].read())
            
            # Check for guardrail intervention
            if response_body.get('stop_reason') == 'guardrail_intervened':
                logger.warning("Bedrock Guardrail intervened — response blocked")
                # Return a safe fallback
                return json.dumps({
                    "error": "Response blocked by safety guardrail",
                    "reason": "Content did not meet grounding/relevance thresholds"
                })
            
            # Extract text content
            content = response_body.get('content', [])
            if content and isinstance(content, list):
                text = content[0].get('text', '')
                logger.info(f"Bedrock response received ({len(text)} chars)")
                return text
            
            logger.warning("Empty response from Bedrock")
            return ""
            
        except asyncio.TimeoutError:
            logger.warning(f"Bedrock timeout on attempt {attempt + 1}/{max_retries}")
            if attempt < max_retries - 1:
                await asyncio.sleep(2 ** (attempt + 1))
                continue
            raise Exception(f"Bedrock timed out after {max_retries} attempts")
            
        except Exception as e:
            error_msg = str(e)
            
            # Handle throttling
            if "ThrottlingException" in error_msg and attempt < max_retries - 1:
                wait_time = 2 ** (attempt + 2)
                logger.warning(f"Bedrock throttled. Retry {attempt + 1}/{max_retries} in {wait_time}s")
                await asyncio.sleep(wait_time)
                continue
            
            # Handle model not available
            if "ModelNotReadyException" in error_msg and attempt < max_retries - 1:
                logger.warning("Model warming up, retrying...")
                await asyncio.sleep(5)
                continue
            
            logger.error(f"Bedrock invocation failed: {e}")
            raise


async def test_bedrock_connection() -> bool:
    """Test Bedrock connectivity."""
    try:
        response = await invoke_with_prompt(
            system_prompt="You are a test assistant.",
            user_prompt="Say 'connected' and nothing else.",
            max_tokens=10,
            timeout=15.0,
        )
        return "connected" in response.lower()
    except Exception as e:
        logger.error(f"Bedrock connection test failed: {e}")
        return False
