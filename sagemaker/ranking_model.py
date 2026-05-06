"""
DrugTrace Ranking Model — SageMaker Endpoint
==============================================
ML-based drug repurposing candidate scoring model.

This replaces the formula-based ranking in backend/agents/ranking_agent.py
with a trained ML model deployed on SageMaker.

Scoring Formula (preserved as features):
  Final = (0.35 × Evidence) + (0.25 × Safety) + (0.20 × Provenance) + (0.20 × Clinical)

The ML model learns optimal weights from historical outcomes.
"""

import json
import math
import numpy as np
from typing import List, Dict, Any


# ═══════════════════════════════════════════════════════════════════════════
# FEATURE EXTRACTION
# ═══════════════════════════════════════════════════════════════════════════

class DrugFeatureExtractor:
    """Extract numerical features from drug candidate data for ML scoring."""
    
    # Molecule type encoding
    MOLECULE_ENCODING = {
        "Small molecule": 1.0,
        "Protein": 0.85,
        "Antibody": 0.90,
        "Oligonucleotide": 0.75,
        "Mineral supplement": 0.50,
        "Vitamin": 0.45,
        "Gene therapy": 0.80,
        "Cell therapy": 0.80,
    }
    
    # Source encoding
    SOURCE_ENCODING = {
        "Neo4j": 1.0,
        "Neptune": 1.0,
        "DisGeNET": 0.7,
        "OpenTargets": 0.8,
        "ChEMBL": 0.9,
    }
    
    def extract(self, candidate: Dict[str, Any]) -> np.ndarray:
        """
        Extract feature vector from a single candidate.
        
        Returns 15-dimensional feature vector:
        [0]  overlap_count (log-scaled)
        [1]  max_phase (0-4)
        [2]  num_genes
        [3]  num_targets
        [4]  literature_count
        [5]  approved_for_disease (binary)
        [6]  gene_disease_strength
        [7]  pathway_overlap_score
        [8]  source_weight
        [9]  molecule_type_weight
        [10] has_black_box_warning (binary)
        [11] has_safety_warning (binary)
        [12] diversity_score (genes + targets)
        [13] overlap_factor (log2 normalized)
        [14] phase_advancement_score
        """
        overlap_count = candidate.get("overlap_count", 1)
        max_phase = candidate.get("max_phase", 0)
        num_genes = len(candidate.get("all_genes", [candidate.get("gene_symbol", "")]))
        num_targets = len(candidate.get("all_targets", [candidate.get("target", "")]))
        lit_count = candidate.get("literature_count", 0)
        approved = 1.0 if candidate.get("approved_for_disease", False) else 0.0
        gene_disease_strength = candidate.get("gene_disease_strength", 0.3)
        pathway_overlap = candidate.get("pathway_overlap_score", 0.2)
        source = candidate.get("source", "Neo4j")
        molecule_type = candidate.get("molecule_type", "Small molecule")
        
        # Safety flags
        safety_flags = candidate.get("safety_flags_detail", [])
        has_black_box = 1.0 if any(f.get("type") == "black_box" for f in safety_flags) else 0.0
        has_warning = 1.0 if any(f.get("type") == "warning" for f in safety_flags) else 0.0
        
        # Derived features
        source_weight = self.SOURCE_ENCODING.get(source, 0.5)
        molecule_weight = self.MOLECULE_ENCODING.get(molecule_type, 0.5)
        diversity_score = min((num_genes + num_targets) / 10.0, 1.0)
        overlap_factor = math.log2(max(overlap_count, 1) + 1) / math.log2(20)
        phase_advancement = min(0.15 + (max_phase * 0.2125), 0.85)
        
        return np.array([
            math.log2(max(overlap_count, 1) + 1),  # [0] log-scaled overlap
            max_phase,                               # [1] clinical phase
            num_genes,                               # [2] gene count
            num_targets,                             # [3] target count
            min(lit_count, 50),                      # [4] literature (capped)
            approved,                                # [5] approved binary
            gene_disease_strength,                   # [6] gene-disease strength
            pathway_overlap,                         # [7] pathway overlap
            source_weight,                           # [8] source quality
            molecule_weight,                         # [9] molecule type
            has_black_box,                           # [10] black box flag
            has_warning,                             # [11] warning flag
            diversity_score,                         # [12] diversity
            overlap_factor,                          # [13] normalized overlap
            phase_advancement,                       # [14] phase score
        ], dtype=np.float32)
    
    def extract_batch(self, candidates: List[Dict[str, Any]]) -> np.ndarray:
        """Extract features for multiple candidates."""
        return np.array([self.extract(c) for c in candidates])


# ═══════════════════════════════════════════════════════════════════════════
# SCORING MODEL
# ═══════════════════════════════════════════════════════════════════════════

