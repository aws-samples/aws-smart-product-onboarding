# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
"""Fixtures for the end-to-end tests: the deployed environment, a signed-in test user and an API client.

Where the deployment comes from, first match wins:
  - SPO_API_URL, SPO_USER_POOL_ID and SPO_USER_POOL_CLIENT_ID;
  - SPO_OUTPUTS_FILE, a `cdk deploy --outputs-file` JSON (SPO_STACK_NAME picks the stack when it holds several);
  - the CloudFormation outputs of SPO_STACK_NAME (default `smart-product-onboarding`).

Who signs in: SPO_USERNAME and SPO_PASSWORD when both are set. Otherwise the session creates a user with a random
password through the Cognito admin API and deletes it at the end, which needs cognito-idp:AdminCreateUser,
AdminSetUserPassword and AdminDeleteUser on the pool.
"""

import json
import os
import pathlib
import secrets
import string
import time
import uuid
from dataclasses import dataclass

import boto3
import pytest
import requests

REPO = pathlib.Path(__file__).resolve().parents[1]
RETRY_STATUS = {429, 503}


@dataclass(frozen=True)
class Deployment:
    api_url: str
    user_pool_id: str
    client_id: str


def _stack_outputs() -> dict:
    stack = os.environ.get("SPO_STACK_NAME", "")
    if path := os.environ.get("SPO_OUTPUTS_FILE"):
        data = json.loads(pathlib.Path(path).read_text())
        if not stack:
            if len(data) != 1:
                raise RuntimeError(f"{path} holds stacks {sorted(data)}; set SPO_STACK_NAME")
            stack = next(iter(data))
        return data[stack]
    resp = boto3.client("cloudformation").describe_stacks(StackName=stack or "smart-product-onboarding")
    return {o["OutputKey"]: o["OutputValue"] for o in resp["Stacks"][0].get("Outputs", [])}


@pytest.fixture(scope="session")
def deployment() -> Deployment:
    env = (os.environ.get(k, "") for k in ("SPO_API_URL", "SPO_USER_POOL_ID", "SPO_USER_POOL_CLIENT_ID"))
    api_url, pool, client = env
    if not (api_url and pool and client):
        out = _stack_outputs()
        api_url, pool, client = out["ApiUrl"], out["UserPool"], out["UserPoolClient"]
    return Deployment(api_url.rstrip("/") + "/", pool, client)


def _password() -> str:
    # The pool requires lower and upper case letters, digits and symbols.
    parts = [secrets.choice(s) for s in (string.ascii_lowercase, string.ascii_uppercase, string.digits, "!#%+-=?")]
    parts += [secrets.choice(string.ascii_letters + string.digits) for _ in range(28)]
    secrets.SystemRandom().shuffle(parts)
    return "".join(parts)


@pytest.fixture(scope="session")
def id_token(deployment: Deployment):
    idp = boto3.client("cognito-idp")
    username, password = os.environ.get("SPO_USERNAME", ""), os.environ.get("SPO_PASSWORD", "")
    created = None
    try:
        if not (username and password):
            username, password = f"e2e-{uuid.uuid4().hex[:12]}", _password()
            idp.admin_create_user(UserPoolId=deployment.user_pool_id, Username=username, MessageAction="SUPPRESS")
            created = username
            idp.admin_set_user_password(
                UserPoolId=deployment.user_pool_id, Username=username, Password=password, Permanent=True
            )
        resp = idp.initiate_auth(
            AuthFlow="USER_PASSWORD_AUTH",
            ClientId=deployment.client_id,
            AuthParameters={"USERNAME": username, "PASSWORD": password},
        )
        if "AuthenticationResult" not in resp:
            pytest.fail(f"sign-in asked for the challenge {resp.get('ChallengeName')}; use a user without one")
        yield resp["AuthenticationResult"]["IdToken"]
    finally:
        if created:
            idp.admin_delete_user(UserPoolId=deployment.user_pool_id, Username=created)


class Api:
    """Calls the API the way the website does: the raw ID token in the Authorization header."""

    def __init__(self, base_url: str, token: str | None):
        self.base_url, self.token = base_url, token

    def call(self, method: str, path: str, body: dict | None = None, timeout: int = 60) -> requests.Response:
        headers = {"Authorization": self.token} if self.token else {}
        for attempt in range(4):
            resp = requests.request(method, self.base_url + path, json=body, headers=headers, timeout=timeout)
            if resp.status_code not in RETRY_STATUS or attempt == 3:
                return resp
            time.sleep(5 * 2**attempt)  # throttled: back off and retry
        raise AssertionError("unreachable")


@pytest.fixture(scope="session")
def api(deployment: Deployment, id_token: str) -> Api:
    return Api(deployment.api_url, id_token)


@pytest.fixture(scope="session")
def anonymous_api(deployment: Deployment) -> Api:
    return Api(deployment.api_url, None)
