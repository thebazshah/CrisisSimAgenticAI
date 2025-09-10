# reasoning/react.py
from reasoning.llm_client import llm_api
import json
import re

def react_plan(context, scratchpad: str = "", log_path: str = None):
    """
    Entry point used by planner.make_plan(...):
      returns ("final", <json string of {"commands": [...]}>)
    """
    commands = []
    agents = context.get("agents", [])
    
    for agent in agents:
        agent_context = {
            "agent": agent,
            "survivors": context.get("survivors", []),
            "fires": context.get("fires", []),
            "hospitals": context.get("hospitals", []),
            "rubble": context.get("rubble", []),
            "world": context.get("world", {}),
        }
        
        thought_process = run_react_for_agent(agent_context, scratchpad, log_path)
        
        # Extract the action from the thought process
        action_json = extract_action(thought_process)
        
        if action_json:
            try:
                action_data = json.loads(action_json)
                # Add agent_id to the command
                action_data["agent_id"] = agent["id"]
                commands.append(action_data)
            except json.JSONDecodeError:
                # Handle cases where the LLM output is not valid JSON
                pass

    return "final", json.dumps({"commands": commands})

def run_react_for_agent(context, scratchpad, log_path):
    """
    Runs the ReAct logic for a single agent.
    """
    agent_kind = context["agent"]["kind"]
    prompt = f"""You are a {agent_kind} agent in a disaster response scenario. Your task is to decide your next action.

Your current context is:
{context}

{scratchpad}

Thought: You need to decide the best action to take based on your current situation. Observe your surroundings, think about your goal, and then choose an action.
Your action MUST be a JSON object conforming to the Action JSON Schema.
For "move", the format is {{"type": "move", "to": [x, y]}}.
For other actions, the format is {{"type": "act", "action_name": "action_name"}}.
Available action_names: "pickup_survivor", "drop_at_hospital", "extinguish".

Action:
"""
    
    response = llm_api(prompt, stop=["Observation:"], log_path=log_path)
    return response

def extract_action(thought_process):
    """
    Extracts the JSON action from the ReAct thought process.
    """
    # Use regex to find the JSON block
    match = re.search(r"Action:\s*(\{.*?\})", thought_process, re.DOTALL)
    if match:
        return match.group(1).strip()
    return None

