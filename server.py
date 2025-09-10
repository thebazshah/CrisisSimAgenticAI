# server.py — Mesa 1.2.1 compatible, robust config handling

import os
import yaml
from typing import Dict, Tuple, Iterable
from mesa.visualization.modules import CanvasGrid, ChartModule, TextElement
from mesa.visualization.ModularVisualization import ModularServer
from env.world import CrisisModel, CELL_FIRE, CELL_HOSPITAL, CELL_RUBBLE, CELL_DEPOT, Terrain
from env.agents import DroneAgent, MedicAgent, FireTruckAgent, Survivor, RubbleTruckAgent

MAP_PATH = "configs/map_medium.yaml"  # change if needed
SEED = 42
CANVAS_W = 600
CANVAS_H = 600


# ---------------- Portrayal ----------------

def agent_portrayal(agent):
    if agent is None:
        return

    # Terrain agent for background
    if isinstance(agent, Terrain):
        p = {"Layer": 0, "Filled": "true", "Shape": "rect", "w": 1, "h": 1}
        cell_type = agent.model.cell_type(agent.pos[0], agent.pos[1])
        if cell_type == CELL_FIRE:
            p["Color"] = "#E74C3C"
        elif cell_type == CELL_RUBBLE:
            p["Color"] = "#7F8C8D"
        elif cell_type == CELL_HOSPITAL:
            p["Color"] = "#ECF0F1"
        elif cell_type == CELL_DEPOT:
            p["Color"] = "#F39C12"
        else: # Roads and empty spaces
            p["Color"] = "#BDC3C7"
        return p

    # Dynamic agents
    if isinstance(agent, DroneAgent):
        return {"Layer": 4, "Filled": "true", "Shape": "arrowHead", "Color": "#00BCD4", "scale": 0.8, "heading_x": 0, "heading_y": 1}
    
    if isinstance(agent, MedicAgent):
        color = "#2ECC71" if not getattr(agent, "carrying", False) else "#1E8449"
        return {"Layer": 3, "Filled": "true", "Shape": "circle", "Color": color, "r": 0.7}

    if isinstance(agent, FireTruckAgent):
        return {"Layer": 3, "Filled": "true", "Shape": "rect", "Color": "#3498DB", "w": 0.8, "h": 0.8}

    if isinstance(agent, RubbleTruckAgent):
        # Assigned if this truck currently holds a rubble reservation
        assigned = any(aid == agent.unique_id for aid in getattr(agent.model, "rubble_reservations", {}).values())
        color = "#FFC0CB" if not assigned else "#FF69B4"  # light pink idle, darker pink when assigned
        return {"Layer": 3, "Filled": "true", "Shape": "rect", "Color": color, "w": 0.8, "h": 0.8}

    if isinstance(agent, Survivor):
        return {"Layer": 2, "Filled": "true", "Shape": "circle", "Color": "#F1C40F", "r": 0.5}
    
    # Fallback for unknown agents
    return {"Layer": 1, "Filled": "true", "Shape": "circle", "Color": "#FF00FF", "r": 0.2}

# ---------------- Config helpers ----------------

def load_cfg(path: str) -> Dict:
    if not os.path.exists(path):
        # No YAML — run with an empty config
        return {}
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def _iter_points_from_cfg(cfg: Dict) -> Iterable[Tuple[int, int]]:
    """Yield all (x,y) points referenced in the cfg to infer bounds."""
    depot = cfg.get("depot")
    if isinstance(depot, (list, tuple)) and len(depot) == 2:
        yield (int(depot[0]), int(depot[1]))

    for key in ("hospitals", "rubble", "initial_fires", "buildings"):
        for item in cfg.get(key, []) or []:
            if isinstance(item, (list, tuple)) and len(item) == 2:
                yield (int(item[0]), int(item[1]))

    for s in (cfg.get("survivors_list") or []):
        if isinstance(s, dict) and "pos" in s and isinstance(s["pos"], (list, tuple)) and len(s["pos"]) == 2:
            yield (int(s["pos"][0]), int(s["pos"][1]))
        elif isinstance(s, (list, tuple)) and len(s) == 2:
            yield (int(s[0]), int(s[1]))


