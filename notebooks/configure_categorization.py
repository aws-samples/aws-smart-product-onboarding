#!/usr/bin/env python3
"""
Smart Product Onboarding - Post-Deployment Configuration Script

This script automates the configuration steps from the Jupyter notebooks:
- 1 - category tree prep.ipynb
- 2 - metaclasses generation.ipynb

Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
SPDX-License-Identifier: MIT-0
"""

import argparse
import json
import sys
import os
import hashlib
import time
import io
import re
import gzip
import tempfile
from pathlib import Path
from collections import Counter
from decimal import Decimal
from typing import Dict, List, Set, Any, Tuple
from urllib.parse import urlparse

import boto3
import pandas as pd
import numpy as np
import requests
import faiss
from amazon.ion import simpleion

# Constants
SSM_PREFIX = "/ProductCategorization/"
VECTOR_TABLE_PREFIX = "SmartProductOnboarding-"
DEFAULT_EMBEDDINGS_MODEL_URL = (
    "https://dl.fbaipublicfiles.com/fasttext/vectors-english/crawl-300d-2M.vec.zip",
    "bb43875cfae187e8cef0be558a1851fb1c62daca",
)

# Default configuration
DEFAULT_SINGULARIZE_EXCEPTIONS = {
    "clothes": "clothes",
    "canvas": "canvas",
    "fruticosus": "fruticosus",
    "dies": "die",
    "lotus": "lotus",
    "tinctorius": "tinctorius",
    "gymnastics": "gymnastics",
    "mollis": "mollis",
    "myosotis": "myosotis",
    "australis": "australis",
    "gas": "gas",
    "gps": "gps",
    "guatemalensis": "guatemalensis",
    "elegans": "elegans",
    "christmas": "christmas",
    "cosmos": "cosmos",
    "xps": "xps",
    "muralis": "muralis",
    "narcissus": "narcissus",
    "barbatus": "barbatus",
    "cactus": "cactus",
    "hibiscus": "hibiscus",
    "callus": "callus",
    "cycas": "cycas",
    "prunus": "prunus",
    "overalls": "overalls",
    "nitrous": "nitrous",
    "bellis": "bellis",
    "coreopsis": "coreopsis",
    "iris": "iris",
    "erinus": "erinus",
    "plectranthus": "plectranthus",
    "euryops": "euryops",
    "hyacinthus": "hyacinthus",
    "rhipsalidopsis": "rhipsalidopsis",
    "cos": "cos",
    "orientalis": "orientalis",
    "annuus": "annuus",
    "lotononis": "lotononis",
    "sylvestris": "sylvestris",
    "argus": "argus",
    "sinensis": "sinensis",
    "crocus": "crocus",
    "corylus": "corylus",
    "edulis": "edulis",
    "paris": "paris",
    "helianthus": "helianthus",
    "orchis": "orchis",
    "zamioculcas": "zamioculcas",
    "psoriasis": "psoriasis",
    "stylus": "stylus",
    "abies": "abies",
    "cupressus": "cupressus",
    "grandis": "grandis",
    "hupehensis": "hupehensis",
    "pinus": "pinus",
    "cannabis": "cannabis",
    "cucumis": "cucumis",
    "ficus": "ficus",
    "physalis": "physalis",
    "corniculatus": "corniculatus",
    "dypsis": "dypsis",
    "vulgaris": "vulgaris",
    "nephrolepis": "nephrolepis",
    "gracilis": "gracilis",
    "asiaticus": "asiaticus",
    "babacos": "babacos",
    "helleborus": "helleborus",
    "lupinus": "lupinus",
    "rhapis": "rhapis",
    "cyperus": "cyperus",
    "ruscus": "ruscus",
    "opulus": "opulus",
    "lutescens": "lutescens",
    "perennis": "perennis",
    "index": "index",
    "asbestos": "asbestos",
}

DEFAULT_DESCRIPTORS = [
    "accessory",
    "live",
    "part",
    "replacement",
    "equipment",
    "product",
    "cut",
    "ready",
    "prepared",
    "processed",
    "unprepared",
    "unprocessed",
    "sport",
    "baby",
    "garden",
    "non",
    "kit",
    "set",
    "pack",
]

DEFAULT_SYNONYMS = {"sneaker": "shoe"}

# Media categories to always include
ALWAYS_CATEGORY_IDS = [
    "68040100",  # Pre-Recorded or Digital Content Media
    "68050100",  # Audio Visual/Photography Variety Packs
    "65010400",  # Computer/Video Game Software
    "65010900",  # Computers/Video Games Variety Packs
    "60010200",  # Books
    "60010300",  # Periodicals
    "10001194",  # GPS Software - Mobile Communications
    "10006237",  # GPS Software - Mobile Communications - Digital
    "10001197",  # Mobile Phone Software
    "10000624",  # Cross Segment Variety Packs
    "10002103",  # Textual/Printed/Reference Materials Variety Packs
]


class ConfigurationError(Exception):
    """Custom exception for configuration errors"""

    pass


def secure_download(url: str, destination: str) -> None:
    """Securely download a file from a URL"""
    parsed_url = urlparse(url)
    if parsed_url.scheme != "https":
        raise ValueError("URL must use HTTPS")

    response = requests.get(url, timeout=30, verify=True, stream=True)
    response.raise_for_status()

    with open(destination, "wb") as f:
        for chunk in response.iter_content(chunk_size=8192):
            f.write(chunk)


def vector_generator(fname: str):
    """Generate word vectors from a fastText file"""
    fin = io.open(fname, "r", encoding="utf-8", newline="\n", errors="ignore")
    n, d = map(int, fin.readline().split())
    count = 0
    for line in fin:
        if count % 100000 == 0:
            print(f"Processing vectors: {count}/{n}")
        tokens = line.rstrip().split(" ")
        word: str = tokens[0]
        if word.isalpha():
            yield {"Item": {"word": word, "vector": list(map(Decimal, tokens[1:]))}}
        count += 1


