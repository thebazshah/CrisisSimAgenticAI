from mesa import Model, Agent
from mesa.space import MultiGrid
from mesa.time import SimultaneousActivation
from mesa.datacollection import DataCollector
import random
from collections import deque
from .agents import DroneAgent, MedicAgent, FireTruckAgent, Survivor, DepotAgent, RubbleTruckAgent
from .dynamics import spread_fires, trigger_aftershocks

CELL_ROAD = "road"
CELL_BUILDING = "building"
CELL_RUBBLE = "rubble"
CELL_FIRE = "fire"
CELL_HOSPITAL = "hospital"
CELL_DEPOT = "depot"
CELL_EMPTY = "empty"

class CrisisModel(Model):
    """
    Mesa model containing the world grid, agents, and per-tick dynamics.
    Reasoning/planning is orchestrated by main.py; this model exposes helpers
    to summarize state and to apply per-tick plans.
    """
    def __init__(self, width, height, rng_seed=42, config=None, render=False):
        super().__init__()
        self.random = random.Random(rng_seed)
        self.width = width
        self.height = height
        self.grid = MultiGrid(width, height, torus=False)
        self.schedule = SimultaneousActivation(self)
        self.render = render
        self.running = True
        self.total_survivors = None  # will compute first step
    
        # Params
        self.p_fire_spread = 0.15
        self.p_aftershock = 0.05 # Increased probability
        cfg = config or {}
        self.hospital_capacity = cfg.get("hospital_capacity", 10)
        self.hospital_service_rate = 2  # patients per tick per hospital
        self.hospital_queues = {}  # {(x,y): deque([survivor_ids...])}
        # Timing / rescue-time tracking
        self.time = 0                      # simulation ticks since start
        self._rescue_times = []            # list of tick-times when survivors get admitted
        self.avg_rescue_time = 0.0         # rolling average (in ticks)

        # Metrics (some are placeholders for extension)
        self.rescued = 0
        self.deaths = 0
        self.fires_extinguished = 0
        self.roads_cleared = 0
        self.energy_used = 0
        self.tool_calls = 0
        self.invalid_json = 0
        self.replans = 0
        self.hospital_overflow_events = 0
        self.battery_recharges = 0
        # Fire reservation map: {(x,y): truck_agent_id}
        self.fire_reservations = {}
        # Rubble reservation map: {(x,y): rubble_truck_agent_id}
        self.rubble_reservations = {}

        # Map
        self.cell_types = [[CELL_EMPTY for _ in range(width)] for _ in range(height)]
        self._init_from_config(cfg)

        # Create terrain agents for visualization
        for x in range(self.width):
            for y in range(self.height):
                terrain_agent = Terrain(f"terrain_{x}_{y}", self, (x, y))
                self.grid.place_agent(terrain_agent, (x, y))
                self.schedule.add(terrain_agent)

        # Spawn static depot agents (render above terrain)
        self._spawn_depot_agents()

        # Mobile agents
        self._spawn_initial_agents()
        self._place_survivors(cfg.get("survivors", 10))
        # Cache how many survivors were spawned at start (fallback to None if types differ)
        try:
            self.total_survivors = sum(1 for a in self.schedule.agents if isinstance(a, Survivor))
        except Exception:
            self.total_survivors = None  # we'll infer on the first step if needed

        # DataCollector
        self.datacollector = DataCollector(model_reporters={
            "rescued": "rescued",
            "deaths": "deaths",
            "fires_extinguished": "fires_extinguished",
            "roads_cleared": "roads_cleared",
            "energy_used": "energy_used",
            "tool_calls": "tool_calls",
            "invalid_json": "invalid_json",
            "replans": "replans",
            "hospital_overflow_events": "hospital_overflow_events",
            "battery_recharges": "battery_recharges",
        })

        # Plan from planner applied each tick
        self.pending_commands = []  # list of {"agent_id": str, "type": "move|act", ...}

    def _init_from_config(self, cfg):
        W, H = self.width, self.height
        # Default: everything road except explicit types
        for y in range(H):
            for x in range(W):
                self.cell_types[y][x] = CELL_ROAD

        def set_cell(x, y, val):
            if 0 <= x < W and 0 <= y < H:
                self.cell_types[y][x] = val

        # --- Depots (support legacy single + required 4 corners) ---
        depots = []
        legacy = cfg.get("depot")
        if isinstance(legacy, (list, tuple)) and len(legacy) == 2:
            depots.append(tuple(legacy))
        # explicit list support
        for d in cfg.get("depots", []) or []:
            if isinstance(d, (list, tuple)) and len(d) == 2 and all(isinstance(v, int) for v in d):
                depots.append(tuple(d))
        corners = [(0,0), (W-1,0), (0,H-1), (W-1,H-1)]
        for c in corners:
            if 0 <= c[0] < W and 0 <= c[1] < H:
                depots.append(c)
        seen = set(); uniq = []
        for d in depots:
            if d not in seen:
                seen.add(d); uniq.append(d)
        for d in uniq:
            set_cell(d[0], d[1], CELL_DEPOT)
        self.depots = uniq
        self.depot = uniq[0] if uniq else (0,0)  # legacy single attribute

        for h in cfg.get("hospitals", []):
            set_cell(h[0], h[1], CELL_HOSPITAL)
            self.hospital_queues[tuple(h)] = deque()

        for r in cfg.get("rubble", []):
            set_cell(r[0], r[1], CELL_RUBBLE)

        for f in cfg.get("initial_fires", []):
            set_cell(f[0], f[1], CELL_FIRE)

        for b in cfg.get("buildings", []):
            if isinstance(b, list) and len(b) == 2 and all(isinstance(v, int) for v in b):
                set_cell(b[0], b[1], CELL_BUILDING)

    def _spawn_initial_agents(self):
        # 1 drone, 5 medics, 10 fire trucks, 5 rubble trucks
        d = DroneAgent(self.next_id(), self, battery_max=80)
        medics = [MedicAgent(self.next_id(), self, battery_max=110) for _ in range(5)]
        fire_trucks = [
            FireTruckAgent(self.next_id(), self, battery_max=200, water_max=30, tools_max=10)
            for _ in range(10)
        ]
        rubble_trucks = [
            RubbleTruckAgent(self.next_id(), self, battery_max=200, tools_max=40)
            for _ in range(5)
        ]

        all_agents = [d] + medics + fire_trucks + rubble_trucks
        # Add to schedule
        self.schedule.add(d)
        for m in medics: self.schedule.add(m)
        for ft in fire_trucks: self.schedule.add(ft)
        for rt in rubble_trucks: self.schedule.add(rt)

        # Distribute trucks (fire + rubble) across depots cyclically; others at primary depot
        depots = getattr(self, "depots", [])
        truck_classes = (FireTruckAgent, RubbleTruckAgent)
        truck_index = 0
        for agent in all_agents:
            if isinstance(agent, truck_classes) and depots:
                pos = depots[truck_index % len(depots)]
                truck_index += 1
            else:
                pos = self.depot
            self.grid.place_agent(agent, pos)

    def _spawn_depot_agents(self):
        for dpos in getattr(self, "depots", []):
            da = DepotAgent(f"depot_{dpos[0]}_{dpos[1]}", self, dpos)
            self.schedule.add(da)
            self.grid.place_agent(da, dpos)

    def _place_survivors(self, n):
        placed = 0
        attempts = 0
        while placed < n and attempts < n*50:
            x = self.random.randrange(self.width)
            y = self.random.randrange(self.height)
            ct = self.cell_types[y][x]
            if ct in (CELL_BUILDING, CELL_RUBBLE, CELL_ROAD, CELL_EMPTY):
                s = Survivor(self.next_id(), self, life_deadline=self.random.randint(120, 260))
                self.schedule.add(s)
                self.grid.place_agent(s, (x, y))
                placed += 1
            attempts += 1

    # ----------------- Per-tick orchestration -----------------
    def set_plan(self, commands):
        """Accept list of per-agent command dicts generated by planner."""
        self.pending_commands = commands or []

    def step(self):
        """Apply pending plan, update dynamics, and collect metrics."""
        # --- AUTO-PLAN in GUI mode (demo) ---
        if getattr(self, "render", False):
            try:
                from reasoning.react import mock_react_with_tools
            except Exception:
                mock_react_with_tools = None
            if mock_react_with_tools is not None:
                ctx = self.export_state() if hasattr(self, "export_state") else {
                    "grid": {"w": self.width, "h": self.height},
                    "depot": list(self.depot),
                    "depots": [list(d) for d in getattr(self, "depots", [])],
                    "agents": [
                        {
                            "id": str(a.unique_id),
                            "kind": getattr(a, "kind", "unknown"),
                            "pos": list(a.pos),
                            "battery": getattr(a, "battery", None),
                            "water": getattr(a, "water", None),
                            "tools": getattr(a, "tools", None),
                            "carrying": getattr(a, "carrying", False),
                        }
                        for a in self.schedule.agents
                    ],
                    "hospitals": [{"pos": list(k)} for k in self.hospital_queues.keys()],
                    "fires": [
                        [x, y] for y in range(self.height) for x in range(self.width)
                        if self.cell_type(x, y) == CELL_FIRE
                    ],
                    "rubble": [
                        [x, y] for y in range(self.height) for x in range(self.width)
                        if self.cell_type(x, y) == CELL_RUBBLE
                    ],
                    "survivors": [
                        {"id": str(a.unique_id), "pos": list(a.pos), "deadline": getattr(a, "deadline", 999)}
                        for a in self.schedule.agents if a.__class__.__name__ == "Survivor"
                    ],
                }
                plan = mock_react_with_tools(ctx)
                self.pending_commands = plan.get("commands", [])

        self.time += 1
        # Map commands by agent id
        cmd_map = {cmd.get("agent_id"): cmd for cmd in self.pending_commands if cmd.get("agent_id") is not None}
        for agent in self.schedule.agents:
            if hasattr(agent, "set_command"):
                acmd = cmd_map.get(str(agent.unique_id))
                agent.set_command(acmd)

        # Run agents
        self.schedule.step()

        # World dynamics
        spread_fires(self)
        trigger_aftershocks(self)
        # Cleanup any fire reservations that no longer correspond to fire cells
        stale = [pos for pos, aid in list(self.fire_reservations.items()) if self.cell_type(pos[0], pos[1]) != CELL_FIRE]
        for pos in stale:
            self.fire_reservations.pop(pos, None)
        # Cleanup rubble reservations that are no longer rubble
        stale_r = [pos for pos, aid in list(self.rubble_reservations.items()) if self.cell_type(pos[0], pos[1]) != CELL_RUBBLE]
        for pos in stale_r:
            self.rubble_reservations.pop(pos, None)

        # Hospital queues
        self._process_hospital_queues()

        # Survivor removals
        to_remove = []
        for a in list(self.schedule.agents):
            if isinstance(a, Survivor):
                if getattr(a, "_dead", False):
                    self.deaths += 1
                    to_remove.append(a)
                elif getattr(a, "_picked", False):
                    to_remove.append(a)
        for a in to_remove:
            try:
                self.grid.remove_agent(a)
            except Exception:
                pass
            try:
                self.schedule.remove(a)
            except Exception:
                pass

        # Metrics collection
        self.datacollector.collect(self)
        self.pending_commands = []

        # Compute total survivors once
        if self.total_survivors is None:
            self.total_survivors = (
                sum(1 for a in self.schedule.agents if a.__class__.__name__ == "Survivor")
                + sum(len(q) for q in self.hospital_queues.values())
                + sum(1 for a in self.schedule.agents if a.__class__.__name__ == "MedicAgent" and getattr(a, "carrying", False))
                + self.rescued + self.deaths
            )

    def _process_hospital_queues(self):
        rate = int(self.hospital_service_rate) if self.hospital_service_rate is not None else 0
        for hpos, q in self.hospital_queues.items():
            served = 0
            while q and served < rate:
                _sid = q.popleft()
                self.rescued += 1
                self._rescue_times.append(self.time)
                if self._rescue_times:
                    self.avg_rescue_time = sum(self._rescue_times) / float(len(self._rescue_times))
                served += 1
            if len(q) > self.hospital_capacity:
                self.hospital_overflow_events += 1

    def add_to_hospital_queue(self, pos, survivor_id: str):
        key = tuple(pos)
        if key not in self.hospital_queues:
            if not self.hospital_queues:
                return False
            px, py = key
            nearest = min(
                self.hospital_queues.keys(),
                key=lambda hp: abs(hp[0] - px) + abs(hp[1] - py)
            )
            key = nearest
        if len(self.hospital_queues[key]) < self.hospital_capacity:
            self.hospital_queues[key].append(str(survivor_id))
            return True
        else:
            self.hospital_overflow_events += 1
            return False

    def summarize_state(self):
        agents = []
        for a in self.schedule.agents:
            if hasattr(a, "kind"):
                agents.append({
                    "id": str(a.unique_id),
                    "kind": a.kind,
                    "pos": list(a.pos) if hasattr(a, "pos") else None,
                    "battery": getattr(a, "battery", None),
                    "water": getattr(a, "water", None),
                    "tools": getattr(a, "tools", None),
                    "carrying": getattr(a, "carrying", False),
                })
        hospitals = [{"pos": list(pos), "queue_len": len(q), "capacity": self.hospital_capacity} for pos, q in self.hospital_queues.items()]
        fires, rubble, survivors = [], [], []
        for y in range(self.height):
            for x in range(self.width):
                ct = self.cell_types[y][x]
                if ct == CELL_FIRE: fires.append([x,y])
                if ct == CELL_RUBBLE: rubble.append([x,y])
        for a in self.schedule.agents:
            if isinstance(a, Survivor):
                survivors.append({"id": str(a.unique_id), "pos": list(a.pos), "deadline": a.life_deadline})
        return {
            "grid": {"w": self.width, "h": self.height},
            "depot": list(self.depot),  # legacy single
            "depots": [list(d) for d in getattr(self, "depots", [])],
            "agents": agents,
            "hospitals": hospitals,
            "fires": fires,
            "rubble": rubble,
            "survivors": survivors
        }

    def cell_type(self, x, y):
        if 0 <= x < self.width and 0 <= y < self.height:
            return self.cell_types[y][x]
        return None

    def is_blocked(self, x, y):
        return self.cell_type(x,y) in (CELL_FIRE, CELL_RUBBLE, CELL_BUILDING)

    def nearest_depot(self, pos):
        depots = getattr(self, "depots", None)
        if not depots:
            return getattr(self, "depot", (0,0))
        x, y = pos
        return min(depots, key=lambda d: abs(d[0]-x)+abs(d[1]-y))

    # ---- Fire reservation helpers ----
    def reserve_fire(self, pos, truck_id):
        cur = self.fire_reservations.get(pos)
        if cur is None or cur == truck_id:
            self.fire_reservations[pos] = truck_id
            return True
        return False

    def release_fire_reservation(self, pos, truck_id):
        if self.fire_reservations.get(pos) == truck_id:
            self.fire_reservations.pop(pos, None)
    # ---- Rubble reservation helpers ----
    def reserve_rubble(self, pos, truck_id):
        cur = self.rubble_reservations.get(pos)
        if cur is None or cur == truck_id:
            self.rubble_reservations[pos] = truck_id
            return True
        return False

    def release_rubble_reservation(self, pos, truck_id):
        if self.rubble_reservations.get(pos) == truck_id:
            self.rubble_reservations.pop(pos, None)

import yaml, os

def load_map_config(path: str):
    """Load a YAML map config and return it as a Python dict."""
    with open(path, "r") as f:
        return yaml.safe_load(f)

class Terrain(Agent):
    """Helper agent to draw background terrain."""
    def __init__(self, unique_id, model, pos):
        super().__init__(unique_id, model)
        self.pos = pos

    def step(self):
        pass  # Static agent

