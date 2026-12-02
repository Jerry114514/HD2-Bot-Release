"""One wartime snapshot and the identifiers shared by image and text output."""
from dataclasses import dataclass
import json
from pathlib import Path

from . import data


@dataclass
class CardDocument:
    """A command result, its source snapshot, and the resolved target if applicable."""
    kind: str
    text: str
    document: dict
    query: str = ""
    title_cn: str = ""
    planet_rate: dict | None = None


def names():
    table = json.loads((Path(__file__).parent / "planet_names.json").read_text(encoding="utf-8"))
    return {str(name).upper(): str(label).strip() for name, label in table.items() if str(label).strip()}


def planet_name(planet):
    name = planet.get("name") or str(planet.get("index", "未知星球"))
    return names().get(name.upper(), name)


FACTIONS = {"Humans": "超级地球", "Terminids": "终结族", "Terminid": "终结族",
            "Automaton": "机器人", "Automatons": "机器人", "Illuminate": "光能族",
            1: "超级地球", 2: "终结族", 3: "机器人", 4: "光能族"}
TASK_NAMES = {2: "消灭敌人", 3: "完成任务", 9: "解放星球", 11: "解放指定星球", 13: "守住指定星球", 15: "收集资源"}


def mo_tasks(doc):
    mo, assignment = data.current_major_order(doc), doc.get("assignments") or {}
    enriched = mo.get("tasks") or {}
    rows = enriched.get("items", []) if isinstance(enriched, dict) else enriched
    if isinstance(enriched, dict) and enriched.get("id32") is not None:
        order_id = assignment.get("id", mo.get("id32"))
        if order_id is not None and str(enriched["id32"]) != str(order_id):
            rows = []
    if rows:
        return [{**row, "name": row.get("name") or row.get("label") or
                 (str(row.get("action") or TASK_NAMES.get(row.get("type"), "任务")) +
                  (" · " + str(row["faction_name"]) if row.get("faction_name") else ""))} for row in rows]
    result = []
    for i, task in enumerate(assignment.get("tasks") or []):
        values, types = task.get("values") or [], task.get("valueTypes") or []
        goal = next((values[j] for j, t in enumerate(types) if t == 3 and j < len(values)), None)
        pidx = next((values[j] for j, t in enumerate(types) if t == 12 and j < len(values)), None)
        planet = next((p for p in doc.get("planets", []) if p.get("index") == pidx), {})
        progress = assignment.get("progress") or []
        result.append({"type": task.get("type"), "name": TASK_NAMES.get(task.get("type"), f"任务{i+1}") +
                       (" · " + planet_name(planet) if planet else ""), "goal": goal,
                       "progress": progress[i] if i < len(progress) else None})
    return result


def campaign_rows(doc):
    planets = {str(p.get("index")): p for p in doc.get("planets", [])}
    rows = []
    for campaign in doc.get("campaigns") or []:
        planet = planets.get(str((campaign.get("planet") or {}).get("index", campaign.get("planetIndex"))))
        if planet:
            rows.append((planet, data.campaign_state(doc, planet)))
    return sorted(rows, key=lambda row: -(data.number(row[0].get("players")) or 0))
