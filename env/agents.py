\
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
            if self.model.cell_type(to[0], to[1]) == "rubble" and not isinstance(self, TruckAgent):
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

    def step(self):
        if not self._picked:
            self.life_deadline -= 1
            if self.life_deadline <= 0:
                self._dead = True

    def advance(self):
        pass


class MedicAgent(BaseAgent):
    kind = "medic"
    def __init__(self, unique_id, model):
        super().__init__(unique_id, model)
        self.carrying = False
        self.carrying_id = None
        self.move_cooldown = 0

    def step(self):
        if self.move_cooldown > 0:
            self.move_cooldown -= 1
            return  # Skip movement this turn

        super().step()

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


class TruckAgent(BaseAgent):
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
        if self.battery <= 0:
            return # Out of battery
        super().step()
        self.battery -= 1 # Constant battery drain

    def _do_act(self, cmd):
        action = cmd.get("action_name")
        x, y = self.pos

        if action == "extinguish" and self.water > 0:
            if self.model.cell_type(x, y) == "fire":
                self.model.cell_types[y][x] = "road"
                self.water -= 1
                self.model.fires_extinguished += 1

        elif action == "clear_rubble" and self.tools > 0:
            # Clear rubble in an adjacent cell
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
                self.model.battery_recharges += 1


class DroneAgent(BaseAgent):
    kind = "drone"
    def __init__(self, unique_id, model, battery_max=80):
        super().__init__(unique_id, model)
        self.battery_max = battery_max
        self.battery = battery_max

    def step(self):
        if self.battery <= 0:
            return # Out of battery
        super().step()
        self.battery -= 1 # Constant battery drain

    def _do_act(self, cmd):
        action = cmd.get("action_name")
        x, y = self.pos
        if action == "recharge":
            if self.model.cell_type(x, y) == "depot":
                self.battery = self.battery_max
                self.model.battery_recharges += 1