def get_embeddings_models(
    model_urls: List[Tuple[str, str]], data_dir: Path
) -> List[str]:
    """Download and extract embeddings models"""
    import zipfile

    files = []
    for model_url in model_urls:
        (url, checksum) = (
            model_url if isinstance(model_url, tuple) else (model_url, "0")
        )
        vecfile_basename = os.path.basename(url)
        dest_path = data_dir / vecfile_basename

        should_download = True
        if dest_path.exists():
            with open(dest_path, "rb", buffering=0) as f:
                sha1 = hashlib.file_digest(f, "sha1").hexdigest()
            if checksum == sha1:
                should_download = False
                print(f"Using cached embeddings: {vecfile_basename}")

        if should_download:
            print(f"Downloading embeddings from {url}...")
            secure_download(url, str(dest_path))
            with open(dest_path, "rb", buffering=0) as f:
                sha1 = hashlib.file_digest(f, "sha1").hexdigest()
            print(f"Downloaded: {url} (SHA1: {sha1})")

        if vecfile_basename.endswith(".zip"):
            print(f"Extracting embeddings {url}")
            with zipfile.ZipFile(dest_path, "r") as zip_ref:
                zip_ref.extractall(data_dir)
            print(f"Extracted embeddings {url}")
            files.append(str(data_dir / vecfile_basename.replace(".zip", "")))
        elif vecfile_basename.endswith(".vec"):
            files.append(str(dest_path))

    return files


GPC_NODE_KEYS = {"Level", "Code", "Title", "Definition", "Active", "Childs"}


def validate_gpc(gpc: Any) -> None:
    """Check that the file has the GS1 GPC JSON layout this script reads"""
    schema = gpc.get("Schema") if isinstance(gpc, dict) else None
    if not isinstance(schema, list) or not schema:
        raise ConfigurationError(
            "Unexpected GPC file format: expected a JSON object with a non-empty 'Schema' list. "
            "Download the GPC JSON file named in notebooks/README.md."
        )
    missing = GPC_NODE_KEYS - set(schema[0])
    if missing:
        raise ConfigurationError(
            f"Unexpected GPC file format: segments are missing {', '.join(sorted(missing))}. "
            "Download the GPC JSON file named in notebooks/README.md."
        )


def iterate_category_tree(tree: Dict, path: List = None) -> Dict:
    """Recursively iterate through category tree"""
    if path is None:
        path = []

    if tree["Level"] <= 4:
        path.append({"id": str(tree["Code"]), "name": tree["Title"]})

        childs = []
        for child in tree.get("Childs", []):
            if child["Level"] <= 4:
                childs.append(
                    {
                        "id": str(child["Code"]),
                        "name": child["Title"],
                    }
                )
                yield from iterate_category_tree(child, path)

        yield {
            "id": str(tree["Code"]),
            "name": tree["Title"],
            "full_path": path.copy(),
            "description": tree["Definition"],
            "childs": childs,
        }
        path.pop()


def build_attribute_dict(data: Dict, full_path: str = "") -> Dict:
    """Build attribute dictionary from GPC data"""
    result = {}

    if data["Level"] <= 4:
        if data["Level"] == 4:
            result[data["Code"]] = {
                "category": data["Title"],
                "subcategory": full_path,
                "attributes_schema": data["Childs"] if data["Childs"] else None,
            }
        else:
            for child in data.get("Childs", []):
                result.update(
                    build_attribute_dict(
                        child, full_path=f"{full_path}/{data['Title']}"
                    )
                )
    else:
        return data["Childs"]

    return result


def optimize_dict(target: Any) -> Any:
    """Optimize attribute dictionary by removing unnecessary fields"""
    if isinstance(target, list):
        return [optimize_dict(elm) for elm in target]

    if target is None:
        return

    if not target.get("Active", False):
        return

    new_dict = {
        k: v
        for k, v in target.items()
        if v is not None and k not in ["Code", "Level", "Childs", "Active"]
    }
    if "Childs" in target and target["Childs"] is not None:
        new_dict["Childs"] = optimize_dict(target["Childs"])

    return new_dict


def get_leaf_categories(cat_tree: Dict) -> List[Dict]:
    """Extract leaf categories from category tree"""
    leaf_categories = []
    for cat_id in cat_tree:
        if cat_id == "root":
            continue
        category = cat_tree[cat_id]
        if len(category.get("childs", [])) <= 0:
            leaf_categories.append(
                {
                    "name": category["name"],
                    "id": category["id"],
                    "description": category["description"],
                }
            )
    return leaf_categories


def get_child_category_ids(cat_ids: List[str], category_tree: Dict) -> List[str]:
    """Get all child category IDs recursively"""
    categories = []
    for cat_id in cat_ids:
        if not category_tree[cat_id]["childs"]:
            categories.append(cat_id)
        else:
            categories.extend(
                get_child_category_ids(
                    [child["id"] for child in category_tree[cat_id]["childs"]],
                    category_tree,
                )
            )
    return categories


