import pytest

from tfdrift.live import LiveSnapshotError, parse_live, parse_live_file


def test_parse_live_file_against_bundled_example(examples_dir):
    resources = parse_live_file(examples_dir / "live_resources.json")
    by_id = {r.resource_id: r for r in resources}

    assert len(resources) == 5
    assert "sg-0debug000000000001" in by_id  # unmanaged resource present

    web_sg = by_id["sg-0a1b2c3d4e5f67890"]
    assert web_sg.resource_type == "aws_security_group"
    # live resources have no Terraform address
    assert web_sg.address == ""
    assert web_sg.attributes["name"] == "web-sg"


def test_parse_live_file_not_found(tmp_path):
    missing = tmp_path / "does-not-exist.json"
    with pytest.raises(LiveSnapshotError, match="not found"):
        parse_live_file(missing)


def test_parse_live_file_invalid_json(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    with pytest.raises(LiveSnapshotError, match="not valid JSON"):
        parse_live_file(bad)


def test_parse_live_rejects_missing_resources_key():
    with pytest.raises(LiveSnapshotError, match="missing 'resources' key"):
        parse_live({"not_resources": []})


def test_parse_live_rejects_non_dict_input():
    with pytest.raises(LiveSnapshotError):
        parse_live(["not", "a", "dict"])


def test_parse_live_requires_id_and_resource_type():
    with pytest.raises(LiveSnapshotError, match="missing 'id' or 'resource_type'"):
        parse_live({"resources": [{"resource_type": "aws_instance"}]})

    with pytest.raises(LiveSnapshotError, match="missing 'id' or 'resource_type'"):
        parse_live({"resources": [{"id": "i-1"}]})


def test_parse_live_defaults_missing_attributes_to_empty_dict():
    resources = parse_live({"resources": [{"id": "i-1", "resource_type": "aws_instance"}]})
    assert resources[0].attributes == {}


def test_parse_live_coerces_numeric_id_to_string():
    resources = parse_live({"resources": [{"id": 12345, "resource_type": "aws_instance"}]})
    assert resources[0].resource_id == "12345"


def test_parse_live_empty_resources_list():
    assert parse_live({"resources": []}) == []
