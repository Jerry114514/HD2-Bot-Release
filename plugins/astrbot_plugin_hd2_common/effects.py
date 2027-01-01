"""Resolve active effect IDs without displaying historical parameter snapshots."""
import json
import re
from http.client import HTTPException
from pathlib import Path

from . import data
from .sources import LIVE_API_URL, table_candidates


# A compound description can refer to Value1 of a different effect definition.
LINKED_VALUE = re.compile(r"#V_ONE:(\d+)")


def read_table(name):
    for path in table_candidates(name):
        try:
            table = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(table, dict) and table:
            return table
    return {}


def effect_id(value):
    if isinstance(value, dict):
        value = value.get("galacticEffectId", value.get("id"))
    if isinstance(value, str) and value.isdecimal() and len(value) <= 10:
        value = int(value)
    return value if type(value) is int and value > 0 else None


def live_parameters(doc, ids):
    """Only fetch Companion for active effects with dynamic parameters."""
    if not ids:
        return {}
    rows = doc.get("galacticWarEffects")
    if rows is None:
        try:
            payload = data.get_json(LIVE_API_URL, ttl=300, timeout=3)
        except (OSError, ValueError, RuntimeError, HTTPException):
            return {}
        rows = payload.get("galacticWarEffects") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return {}
    result = {}
    for row in rows:
        if isinstance(row, dict) and effect_id(row) in ids:
            result[effect_id(row)] = row
    return result


def describe(template, spec, row):
    if "#" not in template:
        return template
    values = row.get("values")
    if (not isinstance(spec, dict) or not spec or not isinstance(values, list) or len(values) != 2
            or not all(type(n) is int and -(2**31) <= n < 2**32 for n in values)
            or row.get("effectType") != spec.get("t")
            or row.get("valueTypes") != spec.get("vt")):
        return ""
    one, two = values
    # A different target hash must not inherit the previous weapon/enemy name.
    if spec.get("t") in (36, 72) and values[:1] != spec.get("v", [])[:1]:
        return ""
    for token, number in (("#V_ONE", one), ("#V_TWO", two), ("#AMOUNT", two)):
        if token in template:
            slot = 0 if token == "#V_ONE" else 1
            expected = spec.get("v")
            if (not number or not isinstance(expected, list) or len(expected) != 2
                    or type(expected[slot]) is not int or expected[slot] * number < 0):
                return ""
            template = template.replace(token, str(abs(number)))
    return (template.replace("#COUNT", f"{one:+,}")
            .replace("#RATE", f"{one / 10000:+.2f}")
            .replace("#SIGNED_TWO", f"{two:+}")
            .replace("#SPAWN", f"{two - 100:+,}"))


def grant_description(template, spec, row, specs, details):
    """Follow reassigned weapon hashes without printing raw IDs as equipment."""
    values = row.get("values")
    if (row.get("effectType") != 32 or row.get("valueTypes") != spec.get("vt")
            or not isinstance(values, list) or len(values) != 2 or type(values[0]) is not int):
        return ""
    if values[:1] == spec.get("v", [])[:1]:
        return template
    for key, candidate in specs.items():
        if (isinstance(candidate, dict) and candidate.get("t") == 32
                and candidate.get("v", [])[:1] == values[:1]):
            entry = details.get(key) or {}
            if entry.get("name") == "WEAPONS EXPERIMENTATION":
                return entry.get("description_cn") or ""
    return ""


def catalog(doc, active):
    if not isinstance(active, list) or not active:
        return {}
    details = read_table("galactic_effects.json")
    params = read_table("effect_values.json")
    types = params.get("types") or {}
    specs = params.get("effects") or {}
    if not isinstance(types, dict) or not isinstance(specs, dict):
        return {}
    ids = {effect_id(item) for item in active}
    templates = {}
    for eid in ids - {None}:
        entry = details.get(str(eid))
        if isinstance(entry, dict):
            text = entry.get("description_cn")
            templates[eid] = text if isinstance(text, str) else ""
    grants = {eid for eid in templates if details[str(eid)].get("name") == "WEAPONS EXPERIMENTATION"}
    # Linked definitions need not appear in activeEffects. Resolve all from one snapshot.
    linked = {int(key) for text in templates.values() for key in LINKED_VALUE.findall(text)}
    dynamic = {eid for eid, text in templates.items() if "#" in text}
    live = live_parameters(doc, grants | dynamic | linked)

    def linked_amount(match):
        key = match.group(1)
        return describe("#V_ONE", specs.get(key), live.get(int(key), {})) or "[动态值]"

    result = {}
    for eid, template in templates.items():
        template = LINKED_VALUE.sub(linked_amount, template)
        spec = specs.get(str(eid)) or {}
        if not isinstance(spec, dict):
            continue
        if eid in grants and eid in live:
            template = grant_description(template, spec, live[eid], specs, details)
        key = "—" if details[str(eid)].get("historical") else str(spec.get("t"))
        result[eid] = {"desc": describe(template, spec, live.get(eid, {})),
                       "group": types.get(key, ""), "type": spec.get("t")}
    return result


def items(active, names, groups, descriptions):
    """Collapse paired marker/enemy IDs, retaining distinct weapon grants."""
    rows, seen = [], {}
    for raw in active if isinstance(active, (list, tuple)) else ():
        eid = effect_id(raw)
        if eid is None:
            if isinstance(raw, dict):
                raw = raw.get("description") or raw.get("name")
            if not isinstance(raw, str) or not raw.strip():
                continue
        info = descriptions.get(eid) or {}
        label = names.get(eid) or (f"#{eid}" if eid else raw)
        desc = info.get("desc") or ""
        # Paired faction effects can have different wording for the same unit.
        distinct = info.get("type") in (32, 36, 72, 77)
        key = (label, desc if distinct else "")
        if key in seen:
            if not seen[key]["desc"]:
                seen[key]["desc"] = desc
            continue
        row = {"label": label, "group": groups.get(eid) or info.get("group") or "", "desc": desc}
        seen[key] = row
        rows.append(row)
    return rows