class CategoryTreeProcessor:
    """Process GPC category tree and generate configuration files"""

    def __init__(self, gpc_file: Path, data_dir: Path):
        self.gpc_file = gpc_file
        self.data_dir = data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)

        # Load GPC data
        print(f"Loading GPC data from {gpc_file}...")
        with open(gpc_file, "r") as fp:
            self.gpc = json.load(fp)
        validate_gpc(self.gpc)
        print(f"Loaded {len(self.gpc['Schema'])} schemas")

    def process_category_tree(self) -> Dict:
        """Process category tree from GPC data"""
        print("Processing category tree...")
        cattree = {}
        cattree["root"] = {
            "id": "root",
            "name": "root",
            "full_path": [],
            "description": "Top level",
            "childs": [],
        }

        for schema in self.gpc["Schema"]:
            cattree["root"]["childs"].append(
                {
                    "id": str(schema["Code"]),
                    "name": schema["Title"],
                }
            )
            for cat in iterate_category_tree(schema):
                cattree[cat["id"]] = cat

        print(f"Processed {len(cattree)} categories")

        # Save category tree
        output_file = self.data_dir / "labelcats.json"
        with open(output_file, "w") as f:
            json.dump(cattree, f)
        print(f"Saved category tree to {output_file}")

        return cattree

    def process_attributes(self) -> Dict:
        """Process attribute schemas from GPC data"""
        print("Processing attribute schemas...")
        attrs_dict = {}

        for schema in self.gpc["Schema"]:
            attr_dict = build_attribute_dict(schema)
            attrs_dict.update(attr_dict)

        print(f"Processed {len(attrs_dict)} category attribute schemas")

        # Optimize attribute dictionary
        print("Optimizing attribute schemas...")
        linted_attrs_dict = {}
        for code, category_schema in attrs_dict.items():
            linted_attrs_dict[str(code)] = {
                "category_name": category_schema["category"],
                "subcategory_name": category_schema["subcategory"],
                "attributes_schema": optimize_dict(
                    category_schema["attributes_schema"]
                ),
            }

        # Save attribute schemas
        output_file = self.data_dir / "linted_attrs.json"
        with open(output_file, "w") as f:
            json.dump(linted_attrs_dict, f)
        print(f"Saved attribute schemas to {output_file}")

        return linted_attrs_dict


class MetaclassGenerator:
    """Generate metaclasses from category tree"""

    def __init__(
        self,
        category_tree: Dict,
        data_dir: Path,
        singularize_exceptions: Dict = None,
        descriptors: List = None,
        brands: List = None,
        synonyms: Dict = None,
    ):
        self.category_tree = category_tree
        self.data_dir = data_dir
        self.singularize_exceptions = (
            singularize_exceptions or DEFAULT_SINGULARIZE_EXCEPTIONS
        )
        self.descriptors = descriptors or DEFAULT_DESCRIPTORS
        self.brands = brands or []
        self.synonyms = synonyms or DEFAULT_SYNONYMS

        # Import TextCleaner
        try:
            from amzn_smart_product_onboarding_metaclasses.text_cleaner import (
                TextCleaner,
            )

            self.text_cleaner = TextCleaner(
                singularize=self.singularize_exceptions,
                brands=self.brands,
                synonyms=self.synonyms,
                descriptors=self.descriptors,
                language="english",
            )
        except ImportError:
            raise ConfigurationError(
                "Cannot import TextCleaner. Ensure the smart-product-onboarding packages are installed."
            )

    def generate_metaclasses(self) -> Tuple[Dict, Dict, Dict]:
        """Generate metaclasses from category tree"""
        print("Generating metaclasses...")

        # Get leaf categories
        leaf_categories = get_leaf_categories(self.category_tree)
        leaf_df = pd.DataFrame(leaf_categories)
        print(f"Found {len(leaf_df)} leaf categories")

        # Clean category names
        print("Cleaning category names...")
        cleaned_df = leaf_df.copy()
        cleaned_df["clean_name"] = cleaned_df["name"].apply(
            self.text_cleaner.clean_text
        )
        cleaned_df = cleaned_df.dropna()

        # Analyze word frequency
        all_words = " ".join(cleaned_df["clean_name"]).split()
        word_counts = Counter(all_words)
        print(f"Most common words: {word_counts.most_common(10)}")

        # Build word map
        word_map = {}
        for _, cat in cleaned_df.iterrows():
            for word in cat["clean_name"].split():
                if word == "" or word == " " or word == "other":
                    continue
                if word not in word_map:
                    word_map[word] = {cat["id"]}
                else:
                    word_map[word].add(cat["id"])

        print(f"Generated {len(word_map)} unique metaclass words")

        # Create mappings
        mappings_df = cleaned_df[["clean_name", "id"]].rename(
            columns={"clean_name": "name"}
        )

        # Create unique leaves
        unique_leaves = {}
        for word in cleaned_df["clean_name"]:
            if word == "" or word == " " or word == "other":
                continue
            if word not in unique_leaves:
                unique_leaves[word] = 1
            else:
                unique_leaves[word] += 1

        print(f"Generated {len(unique_leaves)} unique leaf category names")

        return word_map, mappings_df, unique_leaves

    def save_metaclasses(
        self, word_map: Dict, mappings_df: pd.DataFrame, unique_leaves: Dict
    ):
        """Save metaclass data to files"""
        print("Saving metaclass data...")

        # Save metaclasses
        df_words = pd.DataFrame(unique_leaves.keys(), columns=["name"])
        output_file = self.data_dir / "metaclasses.json"
        df_words.to_json(output_file)
        print(f"Saved metaclasses to {output_file}")

        # Save mappings
        output_file = self.data_dir / "mappings.json"
        mappings_df.to_json(output_file)
        print(f"Saved mappings to {output_file}")

        # Save word map
        def encode_set(obj):
            if isinstance(obj, set):
                return list(obj)

        output_file = self.data_dir / "word_map.json"
        with open(output_file, "w") as f:
            json.dump(word_map, f, default=encode_set)
        print(f"Saved word map to {output_file}")

        # Save configuration files
        output_file = self.data_dir / "marcas.json"
        with open(output_file, "w") as f:
            json.dump(self.brands, f)

        output_file = self.data_dir / "singularize.json"
        with open(output_file, "w") as f:
            json.dump(self.singularize_exceptions, f)

        output_file = self.data_dir / "descriptors.json"
        with open(output_file, "w") as f:
            json.dump(self.descriptors, f)

        output_file = self.data_dir / "synonyms.json"
        with open(output_file, "w") as f:
            json.dump(self.synonyms, f)

        print("Saved configuration files")


