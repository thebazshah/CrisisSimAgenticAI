 
from mesa import Agent

class BaseAgent(Agent):
    def __init__(self, unique_id, model):
        super().__init__(unique_id, model)
        self.command = None

    def set_command(self, cmd):
        self.command = cmd

    def step(self):
        if not self.command:
            return
        if self.command.get("type") == "move":
            to = tuple(self.command.get("to", self.pos))
            # Prevent moving into rubble unless you are a truck
            if self.model.cell_type(to[0], to[1]) == "rubble" and not isinstance(self, FireTruckAgent):
                return
            if self.model.grid.out_of_bounds(to) is False:
                self.model.grid.move_agent(self, to)
        elif self.command.get("type") == "act":
            self._do_act(self.command)

    def advance(self):
        pass

    def _do_act(self, cmd):
        pass


class Survivor(Agent):
    def __init__(self, unique_id, model, life_deadline=200):
        super().__init__(unique_id, model)
        self.life_deadline = life_deadline
        self._picked = False
        self._dead = False
        self.reserved_by = None  # Medic unique_id that intends to rescue

    def step(self):
        if not self._picked:
            self.life_deadline -= 1
            if self.life_deadline <= 0:
                self._dead = True

    def advance(self):
        pass


class MedicAgent(BaseAgent):
    kind = "medic"
    def __init__(self, unique_id, model, battery_max=100):
        super().__init__(unique_id, model)
        self.carrying = False
        self.carrying_id = None
        self.move_cooldown = 0
        self.battery_max = battery_max
        self.battery = battery_max
        self.reserved_survivor_id = None  # track reservation we made

    def step(self):
        if self.battery <= 0:
            return
        depot_pos = self.model.nearest_depot(self.pos)
        dist_to_depot = abs(depot_pos[0]-self.pos[0]) + abs(depot_pos[1]-self.pos[1])
        slowdown = 2 if self.carrying else 1  # carrying costs 1 move every 2 ticks
        required = dist_to_depot * slowdown + 2  # safety margin
        if self.battery <= required and self.pos != depot_pos:
            # release any reservation before heading back
            if self.reserved_survivor_id is not None:
                self._release_reservation()
            self._greedy_move(depot_pos)
            self.battery -= 1
            return
        if self.pos == depot_pos and self.battery < self.battery_max:
            self.battery = self.battery_max
            self.model.battery_recharges += 1
        if not self.command:
            if not self.carrying:
                target_surv = self._select_rescue_target()
                if target_surv is not None:
                    sx, sy = target_surv.pos
                    if (sx, sy) == self.pos:
                        # Pick up now
                        if not target_surv._picked and not target_surv._dead:
                            target_surv._picked = True
                            target_surv.reserved_by = None
                            self.carrying = True
                            self.carrying_id = target_surv.unique_id
                            self.reserved_survivor_id = None
                    else:
                        # Reserve if not already
                        if target_surv.reserved_by is None:
                            target_surv.reserved_by = self.unique_id
                            self.reserved_survivor_id = target_surv.unique_id
                        self._greedy_move((sx, sy))
                        self.battery -= 1
                        return
                else:
                    # No feasible target -> optionally head toward depot if battery not full
                    if self.battery < self.battery_max and self.pos != depot_pos:
                        self._greedy_move(depot_pos)
                        self.battery -= 1
                        return
            else:
                hx, hy = self._nearest_hospital()
                if hx is not None:
                    if (hx, hy) == self.pos:
                        if self.model.add_to_hospital_queue(self.pos, str(self.carrying_id)):
                            self.carrying = False
                            self.carrying_id = None
                    else:
                        self._greedy_move((hx, hy))
                        self.battery -= 1
                        return

        if self.move_cooldown > 0:
            self.move_cooldown -= 1
            self.battery -= 1
            return  # Skip movement this turn

        super().step()  # execute planner command if present
        self.battery -= 1

        if self.carrying and self.command and self.command.get("type") == "move":
            self.move_cooldown = 1  # Slowdown: skip next turn's movement

    def _do_act(self, cmd):
        action = cmd.get("action_name")
        if action == "pickup_survivor":
            cell_agents = self.model.grid.get_cell_list_contents([self.pos])
            surv = next((a for a in cell_agents if isinstance(a, Survivor)), None)
            if surv and not self.carrying:
                self.carrying = True
                self.carrying_id = surv.unique_id
                surv._picked = True

        elif action == "drop_at_hospital":
            x, y = self.pos
            if self.model.cell_type(x, y) == "hospital" and self.carrying:
                if self.model.add_to_hospital_queue(self.pos, str(self.carrying_id)):
                    self.carrying = False
                    self.carrying_id = None

    # Movement helper (duplicated from Drone until a shared mixin is introduced)
    def _greedy_move(self, target):
        tx, ty = target
        x, y = self.pos
        dx = 0 if tx == x else (1 if tx > x else -1)
        dy = 0 if ty == y else (1 if ty > y else -1)
        candidates = []
        if dx != 0:
            candidates.append((x+dx, y))
        if dy != 0:
            candidates.append((x, y+dy))
        for cx, cy in candidates:
            if 0 <= cx < self.model.width and 0 <= cy < self.model.height:
                if self.model.grid.out_of_bounds((cx, cy)) is False:
                    self.model.grid.move_agent(self, (cx, cy))
                    return

    def _nearest_survivor(self):
        best = None
        best_d = 1e9
        x, y = self.pos
        for a in self.model.schedule.agents:
            if isinstance(a, Survivor) and not getattr(a, '_picked', False) and not getattr(a, '_dead', False):
                # Ignore survivors reserved by other medics
                if a.reserved_by is not None and a.reserved_by != self.unique_id:
                    continue
                ax, ay = a.pos
                d = abs(ax - x) + abs(ay - y)
                if d < best_d:
                    best_d = d
                    best = (ax, ay)
        return best if best else (None, None)

    def _nearest_hospital(self):
        if not self.model.hospital_queues:
            return (None, None)
        x, y = self.pos
        best = min(self.model.hospital_queues.keys(), key=lambda h: abs(h[0]-x)+abs(h[1]-y))
        return best

    # --- Reservation aware target selection with battery feasibility ---
    def _select_rescue_target(self):
        candidates = []
        x, y = self.pos
        for a in self.model.schedule.agents:
            if isinstance(a, Survivor) and not getattr(a, '_picked', False) and not getattr(a, '_dead', False):
                if a.reserved_by is not None and a.reserved_by != self.unique_id:
                    continue
                sx, sy = a.pos
                d1 = abs(sx - x) + abs(sy - y)
                hospital = self._nearest_hospital_to((sx, sy))
                if hospital is None:
                    continue
                hx, hy = hospital
                d2 = abs(hx - sx) + abs(hy - sy)
                # Battery requirement: approach + carrying (half speed -> 2x battery per cell) + safety
                required = d1 + 2*d2 + 2
                # Also ensure enough to reach depot after drop (optional) - minimal margin
                # Only accept if we have battery >= required
                if self.battery >= required:
                    candidates.append((d1, a))
        if not candidates:
            return None
        # pick nearest survivor (by approach distance)
        candidates.sort(key=lambda t: t[0])
        return candidates[0][1]

    def _nearest_hospital_to(self, pos):
        if not self.model.hospital_queues:
            return None
        px, py = pos
        return min(self.model.hospital_queues.keys(), key=lambda h: abs(h[0]-px)+abs(h[1]-py))

    def _release_reservation(self):
        if self.reserved_survivor_id is None:
            return
        for a in self.model.schedule.agents:
            if isinstance(a, Survivor) and a.unique_id == self.reserved_survivor_id:
                if not getattr(a, '_picked', False):
                    a.reserved_by = None
                break
        self.reserved_survivor_id = None


