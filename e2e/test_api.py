# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
"""End-to-end tests against a deployed and configured environment.

Assertions are structural (status codes, required fields, non-empty values), never exact model text.
Tests marked `model` call Amazon Bedrock through the API; deselect them with `-m "not model"`.
"""

import re

import pytest
import requests

from conftest import REPO

SAMPLE = REPO / "samples" / "B074M5HPBD"
PRODUCT = {
    "title": "Amazon Basics 40W Equivalent, Soft White, Non-Dimmable, A19 LED Light Bulb",
    "description": "A 6 watt LED bulb that gives 400 lumens of soft white light at 3000 Kelvin and lasts 15,000 hours.",
}

# Every operation in the OpenAPI definition, with a request that would be valid when signed in.
OPERATIONS = {
    "metaclass": ("POST", "metaclass", {"product": PRODUCT}),
    "categorizeProduct": ("POST", "categorizeProduct", {"product": PRODUCT, "possibleCategories": ["1"]}),
    "extractAttributes": ("POST", "extractAttributes", {"product": PRODUCT, "categoryId": "1"}),
    "generateProduct": ("POST", "generateProduct", {"productImages": ["uploads/none.jpg"]}),
    "createBatchExecution": ("POST", "createBatchExecution", {"inputFile": "uploads/none.csv"}),
    "listBatchExecutions": ("GET", "listBatchExecutions", None),
    "getBatchExecution": ("GET", "getBatchExecution/none", None),
    "downloadFile": ("POST", "downloadFile", {"outputKey": "none.csv"}),
    "uploadFile": ("POST", "uploadFile", {"fileName": "none.jpg"}),
}


def test_operations_list_matches_the_openapi_definition():
    spec = (REPO / "packages/api/model/src/main/openapi/main.yaml").read_text()
    assert sorted(re.findall(r"^\s+operationId:\s*(\w+)\s*$", spec, re.M)) == sorted(OPERATIONS)


@pytest.mark.parametrize("operation", sorted(OPERATIONS))
def test_every_operation_refuses_an_unauthenticated_call(anonymous_api, operation):
    method, path, body = OPERATIONS[operation]
    resp = anonymous_api.call(method, path, body)
    assert resp.status_code in (401, 403), f"{operation} answered {resp.status_code} without a token"


def test_signed_in_call_succeeds(api):
    # Positive control for the test above: the same URL answers once signed in.
    resp = api.call("GET", "listBatchExecutions")
    assert resp.status_code == 200, resp.text
    assert isinstance(resp.json()["executions"], list)


def upload(api, path) -> str:
    resp = api.call("POST", "uploadFile", {"fileName": path.name, "expiration": 300})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    put = requests.put(data["url"], data=path.read_bytes(), headers={"Content-Type": "image/jpeg"}, timeout=60)
    assert put.ok, f"upload of {path.name} failed with {put.status_code}"
    return data["objectKey"]


@pytest.mark.model
def test_generate_product_from_images(api):
    keys = [upload(api, p) for p in sorted(SAMPLE.glob("*.jpg"))[:2]]
    resp = api.call(
        "POST",
        "generateProduct",
        {"productImages": keys, "metadata": (SAMPLE / "metadata.txt").read_text(), "descriptionLength": "short"},
        timeout=120,
    )
    assert resp.status_code == 200, resp.text
    product = resp.json()["product"]
    assert product["title"].strip()
    assert product["description"].strip()


@pytest.mark.model
def test_categorize_and_extract_attributes(api):
    meta = api.call("POST", "metaclass", {"product": PRODUCT})
    assert meta.status_code == 200, meta.text
    possible = meta.json()["possibleCategories"]
    assert possible, "metaclass found no possible categories; is the environment configured?"

    cat = api.call("POST", "categorizeProduct", {"product": PRODUCT, "possibleCategories": possible}, timeout=120)
    assert cat.status_code == 200, cat.text
    category = cat.json()
    assert category["categoryId"].strip()
    assert category["categoryName"].strip()

    body = {"product": PRODUCT, "categoryId": category["categoryId"]}
    attrs = api.call("POST", "extractAttributes", body, timeout=120)
    assert attrs.status_code == 200, attrs.text
    attributes = attrs.json()["attributes"]
    assert attributes, f"no attributes extracted for category {category['categoryId']}"
    assert all(a["name"].strip() and isinstance(a["value"], str) for a in attributes)