def vector_table_is_active(ddb, table_name: str) -> bool:
    """Return True if the word vectors table exists and is ACTIVE, False if it doesn't exist"""
    try:
        status = ddb.describe_table(TableName=table_name)["Table"]["TableStatus"]
    except ddb.exceptions.ResourceNotFoundException:
        return False
    except ddb.exceptions.ClientError as e:
        if e.response["Error"]["Code"] in ("AccessDeniedException", "UnauthorizedOperation"):
            raise ConfigurationError(
                f"Not allowed to check whether the word vectors table {table_name} exists. "
                "Grant dynamodb:DescribeTable on that table (see the permissions in notebooks/README.md) "
                "and run the script again."
            ) from e
        raise
    if status != "ACTIVE":
        raise ConfigurationError(
            f"DynamoDB table {table_name} exists but is {status}. Wait until it is ACTIVE and run the script again."
        )
    return True


def missing_table_error(table_name: str) -> "ConfigurationError":
    return ConfigurationError(
        f"Word vectors table {table_name} does not exist, and --require-existing-table never creates it. "
        "Run the script once without --require-existing-table (for example on the demo environment) to import it."
    )


def aws_error(e: Exception) -> str:
    """Name an error without its message: an AccessDenied message names the caller's ARN, which CI logs would show"""
    response = getattr(e, "response", None)
    if isinstance(response, dict) and "Error" in response:
        return response["Error"].get("Code", type(e).__name__)
    return type(e).__name__


def normalize_ssm_prefix(prefix: str) -> str:
    """Return the prefix with exactly one trailing slash, the form the parameter names are built from.

    The stack's SSMParameterPrefix output has no trailing slash (/ProductCategorization or
    /ProductCategorization/<branch>-), and the parameters sit under it (<prefix>/ConfigurationBucket).
    """
    if not re.fullmatch(r"/[a-zA-Z0-9_.\-/]+", prefix) or not prefix.strip("/"):
        raise ConfigurationError(
            f"SSM prefix must be an absolute path of letters, digits and _.-/ such as /ProductCategorization/, "
            f"got {prefix!r}"
        )
    return prefix.rstrip("/") + "/"


def ssm_prefix_from_stack(stack_name: str) -> str:
    """Read the SSMParameterPrefix output of a deployed application stack"""
    cfn = boto3.client("cloudformation")
    try:
        stacks = cfn.describe_stacks(StackName=stack_name)["Stacks"]
    except cfn.exceptions.ClientError as e:
        # Only the error code: an AccessDenied message names the caller's ARN, which CI logs would show
        raise ConfigurationError(
            f"Could not read stack {stack_name} ({aws_error(e)}). "
            "It needs to exist and allow cloudformation:DescribeStacks."
        ) from None
    outputs = {o["OutputKey"]: o["OutputValue"] for o in stacks[0].get("Outputs", [])}
    if "SSMParameterPrefix" not in outputs:
        raise ConfigurationError(f"Stack {stack_name} has no SSMParameterPrefix output")
    return normalize_ssm_prefix(outputs["SSMParameterPrefix"])


def download_gpc_file(uri: str, data_dir: Path) -> Path:
    """Download the GPC file from an s3://bucket/key URI into data_dir and return its path"""
    # Split by hand: urlparse would treat "#" or "?" in the key as a fragment or query
    bucket, _, key = uri.removeprefix("s3://").partition("/") if uri.startswith("s3://") else ("", "", "")
    if not bucket or not key or Path(key).name in ("", ".", "..") or key.endswith("/"):
        raise ConfigurationError(f"--gpc-s3-uri must look like s3://bucket/key.json, got {uri!r}")
    # A folder of its own, so a download never replaces a GPC file the user saved in data_dir
    target = data_dir / "s3-download" / Path(key).name
    target.parent.mkdir(parents=True, exist_ok=True)
    print(f"Downloading GPC file from {uri}...")
    s3 = boto3.client("s3")
    try:
        s3.download_file(bucket, key, str(target))
    except s3.exceptions.ClientError as e:
        raise ConfigurationError(
            f"Could not download the GPC file from {uri} ({aws_error(e)}). "
            "It needs to exist and allow s3:GetObject."
        ) from None
    return target