def infer_grid_size(cfg: Dict, default: Tuple[int, int] = (20, 20)) -> Tuple[int, int]:
    """Determine (width, height) from cfg, supporting multiple schema variants."""
    grid = cfg.get("grid") or {}
    if isinstance(grid, dict) and "w" in grid and "h" in grid:
        return int(grid["w"]), int(grid["h"])

    if "width" in cfg and "height" in cfg:
        return int(cfg["width"]), int(cfg["height"])

    max_x = max_y = -1
    for (x, y) in _iter_points_from_cfg(cfg):
        if x > max_x: max_x = x
        if y > max_y: max_y = y
    if max_x >= 0 and max_y >= 0:
        return max_x + 1, max_y + 1

    return default


# ---------------- UI panels ----------------

class StatsPanel(TextElement):
    def render(self, model) -> str:
        on_map = sum(
            1 for a in model.schedule.agents
            if isinstance(a, Survivor)
            and not getattr(a, "_picked", False)
            and not getattr(a, "_dead", False)
        )
        carrying_now = sum(1 for a in model.schedule.agents if isinstance(a, MedicAgent) and getattr(a, "carrying", False))
        queued = sum(len(q) for q in getattr(model, "hospital_queues", {}).values())

        return (
            f"<b>Step: {getattr(model, 'time', 0)}</b><br>"
            f"Survivors Remaining: {on_map}<br>"
            f"Survivors Carried: {carrying_now}<br>"
            f"Survivors in Queues: {queued}<br>"
            f"Rescued: {model.rescued}<br>"
            f"Deaths: {model.deaths}<br>"
            f"Fires Extinguished: {model.fires_extinguished}<br>"
            f"Rubble Cleared: {model.roads_cleared}<br>"
            f"Battery Recharges: {model.battery_recharges}<br>"
            f"Hospital Overflow Events: {model.hospital_overflow_events}"
        )

class LegendPanel(TextElement):
    def render(self, model) -> str:
        return (
            '<div style="font-family: sans-serif; line-height: 1.5; margin: 6px 0;">'
            '<strong>Legend:</strong><br>'
            '• <span style="color:#00BCD4;">Drone (Arrow)</span><br>'
            '• <span style="color:#2ECC71;">Medic (Circle)</span><br>'
            '• <span style="color:#3498DB;">Fire Truck (Square)</span><br>'
            '• <span style="color:#FFC0CB;">Rubble Truck (Idle)</span> / <span style="color:#FF69B4;">(Assigned)</span><br>'
            '• <span style="color:#F1C40F;">Survivor (Small Circle)</span><br>'
            '• <span style="background-color:#ECF0F1; border: 1px solid #95A5A6;">&nbsp;Hospital&nbsp;</span><br>'
            '• <span style="background-color:#E74C3C;">&nbsp;Fire&nbsp;</span><br>'
            '• <span style="background-color:#7F8C8D;">&nbsp;Rubble&nbsp;</span><br>'
            '• <span style="background-color:#F39C12;">&nbsp;Depot&nbsp;</span>'
            '</div>'
        )


# ---------------- Launch ----------------

def launch(port: int = 8521):
    cfg = load_cfg(MAP_PATH)
    width, height = infer_grid_size(cfg, default=(20, 20))

    grid = CanvasGrid(agent_portrayal, width, height, CANVAS_W, CANVAS_H)
    
    charts = ChartModule(
        [
            {"Label": "rescued", "Color": "Green"},
            {"Label": "deaths", "Color": "Red"},
            {"Label": "fires_extinguished", "Color": "Orange"},
        ],
        data_collector_name="datacollector",
    )

    legend = LegendPanel()
    stats = StatsPanel()

    server = ModularServer(
        CrisisModel,
        [legend, stats, grid, charts],  # order = top-to-bottom in UI
        "CrisisSim",
        {"width": width, "height": height, "rng_seed": SEED, "config": cfg, "render": True},
    )
    server.port = port
    print(f"Starting web UI at http://127.0.0.1:{port}  (Ctrl+C to stop)")
    server.launch()


if __name__ == "__main__":
    launch(port=8522)  # different port to avoid conflicts
