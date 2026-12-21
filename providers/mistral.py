"""Mistral AI usage via the billing budget and subscription endpoints."""

from __future__ import annotations

import json
import os

from . import common

ID = "mistral"
NAME = "Mistral"
ABBREV = "M"
PROVIDER = (ID, NAME, ABBREV)
HOSTS = ("api.mistral.ai",)
SUBSCRIPTION_URL = "https://api.mistral.ai/v1/billing/subscription"
BUDGET_URL = "https://api.mistral.ai/v1/billing/budget"


def pi_auth_path(home: str, env: dict) -> str:
    base = str(env.get("PI_CODING_AGENT_DIR") or "").strip() or os.path.join(home, ".pi", "agent")
    return os.path.join(base, "auth.json")


def read_credentials(home: str, env: dict):
    key = str(env.get("MISTRAL_API_KEY") or "").strip()
    if key:
        return {"api_key": key}, None
    try:
        with open(pi_auth_path(home, env), encoding="utf-8") as handle:
            document = json.load(handle)
    except FileNotFoundError:
        return None, common.NOT_SIGNED_IN
    except (OSError, ValueError):
        return None, "malformed-auth"
    if not isinstance(document, dict):
        return None, common.NOT_SIGNED_IN
    entry = document.get("mistral")
    if not isinstance(entry, dict):
        return None, common.NOT_SIGNED_IN
    key = str(entry.get("key") or "").strip()
    if not key:
        return None, common.NOT_SIGNED_IN
    return {"api_key": key}, None


def parse(subscription: dict, budget: dict) -> list:
    metrics = []
    for key, label in (("vibe_budget", "Vibe Code"), ("api_budget", "API")):
        detail = budget.get(key)
        if not isinstance(detail, dict):
            continue
        initial = common.number(detail.get("initial_budget"))
        if initial is None or initial <= 0:
            continue
        pct = common.percent(detail.get("usage_percentage"))
        if pct is None:
            continue
        reset = common.reset_iso(detail.get("reset_at"))
        metric = common.metric(label, pct, reset, 43200)
        if metric:
            metrics.append(metric)
    return metrics


def _plan_name(subscription: dict) -> str:
    raw = str(subscription.get("plan_name") or "").strip()
    return raw.replace("_", " ").title() if raw else ""


def _headers(key: str) -> dict:
    return {"Authorization": "Bearer " + key}


def collect(request, home: str, env: dict) -> dict:
    credentials, code = read_credentials(home, env)
    if code == common.NOT_SIGNED_IN:
        return common.row(PROVIDER, common.NOT_SIGNED_IN)
    if code:
        return common.error_row(PROVIDER, code)

    headers = _headers(credentials["api_key"])

    sub_response = request("GET", SUBSCRIPTION_URL, HOSTS, headers)
    if sub_response.status != 200:
        return common.status_row(PROVIDER, sub_response)
    if not isinstance(sub_response.data, dict):
        return common.error_row(PROVIDER, "malformed-response")

    budget_response = request("GET", BUDGET_URL, HOSTS, headers)
    if budget_response.status == 403:
        plan = _plan_name(sub_response.data)
        return common.row(PROVIDER, common.UNAVAILABLE, plan=plan, error="missing-billing-permission")
    if budget_response.status != 200:
        return common.status_row(PROVIDER, budget_response)
    if not isinstance(budget_response.data, dict):
        return common.error_row(PROVIDER, "malformed-response")

    plan = _plan_name(sub_response.data)
    return common.finish(PROVIDER, parse(sub_response.data, budget_response.data), plan)
