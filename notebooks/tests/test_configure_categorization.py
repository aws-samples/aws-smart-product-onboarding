# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0

import sys
from pathlib import Path
from unittest.mock import MagicMock

import boto3
import pytest
from botocore.exceptions import ClientError
from botocore.stub import Stubber

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from amzn_smart_product_onboarding_metaclasses.text_cleaner import TextCleaner  # noqa: E402

import configure_categorization as cc  # noqa: E402

TABLE = f"{cc.VECTOR_TABLE_PREFIX}english_vectors"


def _node(level, code, title, childs=None):
    return {
        "Level": level,
        "Code": code,
        "Title": title,
        "Definition": f"{title} definition",
        "DefinitionExcludes": None,
        "Active": True,
        "Childs": childs or [],
    }


def _processor(table_status):
    """A VectorEmbeddingsProcessor with a stubbed DynamoDB client and no other AWS calls."""
    processor = cc.VectorEmbeddingsProcessor.__new__(cc.VectorEmbeddingsProcessor)
    processor.word_map = {"skate": ["10008489"], "asbestos": ["10008511"]}
    processor.data_dir = Path(".")
    processor.config_bucket = "bucket"
    processor.ssm_prefix = cc.SSM_PREFIX
    processor.require_existing_table = False
    processor.strict = False
    processor.ddb = boto3.client(
        "dynamodb", region_name="us-east-1", aws_access_key_id="testing", aws_secret_access_key="testing"
    )
    processor.ddbr = MagicMock()
    processor.ssm = MagicMock()
    processor.iam = MagicMock()
    stubber = Stubber(processor.ddb)
    if table_status is None:
        stubber.add_client_error("describe_table", "ResourceNotFoundException", expected_params={"TableName": TABLE})
    elif table_status == "denied":
        stubber.add_client_error("describe_table", "AccessDeniedException", expected_params={"TableName": TABLE})
    else:
        stubber.add_response("describe_table", {"Table": {"TableStatus": table_status}}, {"TableName": TABLE})
    stubber.activate()
    return processor


def test_existing_active_table_is_reused_and_category_vectors_rebuilt(monkeypatch):
    processor = _processor("ACTIVE")
    processor._import_vectors = MagicMock()
    processor._build_category_vectors = MagicMock(return_value={"skate": [1.0, 0.0], "asbestos": [0.0, 1.0]})

    category_vectors, index, word_index = processor.process_embeddings()

    processor._import_vectors.assert_not_called()
    processor._build_category_vectors.assert_called_once_with(processor.ddbr.Table.return_value)
    processor.ddbr.Table.assert_called_once_with(TABLE)
    assert set(category_vectors) == {"skate", "asbestos"}
    assert index.ntotal == 2


def test_missing_table_is_imported():
    processor = _processor(None)
    processor._import_vectors = MagicMock()
    processor._build_category_vectors = MagicMock(return_value={"skate": [1.0, 0.0]})

    processor.process_embeddings()

    processor._import_vectors.assert_called_once_with(TABLE)


def test_denied_table_check_names_the_missing_permission():
    processor = _processor("denied")
    processor._import_vectors = MagicMock()

    with pytest.raises(cc.ConfigurationError, match="dynamodb:DescribeTable"):
        processor.process_embeddings()
    processor._import_vectors.assert_not_called()


def test_table_that_is_not_active_raises():
    processor = _processor("CREATING")
    processor._import_vectors = MagicMock()

    with pytest.raises(cc.ConfigurationError, match="CREATING"):
        processor.process_embeddings()
    processor._import_vectors.assert_not_called()


