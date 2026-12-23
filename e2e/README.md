# End-to-end tests

These tests call the API of a deployed and configured environment (stack deployed, then
`notebooks/configure_categorization.py` run against it). CI runs them after every demo and branch
environment deploy. They are a separate uv project and not part of the
`packages/smart-product-onboarding` workspace.

| Test | Checks |
| --- | --- |
| `test_every_operation_refuses_an_unauthenticated_call` | Every operation in the OpenAPI definition answers 401 or 403 without a token |
| `test_signed_in_call_succeeds` | Positive control: the same API answers 200 with a token |
| `test_generate_product_from_images` (`model`) | Upload two sample images, generate a title and description |
| `test_categorize_and_extract_attributes` (`model`) | Metaclass, categorization and attribute extraction for a sample product |

Tests marked `model` call Amazon Bedrock and cost a little each run.

## Run locally

With AWS credentials for the account (any way the AWS CLI accepts them) and the Region set:

```bash
export AWS_REGION=us-east-1
uv run --project e2e pytest e2e                     # the demo stack, smart-product-onboarding
SPO_STACK_NAME=pr-123-smart-product-onboarding uv run --project e2e pytest e2e
uv run --project e2e pytest e2e -m "not model"      # skip the Bedrock calls
```

The tests read `ApiUrl`, `UserPool` and `UserPoolClient` from the stack outputs. Instead you can set
`SPO_API_URL`, `SPO_USER_POOL_ID` and `SPO_USER_POOL_CLIENT_ID`, or point `SPO_OUTPUTS_FILE` at a
`cdk deploy --outputs-file` JSON.

By default the session creates a Cognito user with a random password and deletes it at the end. That
needs `cognito-idp:AdminCreateUser`, `AdminSetUserPassword` and `AdminDeleteUser` on the pool. To sign
in as an existing user instead (one without an MFA challenge), set `SPO_USERNAME` and `SPO_PASSWORD`.
