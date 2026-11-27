import pytest

from review_map.config import Config, ConfigError, load_config, parse_config


def test_defaults_without_config_file():
    assert load_config(None) == Config()
    assert Config().crap_threshold == 30


def test_full_config_is_parsed(tmp_path):
    path = tmp_path / "review-map.json"
    path.write_text('\ufeff{"crapThreshold": 15, "exclude": ["docs/*"], "layerRule": "adjacent",'
                    ' "layers": [{"name": "ui", "paths": ["ui/*"]}, {"name": "core", "paths": ["core/*"]}],'
                    ' "allow": [["core", "ui"]]}', encoding="utf-8")
    config = load_config(path)
    assert config.crap_threshold == 15.0 and config.exclude == ("docs/*",)
    assert [layer.name for layer in config.layers] == ["ui", "core"]
    assert config.layer_rule == "adjacent" and config.allow == {("core", "ui")}


@pytest.mark.parametrize("data, message", [
    ([], "must be a JSON object"),
    ({"crapTreshold": 5}, "unknown key(s) in config: crapTreshold"),
    ({"crapThreshold": True}, "crapThreshold must be a positive number"),
    ({"crapThreshold": 0}, "crapThreshold must be a positive number"),
    ({"layerRule": "up"}, "layerRule must be one of down, adjacent"),
    ({"exclude": "docs/*"}, "exclude must be a list"),
    ({"layers": {"name": "a"}}, "layers must be a list"),
    ({"layers": [{"name": "a"}]}, "layers[0].paths must be a list"),
    ({"layers": [{"name": "a", "paths": []}]}, "layers[0].paths must not be empty"),
    ({"layers": [{"name": "a", "paths": ["x"], "path": 1}]}, "unknown key(s) in layers[0]: path"),
    ({"layers": [{"name": "a", "paths": ["x"]}, {"name": "a", "paths": ["y"]}]}, "layer names must be unique"),
    ({"layers": [{"name": "a", "paths": ["x"]}], "allow": [["a", "b"]]}, "pair of defined layer names"),
])
def test_invalid_config_is_rejected_with_a_clear_message(data, message):
    with pytest.raises(ConfigError, match=message.replace("(", r"\(").replace(")", r"\)").replace("[", r"\[")):
        parse_config(data)


def test_unreadable_or_malformed_files_name_the_path(tmp_path):
    with pytest.raises(ConfigError, match="cannot read config"):
        load_config(tmp_path / "missing.json")
    bad = tmp_path / "bad.json"
    bad.write_text("{oops", encoding="utf-8")
    with pytest.raises(ConfigError, match="invalid JSON in config .*bad.json"):
        load_config(bad)