class DrugRankingModel:
    """
    Drug repurposing ranking model.
    
    Uses a hybrid approach:
    1. Formula-based scoring (deterministic, interpretable)
    2. ML-based adjustment (learned from outcomes)
    
    The formula scores are computed first, then the ML model
    can adjust weights based on learned patterns.
    """
    
    def __init__(self):
        self.feature_extractor = DrugFeatureExtractor()
        self.ml_model = None  # Will be loaded from model artifact
        self.use_ml = False   # Toggle ML vs formula
    
    def load_model(self, model_path: str):
        """Load trained ML model from file."""
        try:
            import joblib
            self.ml_model = joblib.load(model_path)
            self.use_ml = True
        except Exception as e:
            print(f"ML model not available, using formula: {e}")
            self.use_ml = False
    
    def compute_evidence_score(self, candidate: Dict[str, Any]) -> float:
        """
        Evidence Score Formula:
        Base = 0.35 + (overlap_factor × 0.4) + diversity_bonus
        Evidence = min(Base × source_weight + 0.1, 0.98)
        """
        overlap_count = candidate.get("overlap_count", 1)
        num_genes = len(candidate.get("all_genes", ["N/A"]))
        num_targets = len(candidate.get("all_targets", ["N/A"]))
        source = candidate.get("source", "Neo4j")
        
        source_weight = 1.0 if source in ("Neo4j", "Neptune") else 0.7
        overlap_factor = math.log2(max(overlap_count, 1) + 1) / math.log2(20)
        diversity_bonus = min(0.1 * (num_genes + num_targets - 2), 0.2) if (num_genes + num_targets) > 2 else 0
        
        ev_base = 0.35 + (overlap_factor * 0.4) + diversity_bonus
        return round(min(ev_base * source_weight + 0.1, 0.98), 4)
    
    def compute_safety_score(self, candidate: Dict[str, Any], contradiction_flags: str = "") -> float:
        """
        Safety Score Formula:
        Base = 0.90 (default)
        Approved: 0.94
        Black-box: 0.15
        Warning: 0.50
        Clean: 0.88 + (0.02 × min(phase/4, 1))
        """
        drug_name = candidate.get("drug_name", "").lower()
        phase = candidate.get("max_phase", 0)
        approved = candidate.get("approved_for_disease", False)
        contradiction_str = contradiction_flags.lower()
        
        if approved:
            return 0.94
        
        if drug_name in contradiction_str:
            if any(term in contradiction_str for term in ["black box", "contraindicated"]):
                return 0.15
            elif any(term in contradiction_str for term in ["warning", "adverse", "hepatic", "renal", "toxicity"]):
                return 0.50
            else:
                return 0.70
        
        return round(0.88 + (0.02 * min(phase / 4, 1)), 4)
    
    def compute_provenance_score(self, candidate: Dict[str, Any], max_lit_count: int = 1) -> float:
        """
        Provenance Score Formula:
        If lit_count > 0: 0.75 + (0.20 × min(lit_count / max_lit_count, 1.0))
        If mentioned in literature: 0.70
        Otherwise: 0.55
        """
        lit_count = candidate.get("literature_count", 0)
        
        if lit_count > 0:
            return round(0.75 + (0.20 * min(lit_count / max(max_lit_count, 1), 1.0)), 4)
        
        # Check if drug is mentioned anywhere in literature evidence
        if candidate.get("has_literature_mention", False):
            return 0.70
        
        return 0.55
    
    def compute_clinical_score(self, candidate: Dict[str, Any]) -> float:
        """
        Clinical Score Formula:
        Phase_Score = min(0.15 + (phase × 0.2125), 0.85)
        Phase_Bonus = 0.05 if phase >= 3
        Gene_Bonus = min(0.03 × (num_genes - 1), 0.1)
        Clinical = min(Phase_Score + Phase_Bonus + Gene_Bonus, 0.95)
        """
        phase = candidate.get("max_phase", 0)
        num_genes = len(candidate.get("all_genes", ["N/A"]))
        
        phase_score = min(0.15 + (phase * 0.2125), 0.85)
        phase_bonus = 0.05 if phase >= 3 else 0.0
        gene_bonus = min(0.03 * (num_genes - 1), 0.1) if num_genes > 1 else 0
        
        return round(min(phase_score + phase_bonus + gene_bonus, 0.95), 4)
    
    def compute_final_score(self, candidate: Dict[str, Any], contradiction_flags: str = "", max_lit_count: int = 1) -> Dict[str, Any]:
        """
        Final Score Formula:
        Final = (0.35 × Evidence) + (0.25 × Safety) + (0.20 × Provenance) + (0.20 × Clinical)
        
        Returns full score breakdown for transparency.
        """
        evidence = self.compute_evidence_score(candidate)
        safety = self.compute_safety_score(candidate, contradiction_flags)
        provenance = self.compute_provenance_score(candidate, max_lit_count)
        clinical = self.compute_clinical_score(candidate)
        
        # Weighted combination
        final = (evidence * 0.35) + (safety * 0.25) + (provenance * 0.20) + (clinical * 0.20)
        
        # If ML model is available, use it to adjust
        if self.use_ml and self.ml_model is not None:
            features = self.feature_extractor.extract(candidate)
            ml_score = self.ml_model.predict(features.reshape(1, -1))[0]
            # Blend: 60% formula + 40% ML
            final = (final * 0.6) + (ml_score * 0.4)
        
        # Confidence tier
        if final >= 0.80:
            confidence = "High"
        elif final >= 0.60:
            confidence = "Moderate"
        else:
            confidence = "Low"
        
        return {
            "final_score": round(final, 4),
            "evidence_score": evidence,
            "safety_score": safety,
            "provenance_score": provenance,
            "clinical_score": clinical,
            "confidence": confidence,
            "scoring_method": "ml_hybrid" if self.use_ml else "formula",
            "score_breakdown": {
                "evidence": {
                    "score": evidence,
                    "weight": 0.35,
                    "weighted": round(evidence * 0.35, 4),
                },
                "safety": {
                    "score": safety,
                    "weight": 0.25,
                    "weighted": round(safety * 0.25, 4),
                },
                "provenance": {
                    "score": provenance,
                    "weight": 0.20,
                    "weighted": round(provenance * 0.20, 4),
                },
                "clinical": {
                    "score": clinical,
                    "weight": 0.20,
                    "weighted": round(clinical * 0.20, 4),
                },
            },
            "formula": "Final = (0.35 × Evidence) + (0.25 × Safety) + (0.20 × Provenance) + (0.20 × Clinical)",
        }
    
    def rank_candidates(self, candidates: List[Dict[str, Any]], contradiction_flags: str = "") -> List[Dict[str, Any]]:
        """
        Score and rank all candidates.
        
        Args:
            candidates: List of drug candidate dicts
            contradiction_flags: Safety/contradiction data string
        
        Returns:
            Sorted list with scores and rankings
        """
        # Compute max literature count for normalization
        max_lit = max((c.get("literature_count", 0) for c in candidates), default=1)
        
        scored = []
        for candidate in candidates:
            scores = self.compute_final_score(candidate, contradiction_flags, max_lit)
            scored.append({
                **candidate,
                **scores,
            })
        
        # Sort by final_score descending
        scored.sort(key=lambda x: x["final_score"], reverse=True)
        
        # Assign ranks
        for i, item in enumerate(scored):
            item["rank"] = i + 1
        
        return scored