class VectorEmbeddingsProcessor:
    """Process word embeddings and upload to DynamoDB"""

    def __init__(
        self,
        word_map: Dict,
        data_dir: Path,
        ssm_prefix: str = SSM_PREFIX,
        require_existing_table: bool = False,
        strict: bool = False,
    ):
        self.word_map = word_map
        self.data_dir = data_dir
        self.ssm_prefix = ssm_prefix
        self.require_existing_table = require_existing_table
        self.strict = strict
        self.ddb = boto3.client("dynamodb")
        self.ddbr = boto3.resource("dynamodb")
        self.ssm = boto3.client("ssm")
        self.iam = boto3.client("iam")

        # Get configuration bucket
        self.config_bucket = self.ssm.get_parameter(
            Name=f"{self.ssm_prefix}ConfigurationBucket"
        )["Parameter"]["Value"]
        print(f"Using configuration bucket: {self.config_bucket}")

    def process_embeddings(self) -> Tuple[Dict, faiss.Index, List[str]]:
        """Load word embeddings into DynamoDB (if needed) and build category vectors"""
        print("Processing word embeddings...")
        vector_table_name = f"{VECTOR_TABLE_PREFIX}english_vectors"

        # The table holds generic word vectors, independent of the category tree,
        # so an existing table is reused when the category tree is updated.
        if self._vector_table_is_active(vector_table_name):
            print(
                f"Reusing existing word vectors table {vector_table_name}; skipping download and import"
            )
        elif self.require_existing_table:
            raise missing_table_error(vector_table_name)
        else:
            self._import_vectors(vector_table_name)

        # Build category vectors
        print("Building category vectors...")
        vector_table = self.ddbr.Table(vector_table_name)
        category_vectors = self._build_category_vectors(vector_table)

        # Build FAISS index
        print("Building FAISS index...")
        word_index, faiss_index = self._build_faiss_index(category_vectors)

        # Update IAM policy
        print("Updating IAM policy for word embeddings access...")
        self._update_iam_policy(vector_table.table_arn)

        return category_vectors, faiss_index, word_index

    def _vector_table_is_active(self, table_name: str) -> bool:
        return vector_table_is_active(self.ddb, table_name)

    def _import_vectors(self, vector_table_name: str):
        """Download the word embeddings and import them into a new DynamoDB table"""
        # Download embeddings
        embeddings_files = get_embeddings_models(
            [DEFAULT_EMBEDDINGS_MODEL_URL], self.data_dir
        )

        # Prepare import directory
        import_dir = self.data_dir / "english_vectors_import"
        import_dir.mkdir(parents=True, exist_ok=True)

        # Process vectors and create import files
        print("Creating DynamoDB import files...")
        file_idx = 0
        vectors_fobj = gzip.open(import_dir / f"vectors_{file_idx}.ion.gz", "wb")
        batch = []
        count = 0

        for model in embeddings_files:
            for item in vector_generator(model):
                batch.append(item)
                if len(batch) >= 1_000:
                    simpleion.dump(
                        batch, vectors_fobj, binary=True, sequence_as_stream=True
                    )
                    count += len(batch)
                    batch = []
                if count >= 100_000:
                    vectors_fobj.close()
                    file_idx += 1
                    vectors_fobj = gzip.open(
                        import_dir / f"vectors_{file_idx}.ion.gz", "wb"
                    )
                    count = 0

        if batch:
            simpleion.dump(batch, vectors_fobj, binary=True, sequence_as_stream=True)
        vectors_fobj.close()

        print(f"Created {file_idx + 1} import files")

        # Upload to S3
        print(f"Uploading vectors to S3...")
        s3 = boto3.client("s3")
        for file in import_dir.glob("*.ion.gz"):
            key = f"english_vectors_import/{file.name}"
            print(f"Uploading {file.name}...")
            s3.upload_file(str(file), self.config_bucket, key)

        print("Upload complete")

        # Import to DynamoDB
        print(f"Importing vectors to DynamoDB table: {vector_table_name}")

        job = self.ddb.import_table(
            S3BucketSource={
                "S3Bucket": self.config_bucket,
                "S3KeyPrefix": "english_vectors_import",
            },
            InputFormat="ION",
            InputCompressionType="GZIP",
            TableCreationParameters={
                "TableName": vector_table_name,
                "AttributeDefinitions": [
                    {"AttributeName": "word", "AttributeType": "S"},
                ],
                "KeySchema": [
                    {"AttributeName": "word", "KeyType": "HASH"},
                ],
                "BillingMode": "PAY_PER_REQUEST",
            },
        )

        # Wait for import to complete
        import_arn = job["ImportTableDescription"]["ImportArn"]
        print("Waiting for DynamoDB import to complete...")
        while True:
            job_status = self.ddb.describe_import(ImportArn=import_arn)
            status = job_status["ImportTableDescription"]["ImportStatus"]
            if status != "IN_PROGRESS":
                break
            print(f"Import status: {status}")
            time.sleep(60)

        print(f"Import complete with status: {status}")

        if status != "COMPLETED":
            raise ConfigurationError(f"DynamoDB import failed with status: {status}")

        # Clean up S3 import files
        print("Cleaning up S3 import files...")
        for file in import_dir.glob("*.ion.gz"):
            key = f"english_vectors_import/{file.name}"
            s3.delete_object(Bucket=self.config_bucket, Key=key)

    def _build_category_vectors(self, vector_table) -> Dict:
        """Build category vectors from word embeddings"""
        category_vectors = {}
        batch = []
        vector_table_name = vector_table.name

        for w in self.word_map.keys():
            batch.append(w)
            if len(batch) == 100:
                result = self.ddb.batch_get_item(
                    RequestItems={
                        vector_table_name: {
                            "Keys": [{"word": {"S": word}} for word in batch]
                        }
                    },
                )
                for item in result["Responses"][vector_table_name]:
                    word = item["word"]["S"]
                    vector = [float(v["N"]) for v in item["vector"]["L"]]
                    category_vectors[word] = vector
                batch = []

        if batch:
            result = self.ddb.batch_get_item(
                RequestItems={
                    vector_table_name: {
                        "Keys": [{"word": {"S": word}} for word in batch]
                    }
                },
            )
            for item in result["Responses"][vector_table_name]:
                word = item["word"]["S"]
                vector = [float(v["N"]) for v in item["vector"]["L"]]
                category_vectors[word] = vector

        print(
            f"Built vectors for {len(category_vectors)}/{len(self.word_map)} category words"
        )
        return category_vectors

    def _build_faiss_index(
        self, category_vectors: Dict
    ) -> Tuple[List[str], faiss.Index]:
        """Build FAISS index from category vectors"""
        word_index = list(category_vectors.keys())
        d = len(next(iter(category_vectors.values())))

        index = faiss.index_factory(d, "Flat", faiss.METRIC_INNER_PRODUCT)
        index_array = np.array([v for v in category_vectors.values()]).astype(
            np.float32
        )
        faiss.normalize_L2(index_array)
        index.add(index_array)

        print(f"Built FAISS index with {index.ntotal} vectors")
        return word_index, index

    def _update_iam_policy(self, table_arn: str):
        """Update IAM policy to grant read access to the embeddings table"""
        try:
            word_embeddings_policy_arn = self.ssm.get_parameter(
                Name=f"{self.ssm_prefix}WordEmbeddingsPolicyArn"
            )["Parameter"]["Value"]

            policy_document = {
                "Version": "2012-10-17",
                "Statement": [
                    {
                        "Sid": "wordembeddings",
                        "Effect": "Allow",
                        "Action": [
                            "dynamodb:GetItem",
                            "dynamodb:BatchGetItem",
                            "dynamodb:Scan",
                            "dynamodb:Query",
                            "dynamodb:ConditionCheckItem",
                        ],
                        "Resource": table_arn,
                    }
                ],
            }

            # A policy keeps at most five versions, so don't add one that changes nothing.
            try:
                default_version = self.iam.get_policy(PolicyArn=word_embeddings_policy_arn)[
                    "Policy"
                ]["DefaultVersionId"]
                current_document = self.iam.get_policy_version(
                    PolicyArn=word_embeddings_policy_arn, VersionId=default_version
                )["PolicyVersion"]["Document"]
            except Exception as e:  # without read access, write the version as before
                print(f"Could not read the current IAM policy ({aws_error(e)}); updating it")
                current_document = None
            if current_document == policy_document:
                print("IAM policy already grants access to the embeddings table")
                return

            self.iam.create_policy_version(
                PolicyArn=word_embeddings_policy_arn,
                PolicyDocument=json.dumps(policy_document),
                SetAsDefault=True,
            )
            print("Updated IAM policy successfully")
        except Exception as e:
            if self.strict:
                raise ConfigurationError(
                    f"Could not update the word embeddings IAM policy ({aws_error(e)}); the categorization "
                    "functions can't read the word vectors table until it grants access."
                ) from e
            print(f"Warning: Could not update IAM policy: {aws_error(e)}")

    def save_category_vectors(self, category_vectors: Dict):
        """Save category vectors to file"""
        output_file = self.data_dir / "category_vectors.json"
        with open(output_file, "w") as f:
            json.dump(category_vectors, f)
        print(f"Saved category vectors to {output_file}")


