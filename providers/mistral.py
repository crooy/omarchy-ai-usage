"""Mistral AI La Plateforme usage via the billing endpoints."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone

from . import common

ID = "mistral"
NAME = "Mistral"
ABBREV = "M"
PROVIDER = (ID, NAME, ABBREV)
HOSTS = ("api.mistral.ai",)
SUBSCRIPTION_URL = "https://api.mistral.ai/v1/billing/subscription"
USAGE_URL = "https://api.mistral.ai/v1/billing/usage"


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


def _month_range() -> tuple:
    now = datetime.now(timezone.utc)
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if now.month == 12:
        end = start.replace(year=now.year + 1, month=1)
    else:
        end = start.replace(month=now.month + 1)
    return start, end


def parse(subscription: dict, usage: dict) -> list:
    metrics = []
    budget = common.number(subscription.get("monthly_budget"))
    total_cost = None
    data = usage.get("data")
    if isinstance(data, list):
        total_cost = sum(common.number(entry.get("total_cost")) or 0.0
                         for entry in data if isinstance(entry, dict))
    if budget is not None and budget > 0 and total_cost is not None:
        _, end = _month_range()
        reset = end.isoformat().replace("+00:00", "Z")
        pct = common.percent(total_cost / budget * 100.0)
        metric = common.metric("Monthly budget", pct, reset, 43200)
        if metric:
            metrics.append(metric)
    credit = common.number(subscription.get("credit_balance"))
    if credit is not None and budget is not None and budget > 0:
        _, end = _month_range()
        reset = end.isoformat().replace("+00:00", "Z")
        pct = common.percent((budget - credit) / budget * 100.0)
        metric = common.metric("Credit used", pct, reset, 43200)
        if metric:
            metrics.append(metric)
    return metrics


def _plan_name(subscription: dict) -> str:
    for field in ("plan_name", "plan", "name", "productName"):
        value = str(subscription.get(field) or "").strip()
        if value:
            return value
    return ""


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

    start, _ = _month_range()
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    usage_url = USAGE_URL + "?start_date=" + start.strftime("%Y-%m-%d") + "&end_date=" + today
    usage_response = request("GET", usage_url, HOSTS, headers)
    if usage_response.status != 200:
        return common.status_row(PROVIDER, usage_response)
    if not isinstance(usage_response.data, dict):
        return common.error_row(PROVIDER, "malformed-response")

    plan = _plan_name(sub_response.data)
    return common.finish(PROVIDER, parse(sub_response.data, usage_response.data), plan)