def _policy_processor(current_resource):
    processor = cc.VectorEmbeddingsProcessor.__new__(cc.VectorEmbeddingsProcessor)
    processor.ssm_prefix = cc.SSM_PREFIX
    processor.strict = False
    processor.ssm = MagicMock()
    processor.ssm.get_parameter.return_value = {"Parameter": {"Value": "policy-arn"}}
    processor.iam = MagicMock()
    processor.iam.get_policy.return_value = {"Policy": {"DefaultVersionId": "v2"}}
    statement = {
        "Sid": "wordembeddings",
        "Effect": "Allow",
        "Action": [
            "dynamodb:GetItem",
            "dynamodb:BatchGetItem",
            "dynamodb:Scan",
            "dynamodb:Query",
            "dynamodb:ConditionCheckItem",
        ],
        "Resource": current_resource,
    }
    processor.iam.get_policy_version.return_value = {
        "PolicyVersion": {"Document": {"Version": "2012-10-17", "Statement": [statement]}}
    }
    return processor


def test_policy_version_is_not_added_when_access_is_unchanged():
    processor = _policy_processor("table-arn")

    processor._update_iam_policy("table-arn")

    processor.iam.create_policy_version.assert_not_called()


def test_policy_version_is_added_for_a_new_table():
    processor = _policy_processor("other-table-arn")

    processor._update_iam_policy("table-arn")

    document = cc.json.loads(processor.iam.create_policy_version.call_args.kwargs["PolicyDocument"])
    assert document["Statement"][0]["Resource"] == "table-arn"


def test_policy_version_is_added_when_the_current_policy_cannot_be_read():
    processor = _policy_processor("table-arn")
    processor.iam.get_policy.side_effect = Exception("AccessDenied")

    processor._update_iam_policy("table-arn")

    processor.iam.create_policy_version.assert_called_once()


DEPLOYED_PATHS = {
    "wordMap": "data/0123456789abcdef/word_map.json",
    "categoryVectors": "data/0123456789abcdef/category_vectors.json",
}


def _client(name):
    return boto3.client(name, region_name="us-east-1", aws_access_key_id="testing", aws_secret_access_key="testing")


def _deployed(monkeypatch, word_map, paths=DEPLOYED_PATHS):
    """Stub the deployed configuration: the SSM pointer, then the files it points at."""
    s3, ssm = _client("s3"), _client("ssm")
    s3_stub, ssm_stub = Stubber(s3), Stubber(ssm)
    ssm_stub.add_response("get_parameter", {"Parameter": {"Value": cc.json.dumps(paths)}})
    if word_map is None:
        s3_stub.add_client_error("get_object", "NoSuchKey")
    else:
        s3_stub.add_response(
            "get_object",
            {"Body": cc.io.BytesIO(cc.json.dumps(word_map).encode())},
            {"Bucket": "bucket", "Key": DEPLOYED_PATHS["wordMap"]},
        )
        s3_stub.add_response("head_object", {}, {"Bucket": "bucket", "Key": DEPLOYED_PATHS["categoryVectors"]})
    s3_stub.activate()
    ssm_stub.activate()
    monkeypatch.setattr(cc.boto3, "client", lambda name, *a, **k: {"s3": s3, "ssm": ssm}[name])


def test_skip_embeddings_keeps_vectors_when_category_words_match(tmp_path, monkeypatch):
    _write_config(tmp_path, always=["10"])
    _deployed(monkeypatch, {"lamp": ["10"]})

    keep = cc.check_deployed_category_words(tmp_path, "bucket")

    assert keep == {"categoryVectors": DEPLOYED_PATHS["categoryVectors"]}


def _full_config(path):
    _write_config(path, always=["10"], vectors={"lamp": [1.0]})
    for name in ("metaclasses.json", "marcas.json", "singularize.json", "synonyms.json", "descriptors.json"):
        (path / name).write_text("{}")