# Files the functions find through the CategorizationConfig parameter, by configuration key
CONFIG_FILES = {
    "categoryTree": "labelcats.json",
    "metaclasses": "metaclasses.json",
    "mappings": "mappings.json",
    "categoryVectors": "category_vectors.json",
    "wordMap": "word_map.json",
    "brands": "marcas.json",
    "singularize": "singularize.json",
    "synonyms": "synonyms.json",
    "descriptors": "descriptors.json",
    "alwaysCategories": "always.json",
    "attributesSchema": "linted_attrs.json",
}

# Prefix of a configuration uploaded by upload_to_s3. Objects under it are never overwritten
# with other content, unlike the fixed data/ keys the notebooks write.
VERSIONED_KEY = re.compile(r"data/[0-9a-f]{16}/[^/]+")


def upload_to_s3(data_dir: Path, config_bucket: str, keep: Dict[str, str] = None) -> Dict[str, str]:
    """Upload the configuration files under a prefix of their own and return their keys.

    The functions only see the new files once save_ssm_configuration points the
    CategorizationConfig parameter at them, so an interrupted upload never mixes files
    from two releases. `keep` maps configuration keys to deployed files to reuse.
    """
    keep = keep or {}
    names = [name for key, name in CONFIG_FILES.items() if key not in keep]
    missing = [name for name in names if not (data_dir / name).exists()]
    if missing:
        raise ConfigurationError(f"Missing configuration files in {data_dir}: {', '.join(missing)}")
    digest = hashlib.sha256()
    for name in names:
        digest.update(name.encode() + (data_dir / name).read_bytes())
    prefix = f"data/{digest.hexdigest()[:16]}"

    print(f"Uploading configuration files to s3://{config_bucket}/{prefix}/")
    s3 = boto3.client("s3")
    paths = dict(keep)
    for key, name in CONFIG_FILES.items():
        if key in keep:
            continue
        print(f"Uploading {name}...")
        s3.upload_file(str(data_dir / name), config_bucket, f"{prefix}/{name}")
        paths[key] = f"{prefix}/{name}"

    print("Upload complete")
    return paths


def save_ssm_configuration(vector_table_name: str, paths: Dict[str, str], ssm_prefix: str = SSM_PREFIX):
    """Point the CategorizationConfig parameter at the uploaded files"""
    print("Saving configuration to SSM Parameter Store...")
    ssm = boto3.client("ssm")

    config = {
        "language": "english",
        "wordEmbeddingsTable": vector_table_name,
        **paths,
    }

    ssm.put_parameter(
        Name=f"{ssm_prefix}CategorizationConfig",
        Value=json.dumps(config),
        Type="String",
        Overwrite=True,
    )

    print(f"Saved configuration to {ssm_prefix}CategorizationConfig")


