#!/bin/bash
# ═══════════════════════════════════════════════════════════════════════════
# DrugTrace AWS Deployment Script
# ═══════════════════════════════════════════════════════════════════════════
set -e

echo "═══════════════════════════════════════════════════════════════════════════"
echo "🚀 DrugTrace AWS Deployment"
echo "═══════════════════════════════════════════════════════════════════════════"

# Load credentials
export $(grep -v '^#' .aws_credentials | xargs)

REGION="us-east-1"
ACCOUNT_ID="388895253273"
ROLE_ARN="arn:aws:iam::${ACCOUNT_ID}:role/WSParticipantRole"
S3_BUCKET="drugtrace-data-${ACCOUNT_ID}"
LAMBDA_PREFIX="drugtrace"

echo ""
echo "Region:     $REGION"
echo "Account:    $ACCOUNT_ID"
echo "Role:       $ROLE_ARN"
echo "S3 Bucket:  $S3_BUCKET"
echo ""

# ─── Step 1: Create S3 Bucket ────────────────────────────────────────────
echo "═══ Step 1: Creating S3 Bucket ═══"
aws s3 mb "s3://${S3_BUCKET}" --region $REGION 2>/dev/null || echo "Bucket already exists"
echo "✅ S3 bucket ready: ${S3_BUCKET}"

# ─── Step 2: Package Lambda Functions ─────────────────────────────────────
echo ""
echo "═══ Step 2: Packaging Lambda Functions ═══"

DEPLOY_DIR="/tmp/drugtrace-deploy"
rm -rf $DEPLOY_DIR
mkdir -p $DEPLOY_DIR

# Package each Lambda function
package_lambda() {
    local func_name=$1
    local source_files=$2
    local zip_file="${DEPLOY_DIR}/${func_name}.zip"
    
    echo "  📦 Packaging ${func_name}..."
    
    local pkg_dir="${DEPLOY_DIR}/${func_name}_pkg"
    mkdir -p $pkg_dir
    
    # Copy source files
    for f in $source_files; do
        cp "aws/lambda/${f}" "$pkg_dir/" 2>/dev/null || true
    done
    
    # Create zip
    (cd $pkg_dir && zip -r "$zip_file" . -x "*.pyc" "__pycache__/*") > /dev/null
    
    echo "  ✅ ${func_name}.zip ($(du -h $zip_file | cut -f1))"
}

# Package all functions
package_lambda "kg-init" "kg_agent_v2.py bedrock_client.py neptune_client.py elasticache_client.py"
package_lambda "literature-v2" "literature_agent_v2.py bedrock_client.py neptune_client.py opensearch_client.py elasticache_client.py"
package_lambda "hypothesis-v2" "bedrock_client.py elasticache_client.py"
package_lambda "contradiction-v2" "bedrock_client.py elasticache_client.py"
package_lambda "regulatory-v2" "bedrock_client.py elasticache_client.py"
package_lambda "ranking-v2" "elasticache_client.py"
package_lambda "kg-finalize" "kg_agent_v2.py bedrock_client.py neptune_client.py elasticache_client.py"

echo ""
echo "═══ Step 3: Deploying Lambda Functions ═══"

deploy_lambda() {
    local func_name="${LAMBDA_PREFIX}-${1}"
    local zip_file="${DEPLOY_DIR}/${1}.zip"
    local handler=$2
    local memory=$3
    local timeout=$4
    
    echo "  🚀 Deploying ${func_name}..."
    
    # Check if function exists
    if aws lambda get-function --function-name "$func_name" --region $REGION 2>/dev/null; then
        # Update existing
        aws lambda update-function-code \
            --function-name "$func_name" \
            --zip-file "fileb://${zip_file}" \
            --region $REGION > /dev/null
        
        aws lambda update-function-configuration \
            --function-name "$func_name" \
            --memory-size $memory \
            --timeout $timeout \
            --region $REGION > /dev/null 2>&1 || true
    else
        # Create new
        aws lambda create-function \
            --function-name "$func_name" \
            --runtime python3.12 \
            --role "$ROLE_ARN" \
            --handler "$handler" \
            --zip-file "fileb://${zip_file}" \
            --memory-size $memory \
            --timeout $timeout \
            --region $REGION \
            --environment "Variables={AWS_DEFAULT_REGION=${REGION},S3_BUCKET=${S3_BUCKET}}" > /dev/null
    fi
    
    echo "  ✅ ${func_name} deployed (${memory}MB, ${timeout}s timeout)"
}

