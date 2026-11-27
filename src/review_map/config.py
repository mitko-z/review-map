"""Optional JSON configuration (``--config``). Unknown keys are rejected so typos do not pass silently."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_CRAP_THRESHOLD = 30.0
LAYER_RULES = ("down", "adjacent")


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Layer:
    name: str
    paths: tuple[str, ...]  # fnmatch patterns on repository paths ("/"-separated; "*" also matches "/")


@dataclass(frozen=True)
class Config:
    crap_threshold: float = DEFAULT_CRAP_THRESHOLD
    exclude: tuple[str, ...] = ()
    layers: tuple[Layer, ...] = ()  # ordered from top (may depend on the ones below) to bottom
    layer_rule: str = "down"  # "down": any lower layer; "adjacent": only the next lower layer
    allow: frozenset[tuple[str, str]] = frozenset()  # extra allowed (from, to) layer dependencies


def load_config(path: Path | None) -> Config:
    if path is None:
        return Config()
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except OSError as exc:
        raise ConfigError(f"cannot read config {path}: {exc.strerror or exc}") from None
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ConfigError(f"invalid JSON in config {path}: {exc}") from None
    return parse_config(data)


def parse_config(data: Any) -> Config:
    _require(isinstance(data, dict), "config must be a JSON object")
    _no_unknown_keys(data, {"crapThreshold", "exclude", "layers", "layerRule", "allow"}, "config")

    threshold = data.get("crapThreshold", DEFAULT_CRAP_THRESHOLD)
    _require(isinstance(threshold, (int, float)) and not isinstance(threshold, bool) and threshold > 0,
             "crapThreshold must be a positive number")

    raw_layers = data.get("layers", [])
    _require(isinstance(raw_layers, list), "layers must be a list of {name, paths} objects")
    layers = tuple(_layer(item, index) for index, item in enumerate(raw_layers))
    names = [layer.name for layer in layers]
    _require(len(set(names)) == len(names), "layer names must be unique")

    rule = data.get("layerRule", "down")
    _require(rule in LAYER_RULES, f"layerRule must be one of {', '.join(LAYER_RULES)}")

    allow = data.get("allow", [])
    _require(isinstance(allow, list), "allow must be a list of [from, to] layer name pairs")
    pairs = set()
    for pair in allow:
        _require(isinstance(pair, list) and len(pair) == 2 and all(p in names for p in pair),
                 f"allow entry {pair!r} must be a [from, to] pair of defined layer names")
        pairs.add((pair[0], pair[1]))

    return Config(float(threshold), _patterns(data.get("exclude", []), "exclude"), layers, rule, frozenset(pairs))


def _layer(item: Any, index: int) -> Layer:
    where = f"layers[{index}]"
    _require(isinstance(item, dict), f"{where} must be an object with name and paths")
    _no_unknown_keys(item, {"name", "paths"}, where)
    name = item.get("name")
    _require(isinstance(name, str) and name.strip() != "", f"{where}.name must be a non-empty string")
    paths = _patterns(item.get("paths"), f"{where}.paths")
    _require(len(paths) > 0, f"{where}.paths must not be empty")
    return Layer(name, paths)


def _patterns(value: Any, where: str) -> tuple[str, ...]:
    _require(isinstance(value, list) and all(isinstance(p, str) and p for p in value),
             f"{where} must be a list of non-empty glob strings")
    return tuple(value)


def _no_unknown_keys(data: dict, known: set[str], where: str) -> None:
    unknown = sorted(set(data) - known)
    _require(not unknown, f"unknown key(s) in {where}: {', '.join(unknown)}")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ConfigError(message)