def generate_always_categories(category_tree: Dict, data_dir: Path):
    """Generate list of categories to always include (media categories)"""
    print("Generating always-include categories...")
    missing = [cat_id for cat_id in ALWAYS_CATEGORY_IDS if cat_id not in category_tree]
    if missing:
        raise ConfigurationError(
            f"Always-include categories not found in the GPC file: {', '.join(missing)}. "
            "Use the GPC release named in notebooks/README.md."
        )
    always_categories = get_child_category_ids(ALWAYS_CATEGORY_IDS, category_tree)

    output_file = data_dir / "always.json"
    with open(output_file, "w") as f:
        json.dump(always_categories, f)

    print(f"Generated {len(always_categories)} always-include categories")
    return always_categories


def validate_configuration(data_dir: Path, check_vectors: bool = True) -> None:
    """Fail if a generated file refers to a category ID that isn't in labelcats.json.

    The categorization functions look every ID up in the category tree, so one unknown ID
    (for example an always-include category from another GPC release) fails every request.
    """
    print("Checking generated files against the category tree...")
    load = lambda name: json.loads((data_dir / name).read_text())
    tree = load("labelcats.json")
    leaves = {cat_id for cat_id, cat in tree.items() if cat_id != "root" and not cat["childs"]}
    unknown = {
        "always.json": [i for i in load("always.json") if i not in tree],
        "word_map.json": sorted({i for ids in load("word_map.json").values() for i in ids if i not in tree}),
        "mappings.json": sorted({i for i in load("mappings.json")["id"].values() if i not in tree}),
        "linted_attrs.json": sorted(set(load("linted_attrs.json")) - leaves),
    }
    problems = [f"{name}: {', '.join(ids[:10])}" for name, ids in unknown.items() if ids]
    if check_vectors and (data_dir / "category_vectors.json").exists():
        stale = sorted(set(load("category_vectors.json")) - set(load("word_map.json")))
        if stale:
            problems.append(f"category_vectors.json has words not in word_map.json: {', '.join(stale[:10])}")
    if problems:
        raise ConfigurationError(
            "Generated files refer to categories that aren't in labelcats.json:\n  " + "\n  ".join(problems)
        )
    print("All generated files match the category tree")


def check_deployed_category_words(
    data_dir: Path, config_bucket: str, ssm_prefix: str = SSM_PREFIX
) -> Dict[str, str]:
    """With --skip-embeddings the deployed category vectors are kept, so the category words must not change.

    Reads the deployed files through the CategorizationConfig parameter and only accepts files under a
    prefix written by upload_to_s3, which is never overwritten. The fixed data/ keys the notebooks write
    can change after this check. Returns the deployed category vectors key to reuse.
    """
    s3 = boto3.client("s3")
    ssm = boto3.client("ssm")
    try:
        deployed_paths = json.loads(
            ssm.get_parameter(Name=f"{ssm_prefix}CategorizationConfig")["Parameter"]["Value"]
        )
        mutable = [
            deployed_paths[key] for key in ("wordMap", "categoryVectors") if not VERSIONED_KEY.fullmatch(deployed_paths[key])
        ]
        if mutable:
            raise ConfigurationError(
                f"The deployed configuration uses files that can still change ({', '.join(mutable)}), "
                "so its category vectors can't be kept. Run without --skip-embeddings."
            )
        deployed = json.loads(
            s3.get_object(Bucket=config_bucket, Key=deployed_paths["wordMap"])["Body"].read()
        )
        s3.head_object(Bucket=config_bucket, Key=deployed_paths["categoryVectors"])
    except (KeyError, ssm.exceptions.ParameterNotFound, s3.exceptions.ClientError) as e:
        raise ConfigurationError(
            f"No deployed category vectors to keep ({e}). Run without --skip-embeddings."
        )
    local = json.loads((data_dir / "word_map.json").read_text())
    if set(deployed) != set(local):
        added, removed = sorted(set(local) - set(deployed)), sorted(set(deployed) - set(local))
        raise ConfigurationError(
            "The category words differ from the deployed configuration "
            f"(added: {', '.join(added[:10]) or 'none'}; removed: {', '.join(removed[:10]) or 'none'}), "
            "so the deployed category vectors don't match. Run without --skip-embeddings."
        )
    return {"categoryVectors": deployed_paths["categoryVectors"]}


