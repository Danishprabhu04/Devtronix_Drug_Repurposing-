#!/usr/bin/env python3
"""
Deploy DrugTrace Ranking Model to SageMaker Endpoint
=====================================================
Creates a real-time inference endpoint for drug candidate scoring.
"""

import os
import sys
import json
import tarfile
import tempfile
import boto3
from pathlib import Path

REGION = os.getenv("AWS_DEFAULT_REGION", "us-east-1")
ACCOUNT_ID = "388895253273"
ROLE_ARN = f"arn:aws:iam::{ACCOUNT_ID}:role/SageMakerExecutionRole"
S3_BUCKET = "drugtrace-data-lake"
MODEL_NAME = "drugtrace-ranking-model"
ENDPOINT_NAME = "drugtrace-ranking-endpoint"
ENDPOINT_CONFIG_NAME = "drugtrace-ranking-config"


def package_model():
    """Package the ranking model into a tar.gz for SageMaker."""
    print("📦 Packaging model artifacts...")
    
    model_dir = Path("aws/sagemaker")
    
    with tempfile.NamedTemporaryFile(suffix=".tar.gz", delete=False) as tmp:
        tar_path = tmp.name
    
    with tarfile.open(tar_path, "w:gz") as tar:
        # Add the ranking model code
        tar.add(model_dir / "ranking_model.py", arcname="ranking_model.py")
        
        # Add inference entry point
        inference_code = '''
import sys
sys.path.insert(0, "/opt/ml/model")
from ranking_model import model_fn, input_fn, predict_fn, output_fn
'''
        # Write inference.py to temp and add
        inference_path = model_dir / "inference.py"
        with open(inference_path, "w") as f:
            f.write(inference_code)
        tar.add(inference_path, arcname="code/inference.py")
        
        # Add requirements
        reqs = "numpy>=1.24.0\nscikit-learn>=1.3.0\njoblib>=1.3.0\n"
        reqs_path = model_dir / "requirements.txt"
        with open(reqs_path, "w") as f:
            f.write(reqs)
        tar.add(reqs_path, arcname="code/requirements.txt")
    
    print(f"✅ Model packaged: {tar_path}")
    return tar_path


def upload_to_s3(tar_path: str) -> str:
    """Upload model artifact to S3."""
    print("☁️  Uploading to S3...")
    
    s3 = boto3.client("s3", region_name=REGION)
    s3_key = f"model-artifacts/ranking-model/model.tar.gz"
    
    s3.upload_file(tar_path, S3_BUCKET, s3_key)
    
    model_url = f"s3://{S3_BUCKET}/{s3_key}"
    print(f"✅ Uploaded: {model_url}")
    return model_url


def create_model(model_url: str):
    """Create SageMaker model."""
    print("🤖 Creating SageMaker model...")
    
    sm = boto3.client("sagemaker", region_name=REGION)
    
    # Delete existing model if present
    try:
        sm.delete_model(ModelName=MODEL_NAME)
        print(f"   Deleted existing model: {MODEL_NAME}")
    except:
        pass
    
    sm.create_model(
        ModelName=MODEL_NAME,
        PrimaryContainer={
            "Image": f"683313688378.dkr.ecr.{REGION}.amazonaws.com/sagemaker-scikit-learn:1.2-1-cpu-py3",
            "ModelDataUrl": model_url,
            "Environment": {
                "SAGEMAKER_PROGRAM": "inference.py",
                "SAGEMAKER_SUBMIT_DIRECTORY": model_url,
            },
        },
        ExecutionRoleArn=ROLE_ARN,
    )
    
    print(f"✅ Model created: {MODEL_NAME}")


def create_endpoint_config():
    """Create SageMaker endpoint configuration."""
    print("⚙️  Creating endpoint configuration...")
    
    sm = boto3.client("sagemaker", region_name=REGION)
    
    # Delete existing config if present
    try:
        sm.delete_endpoint_config(EndpointConfigName=ENDPOINT_CONFIG_NAME)
        print(f"   Deleted existing config: {ENDPOINT_CONFIG_NAME}")
    except:
        pass
    
    sm.create_endpoint_config(
        EndpointConfigName=ENDPOINT_CONFIG_NAME,
        ProductionVariants=[
            {
                "VariantName": "primary",
                "ModelName": MODEL_NAME,
                "InstanceType": "ml.m5.large",
                "InitialInstanceCount": 1,
                "InitialVariantWeight": 1.0,
            }
        ],
    )
    
    print(f"✅ Endpoint config created: {ENDPOINT_CONFIG_NAME}")


