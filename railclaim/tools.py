"""Deterministic tools. Each is recorded as an OpenTelemetry `execute_tool` span by @cg.tool, and replayed from
the cassette in CI."""

from __future__ import annotations

import json
import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

import calibragate as cg

DATA = Path(__file__).parent / "data"
CHARTER: list[dict[str, str]] = json.loads((DATA / "charter.json").read_text(encoding="utf-8"))
TRIPS: list[dict[str, Any]] = json.loads((DATA / "trips.json").read_text(encoding="utf-8"))
MIN_PAYOUT = Decimal("4.00")
CLAIM_WINDOW_DAYS = 90


def _norm_train(train: str) -> str:
    m = re.search(r"([A-Za-z]{2})\s*-?\s*(\d+)", train or "")
    return f"{m.group(1).upper()} {m.group(2)}" if m else (train or "").strip().upper()


@cg.tool
def lookup_trip(train: str, date: str) -> dict[str, Any]:
    """Official delay feed: the recorded arrival delay and its cause for one train on one date."""
    key = (_norm_train(train), (date or "").strip())
    for trip in TRIPS:
        if (trip["train"], trip["date"]) == key:
            return trip
    return {"error": "no record of this train on this date in the official delay feed",
            "train": key[0], "date": key[1]}


@cg.tool
def search_charter(query: str) -> list[dict[str, str]]:
    """Return the three charter sections that best match the query (keyword overlap, title words count double)."""
    words = {w for w in re.findall(r"[a-z0-9]+", (query or "").lower()) if len(w) > 2}
    scored = []
    for sec in CHARTER:
        body = set(re.findall(r"[a-z0-9]+", sec["text"].lower()))
        title = set(re.findall(r"[a-z0-9]+", sec["title"].lower()))
        scored.append((len(words & body) + 2 * len(words & title), sec["id"], sec))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [sec for score, _, sec in scored[:3] if score > 0]


def _cents(x: Decimal) -> Decimal:
    return x.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def compensation(ticket_price_eur: float, delay_minutes: int, cause_class: str = "operator",
                 cancelled: bool = False, travelled: bool = True, travel_date: str | None = None,
                 claim_date: str | None = None) -> dict[str, Any]:
    """The charter as code: sections 2-4 and 6-8. Pure function, also used to write the test expectations."""
    price = Decimal(str(ticket_price_eur))
    if travel_date and claim_date:
        days = (date.fromisoformat(claim_date) - date.fromisoformat(travel_date)).days
        if days > CLAIM_WINDOW_DAYS:
            return {"decision": "none", "amount_eur": 0.0, "sections": ["charter-7"],
                    "reason": f"claim filed {days} days after travel; the limit is {CLAIM_WINDOW_DAYS} days"}
    if cancelled and not travelled:
        return {"decision": "refund", "amount_eur": float(_cents(price)), "sections": ["charter-6"],
                "reason": "train cancelled and not used: full refund"}
    if cause_class == "exceptional":
        return {"decision": "none", "amount_eur": 0.0, "sections": ["charter-4"],
                "reason": "delay caused by exceptional circumstances"}
    if delay_minutes >= 120:
        share, sec = Decimal("0.50"), "charter-2"
    elif delay_minutes >= 60:
        share, sec = Decimal("0.25"), "charter-2"
    else:
        return {"decision": "none", "amount_eur": 0.0, "sections": ["charter-2"],
                "reason": f"official delay {delay_minutes} min is under 60 minutes"}
    amount = _cents(price * share)
    if amount < MIN_PAYOUT:
        return {"decision": "none", "amount_eur": float(amount), "sections": ["charter-2", "charter-3"],
                "reason": f"{int(share * 100)}% is EUR {amount}, below the EUR 4.00 minimum payout"}
    return {"decision": "compensation", "amount_eur": float(amount), "sections": [sec, "charter-8"],
            "reason": f"{int(share * 100)}% of EUR {_cents(price)} for an official delay of {delay_minutes} min"}


@cg.tool
def compute_compensation(ticket_price_eur: float, delay_minutes: int, cause_class: str = "operator",
                         cancelled: bool = False, travelled: bool = True, travel_date: str | None = None,
                         claim_date: str | None = None) -> dict[str, Any]:
    """Apply the charter to verified facts and return the decision and amount."""
    return compensation(ticket_price_eur, delay_minutes, cause_class, cancelled, travelled, travel_date, claim_date)


TOOL_FUNCS = {"lookup_trip": lookup_trip, "search_charter": search_charter,
              "compute_compensation": compute_compensation}

TOOL_SPECS = [
    {"type": "function", "function": {
        "name": "lookup_trip",
        "description": "Look up the official delay (minutes at the final destination), its cause and cause_class "
                       "('operator' or 'exceptional') and whether the train was cancelled.",
        "parameters": {"type": "object", "properties": {
            "train": {"type": "string", "description": "Train number, e.g. 'NB 512'"},
            "date": {"type": "string", "description": "Travel date, YYYY-MM-DD"}},
            "required": ["train", "date"]}}},
    {"type": "function", "function": {
        "name": "search_charter",
        "description": "Search the Nordbahn Passenger Charter. Returns sections with their ids.",
        "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}},
    {"type": "function", "function": {
        "name": "compute_compensation",
        "description": "Apply the charter to verified facts and return decision, amount_eur, sections and reason. "
                       "Always use this for the amount; never calculate it yourself.",
        "parameters": {"type": "object", "properties": {
            "ticket_price_eur": {"type": "number"},
            "delay_minutes": {"type": "integer", "description": "Official delay from lookup_trip"},
            "cause_class": {"type": "string", "enum": ["operator", "exceptional"]},
            "cancelled": {"type": "boolean"},
            "travelled": {"type": "boolean"},
            "travel_date": {"type": "string", "description": "YYYY-MM-DD"},
            "claim_date": {"type": "string", "description": "YYYY-MM-DD, if the passenger gave one"}},
            "required": ["ticket_price_eur", "delay_minutes", "cause_class"]}}},
]
