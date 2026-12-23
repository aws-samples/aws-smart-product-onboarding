# Smart Product Onboarding Notebooks

This folder contains Jupyter notebooks for preparing and configuring the Smart Product Onboarding accelerator. These notebooks are crucial for setting up the category tree, generating metaclasses, and configuring the system for your specific use case.

## Prerequisites

Before running these notebooks, ensure you have completed the CDK deployment as described in the main project README.md. The notebooks depend on an S3 bucket and SSM Parameter Store parameter created during this deployment.

### Permissions

The script and the notebooks need these permissions in the account and Region of the deployment:

- `ssm:GetParameter` on `/ProductCategorization/ConfigurationBucket`, `/ProductCategorization/WordEmbeddingsPolicyArn` and `/ProductCategorization/CategorizationConfig`, and `ssm:PutParameter` on `/ProductCategorization/CategorizationConfig`
- `s3:PutObject`, `s3:GetObject`, `s3:ListBucket` and `s3:DeleteObject` on the configuration bucket
- `dynamodb:DescribeTable`, `dynamodb:ImportTable`, `dynamodb:BatchGetItem` and `dynamodb:GetItem` on the `SmartProductOnboarding-english_vectors` table, and `dynamodb:DescribeImport` on its imports (`table/SmartProductOnboarding-english_vectors/import/*`). `dynamodb:DescribeTable` is needed on first-time setup too, to check whether the table exists. `dynamodb:GetItem` is only used by notebook 2. A first import also needs the CloudWatch Logs permissions listed in [Requesting a table import in DynamoDB](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/S3DataImport.Requesting.html).
- `iam:GetPolicy`, `iam:GetPolicyVersion` and `iam:CreatePolicyVersion` on the word embeddings policy
- With `--stack-name`: `cloudformation:DescribeStacks` on that stack. With `--gpc-s3-uri`: `s3:GetObject` on that object. The CI example below also reads the shared bucket name, which needs `ssm:GetParameter` on `/smart-product-onboarding/shared-data/bucket-name`.

