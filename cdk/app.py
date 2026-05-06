#!/usr/bin/env python3
"""
DrugTrace AWS CDK Application
==============================
Infrastructure as Code for the complete DrugTrace AWS deployment.
"""

import aws_cdk as cdk
from stacks.network_stack import NetworkStack
from stacks.storage_stack import StorageStack
from stacks.neptune_stack import NeptuneStack
from stacks.lambda_stack import LambdaStack
from stacks.stepfunctions_stack import StepFunctionsStack
from stacks.opensearch_stack import OpenSearchStack
from stacks.frontend_stack import FrontendStack
from stacks.monitoring_stack import MonitoringStack

app = cdk.App()

env = cdk.Environment(
    account="388895253273",
    region="us-east-1"
)

# Phase 1: Foundation
network = NetworkStack(app, "DrugTrace-Network", env=env)
storage = StorageStack(app, "DrugTrace-Storage", env=env)

# Phase 2: Databases
neptune = NeptuneStack(app, "DrugTrace-Neptune", vpc=network.vpc, env=env)

# Phase 3: Compute
lambdas = LambdaStack(app, "DrugTrace-Lambda", vpc=network.vpc, env=env)

# Phase 4: Orchestration
stepfunctions = StepFunctionsStack(
    app, "DrugTrace-StepFunctions",
    lambda_functions=lambdas.functions,
    env=env
)

# Phase 5: Search
opensearch = OpenSearchStack(app, "DrugTrace-OpenSearch", vpc=network.vpc, env=env)

# Phase 6: Frontend
frontend = FrontendStack(app, "DrugTrace-Frontend", env=env)

# Phase 7: Monitoring
monitoring = MonitoringStack(app, "DrugTrace-Monitoring", env=env)

app.synth()
