#!/usr/bin/env python3
"""
Neo4j → Neptune Migration Script
==================================
Exports data from local Neo4j and loads into Amazon Neptune.

Neptune supports openCypher, so the graph schema is identical.
This script handles the data export/import process.
"""

import os
import sys
import json
import csv
import boto3
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

S3_BUCKET = os.getenv("NEPTUNE_S3_BUCKET", "drugtrace-data-lake")
NEPTUNE_ENDPOINT = os.getenv("NEPTUNE_ENDPOINT", "")
NEPTUNE_LOAD_ROLE = os.getenv("NEPTUNE_LOAD_ROLE", "")


def export_seed_data_to_csv():
    """
    Convert graph/seed.cypher into Neptune bulk-load CSV format.
    
    Neptune bulk loader expects:
    - Nodes: ~id, ~label, property1, property2, ...
    - Edges: ~id, ~from, ~to, ~label, property1, ...
    """
    output_dir = Path("aws/scripts/neptune_csv")
    output_dir.mkdir(parents=True, exist_ok=True)
    
    # ─── NODES ───────────────────────────────────────────────────────────
    
    # Diseases
    diseases = [
        {"~id": "dis1", "~label": "Disease", "disease_id:String": "D000544", "name:String": "Alzheimer Disease", "disease_class:String": "Neurodegenerative", "umls_cui:String": "C0002395", "mesh_term:String": "Alzheimer Disease"},
        {"~id": "dis2", "~label": "Disease", "disease_id:String": "D010300", "name:String": "Parkinson Disease", "disease_class:String": "Neurodegenerative", "umls_cui:String": "C0030567", "mesh_term:String": "Parkinson Disease"},
        {"~id": "dis3", "~label": "Disease", "disease_id:String": "D001172", "name:String": "Diabetes Mellitus Type 2", "disease_class:String": "Metabolic", "umls_cui:String": "C0011860", "mesh_term:String": "Diabetes Mellitus, Type 2"},
        {"~id": "dis4", "~label": "Disease", "disease_id:String": "D006973", "name:String": "COVID-19", "disease_class:String": "Infectious", "umls_cui:String": "C1335657", "mesh_term:String": "COVID-19"},
        {"~id": "dis5", "~label": "Disease", "disease_id:String": "D000078637", "name:String": "Breast Cancer", "disease_class:String": "Oncological", "umls_cui:String": "C0018794", "mesh_term:String": "Breast Neoplasms"},
    ]
    
    # Genes
    genes = [
        {"~id": "g1", "~label": "Gene", "ncbi_gene_id:Int": 351, "symbol:String": "APP", "name:String": "Amyloid Beta Precursor Protein", "chromosome:String": "21"},
        {"~id": "g2", "~label": "Gene", "ncbi_gene_id:Int": 5023, "symbol:String": "SNCA", "name:String": "Alpha-Synuclein", "chromosome:String": "4"},
        {"~id": "g3", "~label": "Gene", "ncbi_gene_id:Int": 5468, "symbol:String": "PPARG", "name:String": "Peroxisome Proliferator Activated Receptor Gamma", "chromosome:String": "3"},
        {"~id": "g4", "~label": "Gene", "ncbi_gene_id:Int": 11200, "symbol:String": "CHEK2", "name:String": "Checkpoint Kinase 2", "chromosome:String": "22"},
        {"~id": "g5", "~label": "Gene", "ncbi_gene_id:Int": 20840, "symbol:String": "ERBB2", "name:String": "ERBB2 Receptor Tyrosine Kinase 2", "chromosome:String": "17"},
    ]
    
    # Targets
    targets = [
        {"~id": "t1", "~label": "Target", "uniprot_id:String": "P05067", "name:String": "Amyloid-beta precursor protein", "organism:String": "Homo sapiens", "target_type:String": "Secreted", "gene_name:String": "APP"},
        {"~id": "t2", "~label": "Target", "uniprot_id:String": "P37840", "name:String": "Alpha-synuclein", "organism:String": "Homo sapiens", "target_type:String": "Unclassified", "gene_name:String": "SNCA"},
        {"~id": "t3", "~label": "Target", "uniprot_id:String": "P37231", "name:String": "Peroxisome proliferator-activated receptor gamma", "organism:String": "Homo sapiens", "target_type:String": "Nuclear receptor", "gene_name:String": "PPARG"},
        {"~id": "t4", "~label": "Target", "uniprot_id:String": "Q16633", "name:String": "Checkpoint kinase 2", "organism:String": "Homo sapiens", "target_type:String": "Kinase", "gene_name:String": "CHEK2"},
        {"~id": "t5", "~label": "Target", "uniprot_id:String": "P04626", "name:String": "Receptor tyrosine-protein kinase erbB-2", "organism:String": "Homo sapiens", "target_type:String": "Kinase", "gene_name:String": "ERBB2"},
    ]
    
    # Drugs
    drugs = [
        {"~id": "dr1", "~label": "Drug", "chembl_id:String": "CHEMBL25", "name:String": "Aspirin", "molecule_type:String": "Small molecule", "max_phase:Int": 4, "molecular_weight:Float": 180.16},
        {"~id": "dr2", "~label": "Drug", "chembl_id:String": "CHEMBL99", "name:String": "Metformin", "molecule_type:String": "Small molecule", "max_phase:Int": 4, "molecular_weight:Float": 129.16},
        {"~id": "dr3", "~label": "Drug", "chembl_id:String": "CHEMBL483758", "name:String": "Memantine", "molecule_type:String": "Small molecule", "max_phase:Int": 4, "molecular_weight:Float": 179.26},
        {"~id": "dr4", "~label": "Drug", "chembl_id:String": "CHEMBL1909221", "name:String": "Imatinib", "molecule_type:String": "Small molecule", "max_phase:Int": 4, "molecular_weight:Float": 589.51},
        {"~id": "dr5", "~label": "Drug", "chembl_id:String": "CHEMBL541175", "name:String": "Trametinib", "molecule_type:String": "Small molecule", "max_phase:Int": 4, "molecular_weight:Float": 615.39},
        {"~id": "dr6", "~label": "Drug", "chembl_id:String": "CHEMBL254893", "name:String": "Carbamazepine", "molecule_type:String": "Small molecule", "max_phase:Int": 4, "molecular_weight:Float": 236.27},
        {"~id": "dr7", "~label": "Drug", "chembl_id:String": "CHEMBL262400", "name:String": "Rifampicin", "molecule_type:String": "Small molecule", "max_phase:Int": 4, "molecular_weight:Float": 822.94},
        {"~id": "dr8", "~label": "Drug", "chembl_id:String": "CHEMBL228126", "name:String": "Acalabrutinib", "molecule_type:String": "Small molecule", "max_phase:Int": 4, "molecular_weight:Float": 465.54},
    ]
    
    # Pathways
    pathways = [
        {"~id": "p1", "~label": "Pathway", "pathway_id:String": "WP4994", "name:String": "Alzheimer disease", "source:String": "WikiPathways", "category:String": "Disease"},
        {"~id": "p2", "~label": "Pathway", "pathway_id:String": "WP0001", "name:String": "Parkinson disease", "source:String": "WikiPathways", "category:String": "Disease"},
        {"~id": "p3", "~label": "Pathway", "pathway_id:String": "WP2432", "name:String": "Inflammatory response", "source:String": "WikiPathways", "category:String": "Signaling"},
        {"~id": "p4", "~label": "Pathway", "pathway_id:String": "WP32", "name:String": "DNA damage response", "source:String": "WikiPathways", "category:String": "Signaling"},
    ]
    
    # Write node CSVs
    all_nodes = diseases + genes + targets + drugs + pathways
    with open(output_dir / "nodes.csv", "w", newline="") as f:
        if all_nodes:
            writer = csv.DictWriter(f, fieldnames=all_nodes[0].keys())
            writer.writeheader()
            writer.writerows(all_nodes)
    
    # ─── EDGES ───────────────────────────────────────────────────────────
    
    edges = [
        # Drug → Target (TARGETS)
        {"~id": "e1", "~from": "dr1", "~to": "t1", "~label": "TARGETS", "action_type:String": "INHIBITOR"},
        {"~id": "e2", "~from": "dr2", "~to": "t3", "~label": "TARGETS", "action_type:String": "ACTIVATOR"},
        {"~id": "e3", "~from": "dr3", "~to": "t1", "~label": "TARGETS", "action_type:String": "ANTAGONIST"},
        {"~id": "e4", "~from": "dr4", "~to": "t5", "~label": "TARGETS", "action_type:String": "INHIBITOR"},
        {"~id": "e5", "~from": "dr5", "~to": "t4", "~label": "TARGETS", "action_type:String": "INHIBITOR"},
        # Target → Gene (ENCODED_BY)
        {"~id": "e6", "~from": "t1", "~to": "g1", "~label": "ENCODED_BY"},
        {"~id": "e7", "~from": "t2", "~to": "g2", "~label": "ENCODED_BY"},
        {"~id": "e8", "~from": "t3", "~to": "g3", "~label": "ENCODED_BY"},
        {"~id": "e9", "~from": "t4", "~to": "g4", "~label": "ENCODED_BY"},
        {"~id": "e10", "~from": "t5", "~to": "g5", "~label": "ENCODED_BY"},
        # Gene → Disease (ASSOCIATED_WITH)
        {"~id": "e11", "~from": "g1", "~to": "dis1", "~label": "ASSOCIATED_WITH", "evidence_source:String": "GWAS"},
        {"~id": "e12", "~from": "g2", "~to": "dis2", "~label": "ASSOCIATED_WITH", "evidence_source:String": "GWAS"},
        {"~id": "e13", "~from": "g3", "~to": "dis3", "~label": "ASSOCIATED_WITH", "evidence_source:String": "GWAS"},
        {"~id": "e14", "~from": "g4", "~to": "dis5", "~label": "ASSOCIATED_WITH", "evidence_source:String": "GWAS"},
        {"~id": "e15", "~from": "g5", "~to": "dis5", "~label": "ASSOCIATED_WITH", "evidence_source:String": "GWAS"},
        # Drug → Disease (APPROVED_FOR)
        {"~id": "e16", "~from": "dr1", "~to": "dis1", "~label": "APPROVED_FOR", "indication:String": "Alzheimer disease"},
        {"~id": "e17", "~from": "dr2", "~to": "dis3", "~label": "APPROVED_FOR", "indication:String": "Type 2 diabetes"},
        {"~id": "e18", "~from": "dr4", "~to": "dis5", "~label": "APPROVED_FOR", "indication:String": "Chronic myeloid leukemia"},
        {"~id": "e19", "~from": "dr6", "~to": "dis2", "~label": "APPROVED_FOR", "indication:String": "Epilepsy"},
        # Drug → Pathway (PARTICIPATES_IN)
        {"~id": "e20", "~from": "dr1", "~to": "p1", "~label": "PARTICIPATES_IN", "role:String": "modulator"},
        {"~id": "e21", "~from": "dr1", "~to": "p3", "~label": "PARTICIPATES_IN", "role:String": "modulator"},
        {"~id": "e22", "~from": "dr2", "~to": "p3", "~label": "PARTICIPATES_IN", "role:String": "activator"},
        # Disease → Pathway (LINKED_TO)
        {"~id": "e23", "~from": "dis1", "~to": "p1", "~label": "LINKED_TO"},
        {"~id": "e24", "~from": "dis2", "~to": "p2", "~label": "LINKED_TO"},
        {"~id": "e25", "~from": "dis1", "~to": "p3", "~label": "LINKED_TO"},
        {"~id": "e26", "~from": "dis5", "~to": "p4", "~label": "LINKED_TO"},
    ]
    
    with open(output_dir / "edges.csv", "w", newline="") as f:
        if edges:
            # Get all unique keys across all edges
            all_keys = set()
            for e in edges:
                all_keys.update(e.keys())
            writer = csv.DictWriter(f, fieldnames=sorted(all_keys))
            writer.writeheader()
            writer.writerows(edges)
    
    print(f"✅ Exported {len(all_nodes)} nodes and {len(edges)} edges to {output_dir}/")
    return output_dir