class FireTruckAgent(BaseAgent):
    kind = "truck"
    def __init__(self, unique_id, model, battery_max=200, water_max=30, tools_max=10):
        super().__init__(unique_id, model)
        self.battery_max = battery_max
        self.battery = battery_max
        self.water_max = water_max
        self.tools_max = tools_max
        self.water = water_max
        self.tools = tools_max

    def step(self):
        # Battery gate
        if self.battery <= 0:
            return  # Out of battery
        depot_pos = self.model.nearest_depot(self.pos)
        dist_to_depot = abs(depot_pos[0]-self.pos[0]) + abs(depot_pos[1]-self.pos[1])
        required = dist_to_depot + 3  # safety buffer for detours
        if (self.battery <= required or self.water <= 0 or self.tools <= 0) and self.pos != depot_pos:
            # Release any reservation if we must return
            for pos, aid in list(self.model.fire_reservations.items()):
                if aid == self.unique_id:
                    self.model.release_fire_reservation(pos, self.unique_id)
            self._move_towards(depot_pos)
            self.battery -= 1
            return
        if self.pos == depot_pos and (self.battery < self.battery_max or self.water < self.water_max or self.tools < self.tools_max):
            self.battery = self.battery_max
            self.water = self.water_max
            self.tools = self.tools_max
            self.model.battery_recharges += 1
        if self.command:
            super().step(); self.battery -= 1; return
        x, y = self.pos

        # Adjacent fire -> extinguish
        for dx, dy in ((1,0),(-1,0),(0,1),(0,-1)):
            nx, ny = x + dx, y + dy
            if 0 <= nx < self.model.width and 0 <= ny < self.model.height:
                if self.model.cell_type(nx, ny) == "fire" and self.water > 0:
                    self.model.cell_types[ny][nx] = "road"
                    self.water -= 1
                    self.model.fires_extinguished += 1
                    self.battery -= 1
                    return

        # Seek nearest unreserved fire (or one reserved by us)
        target_fire = None
        best_d = 1e9
        for fy in range(self.model.height):
            for fx in range(self.model.width):
                if self.model.cell_type(fx, fy) == "fire":
                    pos = (fx, fy)
                    rid = self.model.fire_reservations.get(pos)
                    if rid is not None and rid != self.unique_id:
                        continue  # owned by another truck
                    d = abs(fx - x) + abs(fy - y)
                    # Battery feasibility: need at least distance to fire + distance back to nearest depot + safety 2
                    depot_after = self.model.nearest_depot(pos)
                    d_back = abs(depot_after[0]-fx) + abs(depot_after[1]-fy)
                    need = d + d_back + 2
                    if self.battery < need or self.water <= 0:
                        continue
                    if d < best_d:
                        best_d = d
                        target_fire = pos
        if target_fire:
            # Reserve (idempotent if already ours)
            self.model.reserve_fire(target_fire, self.unique_id)
            self._move_towards(target_fire)
            self.battery -= 1
        else:
            self.battery -= 1  # idle drain

    def _move_towards(self, target):
        """Move one Manhattan step toward target if passable."""
        tx, ty = target
        x, y = self.pos
        dx = 0 if tx == x else (1 if tx > x else -1)
        dy = 0 if ty == y else (1 if ty > y else -1)

        # Prefer horizontal then vertical; try both if needed
        candidates = []
        if dx != 0:
            candidates.append((x + dx, y))
        if dy != 0:
            candidates.append((x, y + dy))

        # Fallback slight shuffle to avoid being stuck if both blocked
        for cx, cy in candidates:
            if 0 <= cx < self.model.width and 0 <= cy < self.model.height:
                # Passable terrain types (truck can traverse rubble)
                ct = self.model.cell_type(cx, cy)
                if ct in ("road", "building", "rubble", "empty", "hospital", "depot", "fire"):
                    if self.model.grid.out_of_bounds((cx, cy)) is False:
                        self.model.grid.move_agent(self, (cx, cy))
                        return

    def _do_act(self, cmd):
        action = cmd.get("action_name")
        x, y = self.pos
        if action == "extinguish":
            target_pos = cmd.get("to")
            if target_pos and self.water > 0:
                tx, ty = target_pos
                if abs(x - tx) + abs(y - ty) == 1 and self.model.cell_type(tx, ty) == "fire":
                    self.model.cell_types[ty][tx] = "road"
                    self.water -= 1
                    self.model.fires_extinguished += 1
                    self.model.release_fire_reservation((tx, ty), self.unique_id)
        elif action == "clear_rubble" and self.tools > 0:
            target_pos = cmd.get("to")
            if target_pos:
                tx, ty = target_pos
                if abs(x - tx) + abs(y - ty) == 1 and self.model.cell_type(tx, ty) == "rubble":
                    self.model.cell_types[ty][tx] = "road"
                    self.tools -= 1
                    self.model.roads_cleared += 1
        elif action == "recharge":
            if self.model.cell_type(x, y) == "depot":
                self.battery = self.battery_max
                self.water = self.water_max
                self.tools = self.tools_max
                self.model.battery_recharges += 1