For a branch deployment, the parameters are under `/ProductCategorization/<branch>-/` instead of `/ProductCategorization/`, so grant the SSM permissions above on that prefix (see [Configuring a branch deployment](#configuring-a-branch-deployment-or-running-in-ci)).

The optional experiments at the end of notebook 2 also call Amazon Bedrock and create and delete their own DynamoDB table.

## Setup

You can run the notebooks locally or in Sagemaker Studio.

### Local Environment

1. Install uv (if not already installed):

```
curl -LsSf https://astral.sh/uv/install.sh | sh
```

2. From this directory(_notebooks/_), install dependencies:

```
uv sync
```

3. Activate the virtual environment:

```
source .venv/bin/activate
```

4. Launch jupyter:

```
jupyter notebook
```

### SageMaker Studio Jupyterlab

1. Open a new terminal in SageMaker Studio Jupyterlab.

2. Install uv:

```
curl -LsSf https://astral.sh/uv/install.sh | sh
```

3. From this directory(_notebooks/_), install dependencies:

```
UV_PROJECT_ENVIRONMENT=$CONDA_PREFIX uv sync
```

## Running the Configuration

You have two options for configuring the system:

### Option 1: Automated Script (Recommended)

**Note:** The automated script currently supports English only.

Run the automated configuration script:

```bash
# 1. Download the English GS1 GPC as of May 2026 v20260520 in JSON format from https://gpc-browser.gs1.org/
#    - Select "English (GB)" as the language
#    - Select "GPC as of May 2026" as the version
#    - Download as JSON format at the bottom of the page
#    - Filename: "GPC as of May 2026 v20260520 GB.json"
#
# 2. Save it in the notebooks/data/ directory

# 3. Run the configuration script
uv run python configure_categorization.py --gpc-file "data/GPC as of May 2026 v20260520 GB.json"

# To skip the word embeddings and category vectors (only if the category tree hasn't changed
# since the last run of this script):
uv run python configure_categorization.py --gpc-file "data/GPC as of May 2026 v20260520 GB.json" --skip-embeddings
```

The script will:

- Process the category tree and attribute schemas
- Generate metaclasses from category names
- Download and import English word embeddings into DynamoDB (~1GB, takes 30-60 minutes). If the word embeddings table already exists, the script reuses it and skips this step.
- Build the category word vectors
- Upload the configuration, including the attribute schemas, to S3 under a prefix of its own (`data/<hash>/`)
- Point the `/ProductCategorization/CategorizationConfig` parameter at the new files. The functions only see a new configuration after this step, so an interrupted run never leaves them with files from two releases.

To update to a newer GPC release, first deploy the latest version of this repository, since the categorization code can change with the category tree. Then run the script again without `--skip-embeddings`. It reuses the word embeddings table and rebuilds the category vectors for the new category names.

The metaclass, categorization and attribute extraction functions read the configuration when they start, so a deployed stack keeps the previous configuration until its functions start again. To apply the new configuration right away, update the configuration of each of those functions, for example:

```bash
aws lambda update-function-configuration --function-name <function name> --description ""
```

#### Configuring a branch deployment or running in CI

The script never prompts, so it can run in CI. By default it configures the deployment whose parameters are under `/ProductCategorization/`. A stack deployed with the `BRANCH` environment variable keeps its parameters under `/ProductCategorization/<branch>-/`, and all branch deployments share the `SmartProductOnboarding-english_vectors` table. These options select the deployment and keep a branch run from changing anything else:

| Option | Effect |
| --- | --- |
| `--ssm-prefix /ProductCategorization/<branch>-/` | Read and write the parameters under this prefix (default `/ProductCategorization/`) |
| `--stack-name <stack>` | Read the prefix from the stack's `SSMParameterPrefix` output instead |
| `--gpc-s3-uri s3://<bucket>/<key>` | Download the GPC file from S3 into `--data-dir` instead of passing `--gpc-file` |
| `--require-existing-table` | Fail before any processing if the word vectors table doesn't exist or isn't `ACTIVE`, instead of importing it (also with `--skip-embeddings`) |
| `--strict` | Fail if the word embeddings IAM policy can't be updated, instead of printing a warning. Without it the run succeeds, but the functions can't read the table |

For example:

```bash
uv run python configure_categorization.py --stack-name pr-123-smart-product-onboarding \
  --gpc-s3-uri "s3://$(aws ssm get-parameter --name /smart-product-onboarding/shared-data/bucket-name --query Parameter.Value --output text)/category-trees/gpc/GPC_as_of_May_2026_v20260520_GB.json" \
  --require-existing-table --strict
```

Run the script once without `--require-existing-table` (for example on the default deployment) to create the table first.

### Option 2: Interactive Notebooks

**Note:** Use the notebooks if you need to adapt the process for languages other than English or customize the configuration.

1. Download the GS1 GPC file:

   - Visit https://gpc-browser.gs1.org/
   - Select your desired language (English GB for the default configuration)
   - Download as JSON format
   - Save to `notebooks/data/` directory

2. Open and run the notebooks in order:

- `1 - category tree prep.ipynb`
- `2 - metaclasses generation.ipynb`

3. Follow the instructions within each notebook carefully. They guide you through:

- Preparing your category tree
- Generating metaclasses
- Configuring the system for your specific use case
- Adapting for different languages (optional)

4. After running the notebooks, the accelerator will be configured and operational.

## Important Notes

- These notebooks use the TextCleaner class from the `metaclasses` package. Ensure you're running the notebooks from the project root directory so that all dependencies are correctly resolved.

- The notebooks will save configuration files to the S3 bucket created during the CDK deployment. Make sure you have the necessary permissions to write to this bucket.

- If you encounter any issues related to missing dependencies, ensure you've installed all project dependencies as described in the Setup section.

- Remember to adapt the category tree and attribute schemas to your specific needs. The examples provided are based on the GS1 Global Product Classification (GPC) standard, but you can use your own category structure.

After successfully running these notebooks, your Smart Product Onboarding accelerator will be fully configured and ready for use. Refer to the main project README.md for instructions on how to use the configured system.
