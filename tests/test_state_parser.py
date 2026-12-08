import json

import pytest

from tfdrift.state_parser import StateParseError, parse_state, parse_state_file


def test_parse_state_file_against_bundled_example(examples_dir):
    resources = parse_state_file(examples_dir / "terraform.tfstate")
    by_id = {r.resource_id: r for r in resources}

    assert len(resources) == 5
    assert set(by_id) == {
        "sg-0a1b2c3d4e5f67890",
        "acme-prod-data-bucket",
        "deploy-role",
        "i-0123456789abcdef0",
        "acme-prod-db",
    }

    web_sg = by_id["sg-0a1b2c3d4e5f67890"]
    assert web_sg.resource_type == "aws_security_group"
    assert web_sg.address == "aws_security_group.web"
    assert web_sg.attributes["name"] == "web-sg"
    # internal bookkeeping fields must not leak into comparable attributes
    assert "id" not in web_sg.attributes
    assert "arn" not in web_sg.attributes


def test_parse_state_file_not_found(tmp_path):
    missing = tmp_path / "does-not-exist.tfstate"
    with pytest.raises(StateParseError, match="not found"):
        parse_state_file(missing)


def test_parse_state_file_invalid_json(tmp_path):
    bad = tmp_path / "bad.tfstate"
    bad.write_text("not valid json {{{")
    with pytest.raises(StateParseError, match="not valid JSON"):
        parse_state_file(bad)


def test_parse_state_rejects_missing_resources_key():
    with pytest.raises(StateParseError, match="missing 'resources' key"):
        parse_state({"version": 4})


def test_parse_state_rejects_non_dict_input():
    with pytest.raises(StateParseError):
        parse_state(["not", "a", "dict"])


def test_parse_state_rejects_unsupported_version():
    with pytest.raises(StateParseError, match="Unsupported Terraform state version"):
        parse_state({"version": 3, "resources": []})


def test_parse_state_skips_data_sources():
    raw = {
        "version": 4,
        "resources": [
            {
                "mode": "data",
                "type": "aws_ami",
                "name": "latest",
                "instances": [{"attributes": {"id": "ami-123"}}],
            }
        ],
    }
    assert parse_state(raw) == []


def test_parse_state_skips_instances_with_no_id():
    raw = {
        "version": 4,
        "resources": [
            {
                "mode": "managed",
                "type": "aws_instance",
                "name": "planned_only",
                "instances": [{"attributes": {}}],
            }
        ],
    }
    assert parse_state(raw) == []


def test_parse_state_builds_module_scoped_address():
    raw = {
        "version": 4,
        "resources": [
            {
                "mode": "managed",
                "type": "aws_instance",
                "name": "app",
                "module": "module.network",
                "instances": [{"attributes": {"id": "i-1"}}],
            }
        ],
    }
    resources = parse_state(raw)
    assert resources[0].address == "module.network.aws_instance.app"


def test_parse_state_builds_indexed_address_for_count_or_for_each():
    raw = {
        "version": 4,
        "resources": [
            {
                "mode": "managed",
                "type": "aws_instance",
                "name": "worker",
                "instances": [
                    {"attributes": {"id": "i-1"}, "index_key": 0},
                    {"attributes": {"id": "i-2"}, "index_key": "named"},
                ],
            }
        ],
    }
    resources = parse_state(raw)
    addresses = {r.resource_id: r.address for r in resources}
    assert addresses["i-1"] == "aws_instance.worker[0]"
    assert addresses["i-2"] == "aws_instance.worker['named']"


def test_parse_state_excludes_ignored_bookkeeping_attributes():
    raw = {
        "version": 4,
        "resources": [
            {
                "mode": "managed",
                "type": "aws_instance",
                "name": "app",
                "instances": [
                    {
                        "attributes": {
                            "id": "i-1",
                            "arn": "arn:aws:ec2:...",
                            "timeouts": {"create": "10m"},
                            "tags_all": {"Environment": "production"},
                            "instance_type": "t3.medium",
                        }
                    }
                ],
            }
        ],
    }
    resources = parse_state(raw)
    assert resources[0].attributes == {"instance_type": "t3.medium"}


def test_parse_state_file_accepts_path_as_string(examples_dir):
    resources = parse_state_file(str(examples_dir / "terraform.tfstate"))
    assert len(resources) == 5


def test_parse_state_file_round_trips_through_json(tmp_path, examples_dir):
    raw = json.loads((examples_dir / "terraform.tfstate").read_text())
    out = tmp_path / "copy.tfstate"
    out.write_text(json.dumps(raw))
    assert parse_state_file(out) == parse_state_file(examples_dir / "terraform.tfstate")