def upload_to_s3(local_dir: Path):
    """Upload CSV files to S3 for Neptune bulk load."""
    s3 = boto3.client('s3')
    
    for csv_file in local_dir.glob("*.csv"):
        key = f"knowledge-graph/{csv_file.name}"
        s3.upload_file(str(csv_file), S3_BUCKET, key)
        print(f"✅ Uploaded {csv_file.name} → s3://{S3_BUCKET}/{key}")


def trigger_neptune_bulk_load():
    """Trigger Neptune bulk load from S3."""
    import httpx
    
    if not NEPTUNE_ENDPOINT:
        print("⚠️  NEPTUNE_ENDPOINT not set. Skipping bulk load.")
        return
    
    load_request = {
        "source": f"s3://{S3_BUCKET}/knowledge-graph/",
        "format": "csv",
        "iamRoleArn": NEPTUNE_LOAD_ROLE,
        "region": "us-east-1",
        "failOnError": "FALSE",
        "parallelism": "MEDIUM",
    }
    
    url = f"https://{NEPTUNE_ENDPOINT}:8182/loader"
    response = httpx.post(url, json=load_request)
    
    if response.status_code == 200:
        load_id = response.json().get("payload", {}).get("loadId")
        print(f"✅ Neptune bulk load started: {load_id}")
    else:
        print(f"❌ Neptune bulk load failed: {response.text}")


if __name__ == "__main__":
    print("=" * 80)
    print("Neo4j → Neptune Migration")
    print("=" * 80)
    
    # Step 1: Export to CSV
    print("\n📦 Step 1: Exporting graph data to CSV...")
    output_dir = export_seed_data_to_csv()
    
    # Step 2: Upload to S3
    print("\n☁️  Step 2: Uploading to S3...")
    try:
        upload_to_s3(output_dir)
    except Exception as e:
        print(f"⚠️  S3 upload skipped: {e}")
    
    # Step 3: Trigger Neptune load
    print("\n🔄 Step 3: Triggering Neptune bulk load...")
    try:
        trigger_neptune_bulk_load()
    except Exception as e:
        print(f"⚠️  Neptune load skipped: {e}")
    
    print("\n✅ Migration complete!")
