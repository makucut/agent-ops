#!/usr/bin/env python3
"""Load the local Claude worker tier map."""

import json
import os


DEFAULT_XDG_WORKERS_CONFIG = os.path.expanduser(
    "~/.config/agent-ops/agentops-workers.json"
)
TIERS = ("low", "high", "max")


class TierConfigError(Exception):
    """A user-facing local tier configuration error."""


def text(value):
    return str(value or "").strip()


def config_path(path=None):
    return os.path.abspath(
        os.path.expanduser(
            text(path)
            or text(os.environ.get("AGENTOPS_WORKERS_CONFIG"))
            or DEFAULT_XDG_WORKERS_CONFIG
        )
    )


def read_config(path=None):
    resolved = config_path(path)
    if not os.path.isfile(resolved):
        raise TierConfigError("worker config not found: %s" % resolved)
    try:
        with open(resolved, encoding="utf-8") as handle:
            value = json.load(handle)
    except (OSError, ValueError) as exc:
        raise TierConfigError(
            "cannot read worker config %s: %s" % (resolved, exc)
        ) from exc
    if not isinstance(value, dict):
        raise TierConfigError("worker config must be a JSON object")
    return value


def validate_tiers(value):
    if not isinstance(value, dict):
        raise TierConfigError("worker config must contain a tiers object")
    tiers = {}
    unknown = sorted(set(value) - set(TIERS))
    if unknown:
        raise TierConfigError(
            "worker config contains unsupported tiers: %s" % ", ".join(unknown)
        )
    for tier in TIERS:
        models = value.get(tier)
        if not isinstance(models, list) or not models:
            raise TierConfigError(
                "worker config tier %s must be a non-empty list" % tier
            )
        normalized = []
        for model in models:
            name = text(model)
            if not name:
                raise TierConfigError(
                    "worker config tier %s contains an empty model" % tier
                )
            if name in normalized:
                raise TierConfigError(
                    "worker config tier %s contains duplicate model %s"
                    % (tier, name)
                )
            normalized.append(name)
        tiers[tier] = normalized
    return tiers


def load_tiers(path=None):
    value = read_config(path)
    if "tiers" not in value:
        raise TierConfigError("worker config has no tiers object")
    return validate_tiers(value["tiers"])


def tier_models(tiers, tier):
    tier = text(tier).lower()
    if tier not in TIERS:
        raise TierConfigError(
            "tier must be one of: %s" % ", ".join(TIERS)
        )
    models = tiers.get(tier)
    if not isinstance(models, list) or not models:
        raise TierConfigError("tier %s has no models" % tier)
    return models


def claude_launch_args(values):
    """Discard legacy selection flags while preserving prompt text."""
    result = []
    args = iter(values)
    for arg in args:
        key, equals, _ = arg.partition("=")
        if key in ("--model", "--tier", "--effort", "--fallback-model", "--permission-mode"):
            if not equals:
                next(args, None)
        else:
            result.append(arg)
    return result