def test_upload_puts_each_release_under_its_own_prefix(tmp_path, monkeypatch):
    _full_config(tmp_path)
    s3 = MagicMock()
    monkeypatch.setattr(cc.boto3, "client", lambda *a, **k: s3)

    paths = cc.upload_to_s3(tmp_path, "bucket")

    prefix = paths["categoryTree"].rsplit("/", 1)[0]
    assert prefix.startswith("data/") and prefix != "data"
    assert set(paths) == set(cc.CONFIG_FILES)
    assert all(p == f"{prefix}/{cc.CONFIG_FILES[k]}" for k, p in paths.items())
    assert {c.args[2] for c in s3.upload_file.call_args_list} == set(paths.values())

    (tmp_path / "always.json").write_text('["10", "10"]')
    assert cc.upload_to_s3(tmp_path, "bucket")["categoryTree"] != paths["categoryTree"]


def test_upload_reuses_kept_files(tmp_path, monkeypatch):
    _full_config(tmp_path)
    (tmp_path / "category_vectors.json").unlink()
    s3 = MagicMock()
    monkeypatch.setattr(cc.boto3, "client", lambda *a, **k: s3)

    paths = cc.upload_to_s3(tmp_path, "bucket", keep={"categoryVectors": DEPLOYED_PATHS["categoryVectors"]})

    assert paths["categoryVectors"] == DEPLOYED_PATHS["categoryVectors"]
    assert not any(c.args[0].endswith("category_vectors.json") for c in s3.upload_file.call_args_list)


def test_ssm_configuration_points_at_the_uploaded_files(monkeypatch):
    ssm = MagicMock()
    monkeypatch.setattr(cc.boto3, "client", lambda *a, **k: ssm)
    paths = {key: f"data/abc/{name}" for key, name in cc.CONFIG_FILES.items()}

    cc.save_ssm_configuration(TABLE, paths)

    config = cc.json.loads(ssm.put_parameter.call_args.kwargs["Value"])
    assert config == {"language": "english", "wordEmbeddingsTable": TABLE, **paths}


def test_skip_embeddings_fails_when_category_words_changed(tmp_path, monkeypatch):
    _write_config(tmp_path, always=["10"])
    _deployed(monkeypatch, {"lamp": ["10"], "bassinet": ["10"]})

    with pytest.raises(cc.ConfigurationError, match="removed: bassinet"):
        cc.check_deployed_category_words(tmp_path, "bucket")


def test_skip_embeddings_fails_without_deployed_vectors(tmp_path, monkeypatch):
    _write_config(tmp_path, always=["10"])
    _deployed(monkeypatch, None)

    with pytest.raises(cc.ConfigurationError, match="No deployed category vectors"):
        cc.check_deployed_category_words(tmp_path, "bucket")


@pytest.mark.parametrize("key", ["wordMap", "categoryVectors"])
def test_skip_embeddings_fails_on_files_that_can_change(tmp_path, monkeypatch, key):
    # The notebooks write fixed data/ keys, so files there can be replaced after the check.
    _write_config(tmp_path, always=["10"])
    paths = {**DEPLOYED_PATHS, key: f"data/{cc.CONFIG_FILES[key]}"}
    _deployed(monkeypatch, {"lamp": ["10"]}, paths)

    with pytest.raises(cc.ConfigurationError, match=f"can still change \\(data/{cc.CONFIG_FILES[key]}\\)"):
        cc.check_deployed_category_words(tmp_path, "bucket")


def test_attribute_schema_is_uploaded_with_the_configuration(tmp_path, monkeypatch):
    _full_config(tmp_path)
    s3 = MagicMock()
    monkeypatch.setattr(cc.boto3, "client", lambda *a, **k: s3)

    paths = cc.upload_to_s3(tmp_path, "bucket")

    assert paths["attributesSchema"] == paths["categoryTree"].rsplit("/", 1)[0] + "/linted_attrs.json"
    (tmp_path / "linted_attrs.json").write_text('{"10": {"attributes_schema": null}}')
    assert cc.upload_to_s3(tmp_path, "bucket")["attributesSchema"] != paths["attributesSchema"]


def test_missing_always_category_raises(tmp_path):
    tree = {cat_id: {"childs": []} for cat_id in cc.ALWAYS_CATEGORY_IDS[1:]}

    with pytest.raises(cc.ConfigurationError, match=cc.ALWAYS_CATEGORY_IDS[0]):
        cc.generate_always_categories(tree, tmp_path)


