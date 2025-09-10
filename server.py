# server.py — Mesa 1.2.1 compatible, robust config handling

import os
import yaml
from typing import Dict, Tuple, Iterable
from mesa.visualization.modules import CanvasGrid, ChartModule, TextElement
from mesa.visualization.ModularVisualization import ModularServer
from env.world import CrisisModel, CELL_FIRE, CELL_HOSPITAL, CELL_RUBBLE, CELL_DEPOT
from env.agents import DroneAgent, MedicAgent, TruckAgent, Survivor

MAP_PATH = "configs/map_small.yaml"  # change if needed
SEED = 42
CANVAS_W = 600
CANVAS_H = 600


# ---------------- Portrayal ----------------

def agent_portrayal(agent):
    if agent is None:
        return
    p = {"Layer": 1, "Filled": "true"}

    # Agent portrayals
    if isinstance(agent, DroneAgent):
        p.update({"Shape": "arrowHead", "Color": "#00BCD4", "scale": 0.8, "heading_x": 0, "heading_y": 1})
        p["Layer"] = 4
    elif isinstance(agent, MedicAgent):
        color = "#2ECC71" if not getattr(agent, "carrying", False) else "#1E8449"
        p.update({"Shape": "circle", "Color": color, "r": 0.7})
        p["Layer"] = 3
    elif isinstance(agent, TruckAgent):
        p.update({"Shape": "rect", "Color": "#3498DB", "w": 0.8, "h": 0.8})
        p["Layer"] = 3
    elif isinstance(agent, Survivor):
        p.update({"Shape": "circle", "Color": "#F1C40F", "r": 0.5})
        p["Layer"] = 2
    else: # Should not happen
        p.update({"Shape": "circle", "Color": "#CCCCCC", "r": 0.3})
        p["Layer"] = 1
    return p

def background_portrayal(model, x, y):
    p = {"Layer": 0, "Filled": "true"}
    cell_type = model.cell_type(x, y)
    if cell_type == CELL_FIRE:
        p.update({"Shape": "rect", "Color": "#E74C3C", "w": 1, "h": 1})
    elif cell_type == CELL_RUBBLE:
        p.update({"Shape": "rect", "Color": "#7F8C8D", "w": 1, "h": 1})
    elif cell_type == CELL_HOSPITAL:
        p.update({"Shape": "rect", "Color": "#ECF0F1", "w": 1, "h": 1})
    elif cell_type == CELL_DEPOT:
        p.update({"Shape": "rect", "Color": "#F39C12", "w": 1, "h": 1})
    else: # Roads and empty spaces
        p.update({"Shape": "rect", "Color": "#BDC3C7", "w": 1, "h": 1})
    return p

def combined_portrayal(agent):
    if agent is None:
        return
    
    # If it's a grid cell, use background portrayal
    if isinstance(agent, tuple) and len(agent) == 2:
        return background_portrayal(agent[0], agent[1][0], agent[1][1])

    # Otherwise, use agent portrayal
    return agent_portrayal(agent)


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
            '• <span style="color:#3498DB;">Truck (Square)</span><br>'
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

    # Custom portrayal function to draw background first, then agents
    def portrayal(agent):
        if agent is None:
            return
        # This is a bit of a hack to get background colors working.
        # We rely on the fact that agents are processed after the grid cells.
        x, y = agent.pos
        p = background_portrayal(agent.model, x, y)
        p.update(agent_portrayal(agent))
        return p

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