deploy_lambda "kg-init" "kg_agent_v2.lambda_handler_init" 512 60
deploy_lambda "literature-v2" "literature_agent_v2.lambda_handler" 512 180
deploy_lambda "hypothesis-v2" "bedrock_client.invoke_with_prompt" 512 90
deploy_lambda "contradiction-v2" "bedrock_client.invoke_with_prompt" 256 60
deploy_lambda "regulatory-v2" "bedrock_client.invoke_with_prompt" 256 60
deploy_lambda "ranking-v2" "ranking_model.lambda_handler" 1024 120
deploy_lambda "kg-finalize" "kg_agent_v2.lambda_handler_finalize" 512 120

echo ""
echo "═══ Step 4: Uploading SageMaker Model ═══"

# Package ranking model
echo "  📦 Packaging ranking model..."
SAGEMAKER_DIR="${DEPLOY_DIR}/sagemaker"
mkdir -p $SAGEMAKER_DIR
cp aws/sagemaker/ranking_model.py $SAGEMAKER_DIR/
(cd $SAGEMAKER_DIR && tar -czf "${DEPLOY_DIR}/model.tar.gz" .)

# Upload to S3
aws s3 cp "${DEPLOY_DIR}/model.tar.gz" "s3://${S3_BUCKET}/model-artifacts/ranking-model/model.tar.gz" --region $REGION
echo "  ✅ Model uploaded to s3://${S3_BUCKET}/model-artifacts/"

echo ""
echo "═══ Step 5: Deploying Step Functions ═══"

# Upload state machine definition
STATE_MACHINE_NAME="DrugTrace-Pipeline-V2"
STATE_MACHINE_DEF=$(cat aws/stepfunctions/pipeline_v2.asl.json)

# Check if state machine exists
SM_ARN=$(aws stepfunctions list-state-machines --region $REGION \
    --query "stateMachines[?name=='${STATE_MACHINE_NAME}'].stateMachineArn" \
    --output text 2>/dev/null)

if [ -n "$SM_ARN" ] && [ "$SM_ARN" != "None" ]; then
    echo "  Updating existing state machine..."
    aws stepfunctions update-state-machine \
        --state-machine-arn "$SM_ARN" \
        --definition "$STATE_MACHINE_DEF" \
        --region $REGION > /dev/null
    echo "  ✅ State machine updated: ${SM_ARN}"
else
    echo "  Creating new state machine..."
    SM_ARN=$(aws stepfunctions create-state-machine \
        --name "$STATE_MACHINE_NAME" \
        --definition "$STATE_MACHINE_DEF" \
        --role-arn "$ROLE_ARN" \
        --type "STANDARD" \
        --region $REGION \
        --query "stateMachineArn" \
        --output text)
    echo "  ✅ State machine created: ${SM_ARN}"
fi

echo ""
echo "═══ Step 6: Uploading Data to S3 ═══"

# Upload graph data
echo "  📤 Uploading knowledge graph schema..."
aws s3 cp graph/schema.cypher "s3://${S3_BUCKET}/knowledge-graph/schema.cypher" --region $REGION
aws s3 cp graph/seed.cypher "s3://${S3_BUCKET}/knowledge-graph/seed.cypher" --region $REGION

# Upload architecture docs
aws s3 cp aws/ARCHITECTURE_V2.md "s3://${S3_BUCKET}/docs/ARCHITECTURE_V2.md" --region $REGION

echo "  ✅ Data uploaded to S3"

echo ""
echo "═══════════════════════════════════════════════════════════════════════════"
echo "✅ DEPLOYMENT COMPLETE!"
echo "═══════════════════════════════════════════════════════════════════════════"
echo ""
echo "Resources Deployed:"
echo "  • S3 Bucket:       s3://${S3_BUCKET}"
echo "  • Lambda Functions: 7 functions (drugtrace-*)"
echo "  • Step Functions:  ${STATE_MACHINE_NAME}"
echo "  • SageMaker Model: s3://${S3_BUCKET}/model-artifacts/"
echo ""
echo "To test the pipeline:"
echo "  aws stepfunctions start-execution \\"
echo "    --state-machine-arn '${SM_ARN}' \\"
echo "    --input '{\"disease\": \"Alzheimer Disease\"}' \\"
echo "    --region ${REGION}"
echo ""