class DroneAgent(BaseAgent):
    kind = "drone"
    def __init__(self, unique_id, model, battery_max=80):
        super().__init__(unique_id, model)
        self.battery_max = battery_max
        self.battery = battery_max

    def step(self):
        if self.battery <= 0:
            return
        depot_pos = self.model.nearest_depot(self.pos)
        dist_to_depot = abs(depot_pos[0]-self.pos[0]) + abs(depot_pos[1]-self.pos[1])
        required = dist_to_depot + 2
        if self.battery <= required and self.pos != depot_pos:
            self._greedy_move(depot_pos); self.battery -= 1; return
        if self.pos == depot_pos and self.battery < self.battery_max:
            self.battery = self.battery_max
            self.model.battery_recharges += 1
        if not self.command:
            # Idle (could add scouting)
            self.battery -= 1
            return
        super().step(); self.battery -= 1

    def _do_act(self, cmd):
        action = cmd.get("action_name")
        x, y = self.pos
        if action == "recharge":
            if self.model.cell_type(x, y) == "depot":
                self.battery = self.battery_max
                self.model.battery_recharges += 1

    # --- Shared movement helper (Medic & Drone) ---
    def _greedy_move(self, target):
        tx, ty = target
        x, y = self.pos
        dx = 0 if tx == x else (1 if tx > x else -1)
        dy = 0 if ty == y else (1 if ty > y else -1)
        candidates = []
        if dx != 0:
            candidates.append((x+dx, y))
        if dy != 0:
            candidates.append((x, y+dy))
        for cx, cy in candidates:
            if 0 <= cx < self.model.width and 0 <= cy < self.model.height:
                if self.model.grid.out_of_bounds((cx, cy)) is False:
                    self.model.grid.move_agent(self, (cx, cy))
                    return