def main(argv: list[str] | None = None):
    """Main execution function"""
    parser = argparse.ArgumentParser(
        description="Configure Smart Product Onboarding categorization system",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Basic usage with GPC file
  python configure_categorization.py --gpc-file "data/GPC as of May 2026 v20260520 GB.json"
  
  # Keep the deployed category vectors (only when the category words are unchanged)
  python configure_categorization.py --gpc-file "data/GPC as of May 2026 v20260520 GB.json" --skip-embeddings

  # CI: configure a branch deployment from the shared GPC file, reusing the shared word vectors table
  python configure_categorization.py --stack-name pr-123-smart-product-onboarding \\
    --gpc-s3-uri s3://<shared-data-bucket>/category-trees/gpc/GPC_as_of_May_2026_v20260520_GB.json \\
    --require-existing-table --strict
        """,
    )

    gpc_source = parser.add_mutually_exclusive_group(required=True)
    gpc_source.add_argument(
        "--gpc-file",
        type=Path,
        help="Path to the GS1 GPC as of May 2026 (v20260520) JSON file (download from https://gpc-browser.gs1.org/)",
    )
    gpc_source.add_argument(
        "--gpc-s3-uri",
        help="s3://bucket/key of the GPC JSON file, downloaded into --data-dir (instead of --gpc-file)",
    )

    ssm_source = parser.add_mutually_exclusive_group()
    ssm_source.add_argument(
        "--ssm-prefix",
        default=SSM_PREFIX,
        help=f"SSM parameter prefix of the environment to configure (default: {SSM_PREFIX}). "
        "A branch deployment uses /ProductCategorization/<branch>-/",
    )
    ssm_source.add_argument(
        "--stack-name",
        help="Read the SSM parameter prefix from the SSMParameterPrefix output of this deployed stack",
    )

    parser.add_argument(
        "--require-existing-table",
        action="store_true",
        help="Fail if the word vectors table doesn't exist or isn't ACTIVE, instead of importing it",
    )

    parser.add_argument(
        "--strict",
        action="store_true",
        help="Fail if the word embeddings IAM policy can't be updated, instead of printing a warning",
    )

    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path("data"),
        help="Directory for data files (default: data/)",
    )

    parser.add_argument(
        "--skip-embeddings",
        action="store_true",
        help="Skip word embeddings and category vectors and keep the deployed category vectors. The upload stops if the category words differ from the deployed configuration; after changing the category tree, run without it (an existing word vectors table is reused)",
    )

    parser.add_argument(
        "--skip-upload",
        action="store_true",
        help="Skip uploading files to S3 (for testing)",
    )

    args = parser.parse_args(argv)

    # Validate GPC file exists
    if args.gpc_file is not None and not args.gpc_file.exists():
        print(f"Error: GPC file not found: {args.gpc_file}")
        print("\nDownload the GPC file from: https://gpc-browser.gs1.org/")
        sys.exit(1)

    try:
        # An empty value (e.g. an unset CI variable) must not fall back to the default deployment
        if args.stack_name == "":
            raise ConfigurationError("--stack-name is empty")
        if args.stack_name is not None:
            ssm_prefix = ssm_prefix_from_stack(args.stack_name)
        else:
            ssm_prefix = normalize_ssm_prefix(args.ssm_prefix)
        print(f"Using SSM parameter prefix: {ssm_prefix}")
        vector_table_name = f"{VECTOR_TABLE_PREFIX}english_vectors"

        # Check the shared table before the slow steps, so a branch run fails within seconds
        if args.require_existing_table:
            if not vector_table_is_active(boto3.client("dynamodb"), vector_table_name):
                raise missing_table_error(vector_table_name)
            print(f"Word vectors table {vector_table_name} is ACTIVE")

        if args.gpc_s3_uri is not None:
            args.gpc_file = download_gpc_file(args.gpc_s3_uri, args.data_dir)

        # Step 1: Process category tree
        print("\n" + "=" * 60)
        print("STEP 1: Processing Category Tree")
        print("=" * 60 + "\n")

        processor = CategoryTreeProcessor(args.gpc_file, args.data_dir)
        category_tree = processor.process_category_tree()
        attrs_dict = processor.process_attributes()

        # Step 2: Generate metaclasses
        print("\n" + "=" * 60)
        print("STEP 2: Generating Metaclasses")
        print("=" * 60 + "\n")

        generator = MetaclassGenerator(category_tree, args.data_dir)
        word_map, mappings_df, unique_leaves = generator.generate_metaclasses()
        generator.save_metaclasses(word_map, mappings_df, unique_leaves)

        # Step 3: Generate always-include categories
        print("\n" + "=" * 60)
        print("STEP 3: Generating Always-Include Categories")
        print("=" * 60 + "\n")

        always_categories = generate_always_categories(category_tree, args.data_dir)

        # Step 4: Process word embeddings

        if not args.skip_embeddings:
            print("\n" + "=" * 60)
            print("STEP 4: Processing Word Embeddings")
            print("=" * 60 + "\n")
            print(
                "WARNING: This step may take 30-60 minutes and will download ~1GB of data"
            )

            embeddings_processor = VectorEmbeddingsProcessor(
                word_map,
                args.data_dir,
                ssm_prefix=ssm_prefix,
                require_existing_table=args.require_existing_table,
                strict=args.strict,
            )
            category_vectors, faiss_index, word_index = (
                embeddings_processor.process_embeddings()
            )
            embeddings_processor.save_category_vectors(category_vectors)
        else:
            print("\n" + "=" * 60)
            print("STEP 4: Skipping Word Embeddings (--skip-embeddings)")
            print("=" * 60 + "\n")

        # Step 5: Upload to S3
        validate_configuration(args.data_dir, check_vectors=not args.skip_embeddings)
        if not args.skip_upload:
            print("\n" + "=" * 60)
            print("STEP 5: Uploading Configuration to S3")
            print("=" * 60 + "\n")

            ssm = boto3.client("ssm")
            config_bucket = ssm.get_parameter(Name=f"{ssm_prefix}ConfigurationBucket")["Parameter"]["Value"]

            keep = (
                check_deployed_category_words(args.data_dir, config_bucket, ssm_prefix)
                if args.skip_embeddings
                else None
            )
            paths = upload_to_s3(args.data_dir, config_bucket, keep)
        else:
            print("\n" + "=" * 60)
            print("STEP 5: Skipping S3 Upload (--skip-upload)")
            print("=" * 60 + "\n")

        # Step 6: Save SSM configuration
        if not args.skip_upload:
            print("\n" + "=" * 60)
            print("STEP 6: Saving SSM Configuration")
            print("=" * 60 + "\n")

            save_ssm_configuration(vector_table_name, paths, ssm_prefix)

        # Success message
        print("\n" + "=" * 60)
        print("CONFIGURATION COMPLETE!")
        print("=" * 60)
        print(
            "\nThe Smart Product Onboarding system is now configured and ready to use."
        )
        print(f"\nConfiguration files saved to: {args.data_dir}")
        if not args.skip_upload:
            print(f"Configuration uploaded to S3 bucket: {config_bucket}")
            print(f"SSM Parameter: {ssm_prefix}CategorizationConfig")

    except ConfigurationError as e:
        print(f"\nConfiguration Error: {e}", file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print(f"\nUnexpected Error: {e}", file=sys.stderr)
        import traceback

        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()