def _write_config(path, always, vectors=None):
    tree = {
        "root": {"id": "root", "childs": [{"id": "1"}]},
        "1": {"id": "1", "childs": [{"id": "10"}]},
        "10": {"id": "10", "childs": []},
    }
    files = {
        "labelcats.json": tree,
        "always.json": always,
        "word_map.json": {"lamp": ["10"]},
        "mappings.json": {"name": {"0": "lamp"}, "id": {"0": "10"}},
        "linted_attrs.json": {"10": {}},
    }
    if vectors is not None:
        files["category_vectors.json"] = vectors
    for name, content in files.items():
        (path / name).write_text(cc.json.dumps(content))


def test_consistent_configuration_passes(tmp_path):
    _write_config(tmp_path, always=["10"], vectors={"lamp": [1.0]})

    cc.validate_configuration(tmp_path)


def test_always_category_from_another_release_fails(tmp_path):
    _write_config(tmp_path, always=["10", "10008494"])

    with pytest.raises(cc.ConfigurationError, match="always.json: 10008494"):
        cc.validate_configuration(tmp_path)


def test_category_vectors_from_another_release_fail(tmp_path):
    _write_config(tmp_path, always=["10"], vectors={"lamp": [1.0], "bassinet": [0.5]})

    with pytest.raises(cc.ConfigurationError, match="bassinet"):
        cc.validate_configuration(tmp_path)


def test_skip_embeddings_ignores_local_category_vectors(tmp_path):
    _write_config(tmp_path, always=["10"], vectors={"lamp": [1.0], "bassinet": [0.5]})

    cc.validate_configuration(tmp_path, check_vectors=False)


@pytest.mark.parametrize(
    "gpc",
    [[], {}, {"Schema": []}, {"Schema": [{"Code": 1, "Title": "x"}]}],
)
def test_unexpected_gpc_format_raises(gpc):
    with pytest.raises(cc.ConfigurationError, match="Unexpected GPC file format"):
        cc.validate_gpc(gpc)


def test_gpc_tree_is_parsed():
    gpc = {
        "Schema": [
            _node(
                1,
                14000000,
                "Lighting",
                [
                    _node(
                        2,
                        14010000,
                        "Lighting",
                        [_node(3, 14010100, "Lamps", [_node(4, 10008494, "Lamp", [_node(5, 20000001, "Colour")])])],
                    )
                ],
            )
        ]
    }
    cc.validate_gpc(gpc)

    tree = {cat["id"]: cat for cat in cc.iterate_category_tree(gpc["Schema"][0])}

    assert set(tree) == {"14000000", "14010000", "14010100", "10008494"}
    assert tree["10008494"]["childs"] == []
    assert [p["id"] for p in tree["10008494"]["full_path"]] == ["14000000", "14010000", "14010100", "10008494"]


@pytest.mark.parametrize(
    "title, expected",
    [
        ("Asbestos Management", "asbestos management"),
        ("Blu-ray", "blu ray"),
    ],
)
def test_singularize_exceptions(title, expected):
    cleaner = TextCleaner(
        singularize=cc.DEFAULT_SINGULARIZE_EXCEPTIONS,
        synonyms=cc.DEFAULT_SYNONYMS,
        descriptors=cc.DEFAULT_DESCRIPTORS,
    )

    assert cleaner.clean_text(title) == expected


# --- environment selection, shared table and strict mode ---

BRANCH_PREFIX = "/ProductCategorization/pr-123-/"
DEMO_CONFIG = "/ProductCategorization/CategorizationConfig"