class DepotAgent(Agent):
    kind = "depot"
    def __init__(self, unique_id, model, pos):
        super().__init__(unique_id, model)
        self.pos = pos

    def step(self):
        pass


class RubbleTruckAgent(BaseAgent):
    kind = "rubble_truck"
    def __init__(self, unique_id, model, battery_max=200, tools_max=40):
        super().__init__(unique_id, model)
        self.battery_max = battery_max
        self.battery = battery_max
        self.tools_max = tools_max
        self.tools = tools_max

    def step(self):
        if self.battery <= 0:
            return
        depot_pos = self.model.nearest_depot(self.pos)
        dist_to_depot = abs(depot_pos[0]-self.pos[0]) + abs(depot_pos[1]-self.pos[1])
        required = dist_to_depot + 3
        if (self.battery <= required or self.tools <= 0) and self.pos != depot_pos:
            # Release reservation if heading back
            for pos, aid in list(self.model.rubble_reservations.items()):
                if aid == self.unique_id:
                    self.model.release_rubble_reservation(pos, self.unique_id)
            self._move_towards(depot_pos)
            self.battery -= 1
            return
        if self.pos == depot_pos and (self.battery < self.battery_max or self.tools < self.tools_max):
            self.battery = self.battery_max
            self.tools = self.tools_max
            self.model.battery_recharges += 1
        if self.command:
            super().step(); self.battery -= 1; return
        x, y = self.pos
        # Adjacent rubble -> clear
        for dx, dy in ((1,0),(-1,0),(0,1),(0,-1)):
            nx, ny = x+dx, y+dy
            if 0 <= nx < self.model.width and 0 <= ny < self.model.height:
                if self.model.cell_type(nx, ny) == "rubble" and self.tools > 0:
                    self.model.cell_types[ny][nx] = "road"
                    self.tools -= 1
                    self.model.roads_cleared += 1
                    self.battery -= 1
                    # Release reservation on that rubble
                    self.model.release_rubble_reservation((nx, ny), self.unique_id)
                    return
        # Seek nearest unreserved rubble
        target_rubble = None
        best_d = 1e9
        for ry in range(self.model.height):
            for rx in range(self.model.width):
                if self.model.cell_type(rx, ry) == "rubble":
                    pos = (rx, ry)
                    rid = self.model.rubble_reservations.get(pos)
                    if rid is not None and rid != self.unique_id:
                        continue
                    d = abs(rx - x) + abs(ry - y)
                    depot_after = self.model.nearest_depot(pos)
                    d_back = abs(depot_after[0]-rx) + abs(depot_after[1]-ry)
                    need = d + d_back + 2
                    if self.battery < need or self.tools <= 0:
                        continue
                    if d < best_d:
                        best_d = d
                        target_rubble = pos
        if target_rubble:
            self.model.reserve_rubble(target_rubble, self.unique_id)
            self._move_towards(target_rubble)
            self.battery -= 1
        else:
            self.battery -= 1

    def _move_towards(self, target):
        tx, ty = target
        x, y = self.pos
        dx = 0 if tx == x else (1 if tx > x else -1)
        dy = 0 if ty == y else (1 if ty > y else -1)
        candidates = []
        if dx != 0:
            candidates.append((x+dx, y))
        if dy != 0:
            candidates.append((x, y+dy))
        for cx, cy in candidates:
            if 0 <= cx < self.model.width and 0 <= cy < self.model.height:
                ct = self.model.cell_type(cx, cy)
                if ct in ("road", "building", "rubble", "empty", "hospital", "depot", "fire"):
                    if self.model.grid.out_of_bounds((cx, cy)) is False:
                        self.model.grid.move_agent(self, (cx, cy))
                        return

    def _do_act(self, cmd):
        action = cmd.get("action_name")
        x, y = self.pos
        if action == "clear_rubble" and self.tools > 0:
            target_pos = cmd.get("to")
            if target_pos:
                tx, ty = target_pos
                if abs(x - tx) + abs(y - ty) == 1 and self.model.cell_type(tx, ty) == "rubble":
                    self.model.cell_types[ty][tx] = "road"
                    self.tools -= 1
                    self.model.roads_cleared += 1
                    self.model.release_rubble_reservation((tx, ty), self.unique_id)
        elif action == "recharge":
            if self.model.cell_type(x, y) == "depot":
                self.battery = self.battery_max
                self.tools = self.tools_max
                self.model.battery_recharges += 1