# ═══════════════════════════════════════════════════════════════════════════
# SAGEMAKER INFERENCE HANDLER
# ═══════════════════════════════════════════════════════════════════════════

# Global model instance (loaded once per container)
_model = None


def model_fn(model_dir: str):
    """
    SageMaker model loading function.
    Called once when the endpoint container starts.
    """
    global _model
    _model = DrugRankingModel()
    
    # Try to load trained ML model
    import os
    ml_model_path = os.path.join(model_dir, "ml_model.joblib")
    if os.path.exists(ml_model_path):
        _model.load_model(ml_model_path)
        print(f"✅ Loaded ML model from {ml_model_path}")
    else:
        print("ℹ️  No ML model found, using formula-based scoring")
    
    return _model


def input_fn(request_body: str, content_type: str = "application/json"):
    """
    SageMaker input deserialization.
    Parses incoming JSON request.
    """
    if content_type == "application/json":
        data = json.loads(request_body)
        return data
    raise ValueError(f"Unsupported content type: {content_type}")


def predict_fn(input_data: dict, model: DrugRankingModel):
    """
    SageMaker prediction function.
    Scores and ranks drug candidates.
    
    Input format:
    {
        "candidates": [...],
        "contradiction_flags": "...",
        "disease": "Alzheimer Disease"
    }
    """
    candidates = input_data.get("candidates", [])
    contradiction_flags = input_data.get("contradiction_flags", "")
    
    if not candidates:
        return {"ranked_candidates": [], "total": 0}
    
    ranked = model.rank_candidates(candidates, contradiction_flags)
    
    return {
        "ranked_candidates": ranked,
        "total": len(ranked),
        "scoring_formula": {
            "formula": "Final = (0.35 × Evidence) + (0.25 × Safety) + (0.20 × Provenance) + (0.20 × Clinical)",
            "weights": {"evidence": 0.35, "safety": 0.25, "provenance": 0.20, "clinical": 0.20},
            "method": "ml_hybrid" if model.use_ml else "formula",
        },
    }


def output_fn(prediction: dict, accept: str = "application/json"):
    """
    SageMaker output serialization.
    Returns JSON response.
    """
    if accept == "application/json":
        return json.dumps(prediction), "application/json"
    raise ValueError(f"Unsupported accept type: {accept}")


# ═══════════════════════════════════════════════════════════════════════════
# LAMBDA HANDLER (Alternative to SageMaker)
# ═══════════════════════════════════════════════════════════════════════════

def lambda_handler(event, context):
    """
    AWS Lambda handler for ranking.
    Use this if deploying as Lambda instead of SageMaker endpoint.
    """
    global _model
    if _model is None:
        _model = DrugRankingModel()
    
    # Parse input
    if isinstance(event.get("body"), str):
        input_data = json.loads(event["body"])
    else:
        input_data = event
    
    # Score candidates
    result = predict_fn(input_data, _model)
    
    return {
        "statusCode": 200,
        "body": json.dumps(result),
        "headers": {"Content-Type": "application/json"},
    }