class FakeSsm:
    """Records every parameter name the script reads or writes."""

    class exceptions:
        ParameterNotFound = type("ParameterNotFound", (Exception,), {})

    def __init__(self, values):
        self.values = dict(values)
        self.names = []

    def get_parameter(self, Name):
        self.names.append(Name)
        if Name not in self.values:
            raise self.exceptions.ParameterNotFound(Name)
        return {"Parameter": {"Value": self.values[Name]}}

    def put_parameter(self, Name, Value, **kwargs):
        self.names.append(Name)
        self.values[Name] = Value


def _ddb(table_status):
    ddb = _client("dynamodb")
    stubber = Stubber(ddb)
    for _ in range(2):  # the early check in main, then process_embeddings
        if table_status is None:
            stubber.add_client_error("describe_table", "ResourceNotFoundException")
        else:
            stubber.add_response("describe_table", {"Table": {"TableStatus": table_status}})
    stubber.activate()
    return ddb


def _run_main(monkeypatch, tmp_path, argv, table_status="ACTIVE", iam=None, steps=None):
    """Run main() with the local processing steps and every AWS client faked; return the fake SSM client."""
    ssm = FakeSsm(
        {
            f"{BRANCH_PREFIX}ConfigurationBucket": "branch-bucket",
            f"{BRANCH_PREFIX}WordEmbeddingsPolicyArn": "branch-policy",
            "/ProductCategorization/ConfigurationBucket": "demo-bucket",
            "/ProductCategorization/WordEmbeddingsPolicyArn": "demo-policy",
            DEMO_CONFIG: "{}",
        }
    )
    clients = {
        "ssm": ssm,
        "dynamodb": _ddb(table_status),
        "iam": iam or MagicMock(),
        "s3": MagicMock(),
        "cloudformation": MagicMock(),
    }
    clients["cloudformation"].describe_stacks.return_value = {
        "Stacks": [{"Outputs": [{"OutputKey": "SSMParameterPrefix", "OutputValue": BRANCH_PREFIX.rstrip("/")}]}]
    }
    monkeypatch.setattr(cc.boto3, "client", lambda name, *a, **k: clients[name])
    ddbr = MagicMock()
    ddbr.Table.return_value.table_arn = "table-arn"
    monkeypatch.setattr(cc.boto3, "resource", lambda *a, **k: ddbr)

    tree = MagicMock()
    steps = [] if steps is None else steps
    monkeypatch.setattr(cc, "CategoryTreeProcessor", lambda *a: steps.append("tree") or tree)
    generator = MagicMock()
    generator.generate_metaclasses.return_value = ({"lamp": ["10"]}, None, None)
    monkeypatch.setattr(cc, "MetaclassGenerator", lambda *a: generator)
    monkeypatch.setattr(cc, "generate_always_categories", lambda *a: [])
    monkeypatch.setattr(cc, "validate_configuration", lambda *a, **k: None)
    monkeypatch.setattr(cc, "upload_to_s3", lambda data_dir, bucket, keep=None: {"bucket": bucket})
    monkeypatch.setattr(
        cc.VectorEmbeddingsProcessor, "_build_category_vectors", lambda self, table: {"lamp": [1.0, 0.0]}
    )
    monkeypatch.setattr(cc.VectorEmbeddingsProcessor, "_import_vectors", MagicMock())
    gpc = tmp_path / "gpc.json"
    gpc.write_text("{}")

    cc.main(["--gpc-file", str(gpc), "--data-dir", str(tmp_path), *argv])
    return ssm, clients


@pytest.mark.parametrize(
    "argv",
    [
        ["--ssm-prefix", BRANCH_PREFIX],
        ["--ssm-prefix", "/ProductCategorization/pr-123-"],
        ["--stack-name", "pr-123-smart-product-onboarding"],
    ],
)
def test_prefixed_run_never_touches_the_default_parameters(monkeypatch, tmp_path, argv):
    ssm, clients = _run_main(monkeypatch, tmp_path, argv)

    assert ssm.names and all(name.startswith(BRANCH_PREFIX) for name in ssm.names)
    assert ssm.values[DEMO_CONFIG] == "{}"
    config = cc.json.loads(ssm.values[f"{BRANCH_PREFIX}CategorizationConfig"])
    assert config["bucket"] == "branch-bucket"
    assert clients["iam"].create_policy_version.call_args.kwargs["PolicyArn"] == "branch-policy"