def create_endpoint():
    """Create or update SageMaker endpoint."""
    print("🚀 Creating SageMaker endpoint...")
    
    sm = boto3.client("sagemaker", region_name=REGION)
    
    try:
        # Check if endpoint exists
        sm.describe_endpoint(EndpointName=ENDPOINT_NAME)
        # Update existing
        sm.update_endpoint(
            EndpointName=ENDPOINT_NAME,
            EndpointConfigName=ENDPOINT_CONFIG_NAME,
        )
        print(f"✅ Endpoint updated: {ENDPOINT_NAME}")
    except sm.exceptions.ClientError:
        # Create new
        sm.create_endpoint(
            EndpointName=ENDPOINT_NAME,
            EndpointConfigName=ENDPOINT_CONFIG_NAME,
        )
        print(f"✅ Endpoint created: {ENDPOINT_NAME}")
    
    print(f"\n⏳ Endpoint is deploying... (takes 5-10 minutes)")
    print(f"   Check status: aws sagemaker describe-endpoint --endpoint-name {ENDPOINT_NAME}")


def test_endpoint():
    """Test the deployed endpoint with sample data."""
    print("\n🧪 Testing endpoint...")
    
    runtime = boto3.client("sagemaker-runtime", region_name=REGION)
    
    test_payload = {
        "candidates": [
            {
                "drug_name": "Aspirin",
                "chembl_id": "CHEMBL25",
                "overlap_count": 5,
                "max_phase": 4,
                "all_genes": ["APP", "COX1"],
                "all_targets": ["Amyloid-beta precursor protein"],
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
        ],
        "contradiction_flags": "",
        "disease": "Alzheimer Disease",
    }
    
    try:
        response = runtime.invoke_endpoint(
            EndpointName=ENDPOINT_NAME,
            ContentType="application/json",
            Body=json.dumps(test_payload),
        )
        
        result = json.loads(response["Body"].read())
        
        print("\n✅ Endpoint response:")
        print(f"   Total candidates scored: {result['total']}")
        print(f"   Scoring method: {result['scoring_formula']['method']}")
        print(f"\n   Rankings:")
        for c in result["ranked_candidates"]:
            print(f"   #{c['rank']} {c['drug_name']}: {c['final_score']:.4f} ({c['confidence']})")
            print(f"       Evidence={c['evidence_score']:.2f} Safety={c['safety_score']:.2f} "
                  f"Provenance={c['provenance_score']:.2f} Clinical={c['clinical_score']:.2f}")
        
    except Exception as e:
        print(f"⚠️  Endpoint test failed (may still be deploying): {e}")


if __name__ == "__main__":
    print("=" * 80)
    print("DrugTrace SageMaker Ranking Endpoint Deployment")
    print("=" * 80)
    
    # Step 1: Package
    tar_path = package_model()
    
    # Step 2: Upload
    model_url = upload_to_s3(tar_path)
    
    # Step 3: Create model
    create_model(model_url)
    
    # Step 4: Create endpoint config
    create_endpoint_config()
    
    # Step 5: Deploy endpoint
    create_endpoint()
    
    # Step 6: Test (optional, may need to wait)
    if "--test" in sys.argv:
        test_endpoint()
    
    print("\n" + "=" * 80)
    print("✅ Deployment complete!")
    print("=" * 80)
    print(f"\nEndpoint: {ENDPOINT_NAME}")
    print(f"Region: {REGION}")
    print(f"Instance: ml.m5.large")
    print(f"\nTo invoke:")
    print(f"  aws sagemaker-runtime invoke-endpoint \\")
    print(f"    --endpoint-name {ENDPOINT_NAME} \\")
    print(f"    --content-type application/json \\")
    print(f"    --body file://test_payload.json \\")
    print(f"    output.json")