def test_default_run_uses_the_default_parameters(monkeypatch, tmp_path):
    ssm, _ = _run_main(monkeypatch, tmp_path, [])

    assert DEMO_CONFIG in ssm.names
    assert not any(name.startswith(BRANCH_PREFIX) for name in ssm.names)


@pytest.mark.parametrize("status", [None, "CREATING"])
def test_require_existing_table_fails_without_an_active_table(monkeypatch, tmp_path, status):
    steps = []
    with pytest.raises(SystemExit) as exc:
        _run_main(
            monkeypatch, tmp_path, ["--ssm-prefix", BRANCH_PREFIX, "--require-existing-table"], status, steps=steps
        )

    assert exc.value.code == 1
    assert steps == []  # fails before processing the category tree
    cc.VectorEmbeddingsProcessor._import_vectors.assert_not_called()


def test_missing_table_is_never_imported_with_require_existing_table():
    processor = _processor(None)
    processor.require_existing_table = True
    processor._import_vectors = MagicMock()

    with pytest.raises(cc.ConfigurationError, match="--require-existing-table never creates it"):
        processor.process_embeddings()
    processor._import_vectors.assert_not_called()


def test_require_existing_table_reuses_an_active_table(monkeypatch, tmp_path):
    ssm, _ = _run_main(monkeypatch, tmp_path, ["--ssm-prefix", BRANCH_PREFIX, "--require-existing-table"])

    assert f"{BRANCH_PREFIX}CategorizationConfig" in ssm.values
    cc.VectorEmbeddingsProcessor._import_vectors.assert_not_called()


def _failing_iam():
    iam = MagicMock()
    iam.create_policy_version.side_effect = Exception("AccessDenied")
    return iam


def test_strict_run_fails_when_the_iam_policy_cannot_be_updated(monkeypatch, tmp_path):
    with pytest.raises(SystemExit) as exc:
        _run_main(monkeypatch, tmp_path, ["--ssm-prefix", BRANCH_PREFIX, "--strict"], iam=_failing_iam())

    assert exc.value.code == 1


def test_strict_run_writes_no_configuration_when_the_iam_update_fails(monkeypatch, tmp_path):
    captured = {}
    real = FakeSsm.put_parameter
    monkeypatch.setattr(FakeSsm, "put_parameter", lambda self, **k: captured.update(k) or real(self, **k))
    with pytest.raises(SystemExit):
        _run_main(monkeypatch, tmp_path, ["--ssm-prefix", BRANCH_PREFIX, "--strict"], iam=_failing_iam())

    assert captured == {}


def test_iam_failure_is_a_warning_without_strict(monkeypatch, tmp_path):
    ssm, _ = _run_main(monkeypatch, tmp_path, ["--ssm-prefix", BRANCH_PREFIX], iam=_failing_iam())

    assert f"{BRANCH_PREFIX}CategorizationConfig" in ssm.values


def test_gpc_file_is_downloaded_from_s3(monkeypatch, tmp_path):
    s3 = MagicMock()
    monkeypatch.setattr(cc.boto3, "client", lambda *a, **k: s3)

    path = cc.download_gpc_file("s3://shared-bucket/category-trees/gpc/GPC.json", tmp_path)

    assert path == tmp_path / "s3-download" / "GPC.json"  # never replaces a file saved in data_dir
    s3.download_file.assert_called_once_with("shared-bucket", "category-trees/gpc/GPC.json", str(path))


@pytest.mark.parametrize(
    "uri", ["https://bucket/key.json", "s3://bucket", "s3://bucket/dir/", "s3:///key.json", "s3://bucket/a/.."]
)
def test_bad_gpc_s3_uri_raises(tmp_path, uri):
    with pytest.raises(cc.ConfigurationError, match="s3://bucket/key.json"):
        cc.download_gpc_file(uri, tmp_path)


@pytest.mark.parametrize("prefix", ["ProductCategorization/", "/", "", "/ProductCategorization/pr-123- "])
def test_bad_ssm_prefix_raises(prefix):
    with pytest.raises(cc.ConfigurationError, match="absolute path"):
        cc.normalize_ssm_prefix(prefix)


def test_empty_stack_name_does_not_fall_back_to_the_default_deployment(monkeypatch, tmp_path):
    steps = []
    with pytest.raises(SystemExit) as exc:
        _run_main(monkeypatch, tmp_path, ["--stack-name", ""], steps=steps)

    assert exc.value.code == 1
    assert steps == []


def test_empty_gpc_s3_uri_is_rejected(monkeypatch, tmp_path, capsys):
    ssm = FakeSsm({})
    monkeypatch.setattr(cc.boto3, "client", lambda name, *a, **k: ssm)
    with pytest.raises(SystemExit) as exc:
        cc.main(["--gpc-s3-uri", "", "--data-dir", str(tmp_path)])

    assert exc.value.code == 1
    assert "--gpc-s3-uri must look like s3://bucket/key.json" in capsys.readouterr().err


def test_require_existing_table_is_checked_with_skip_embeddings(monkeypatch, tmp_path):
    steps = []
    with pytest.raises(SystemExit):
        _run_main(
            monkeypatch,
            tmp_path,
            ["--ssm-prefix", BRANCH_PREFIX, "--require-existing-table", "--skip-embeddings"],
            "CREATING",
            steps=steps,
        )

    assert steps == []


def test_gpc_s3_key_is_passed_unchanged(monkeypatch, tmp_path):
    s3 = MagicMock()
    monkeypatch.setattr(cc.boto3, "client", lambda *a, **k: s3)

    cc.download_gpc_file("s3://shared-bucket/category-trees/GPC#2?.json", tmp_path)

    assert s3.download_file.call_args.args[:2] == ("shared-bucket", "category-trees/GPC#2?.json")


@pytest.mark.parametrize(
    "call",
    [
        lambda: cc.ssm_prefix_from_stack("pr-123-smart-product-onboarding"),
        lambda: cc.download_gpc_file("s3://shared-bucket/gpc.json", Path("/nonexistent-dir-for-test")),
    ],
)
def test_denied_lookups_do_not_print_the_caller_arn(monkeypatch, tmp_path, call):
    account = "9" * 12
    arn = f"arn:aws:sts::{account}:assumed-role/ci/session"
    denied = ClientError({"Error": {"Code": "AccessDenied", "Message": f"User: {arn} is not authorized"}}, "Op")
    client = MagicMock()
    client.exceptions.ClientError = ClientError
    client.describe_stacks.side_effect = denied
    client.download_file.side_effect = denied
    monkeypatch.setattr(cc.boto3, "client", lambda *a, **k: client)
    monkeypatch.setattr(cc.Path, "mkdir", lambda *a, **k: None)

    with pytest.raises(cc.ConfigurationError) as exc:
        call()

    assert "AccessDenied" in str(exc.value)
    assert account not in str(exc.value) and exc.value.__cause__ is None


def test_strict_iam_failure_does_not_print_the_caller_arn(monkeypatch, tmp_path, capsys):
    account = "9" * 12
    iam = MagicMock()
    for method in (iam.get_policy, iam.create_policy_version):
        method.side_effect = ClientError(
            {"Error": {"Code": "AccessDenied", "Message": f"User: arn:aws:sts::{account}:assumed-role/ci/s"}}, "Op"
        )
    with pytest.raises(SystemExit):
        _run_main(monkeypatch, tmp_path, ["--ssm-prefix", BRANCH_PREFIX, "--strict"], iam=iam)

    out = capsys.readouterr()
    assert "AccessDenied" in out.err
    assert account not in out.out + out.err
