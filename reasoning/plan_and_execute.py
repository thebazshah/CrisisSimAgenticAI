import re
import json
from reasoning.llm_client import llm_api

def plan_and_execute_plan(context, scratchpad="", log_path=None):
    """
    Generates a plan for each agent using an LLM and returns the list of commands.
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
        
        plan_json = generate_plan_for_agent(agent_context, log_path)
        
        if plan_json:
            try:
                plan_data = json.loads(plan_json)
                # Add agent_id to the command
                if plan_data:
                    plan_data["agent_id"] = agent["id"]
                    commands.append(plan_data)
            except json.JSONDecodeError:
                # Handle cases where the LLM output is not valid JSON
                pass

    return "final", json.dumps({"commands": commands})

def generate_plan_for_agent(context, log_path):
    """
    Generates a plan for a single agent using an LLM.
    """
    agent_kind = context["agent"]["kind"]
    prompt = f"""You are a {agent_kind} agent in a disaster response scenario. Your task is to create a plan based on your current situation.

Your context is:
{context}

Based on the context, generate a single command to execute next.
Your action MUST be a JSON object conforming to the Action JSON Schema.
For "move", the format is {{"type": "move", "to": [x, y]}}.
For other actions, the format is {{"type": "act", "action_name": "action_name"}}.
Available action_names: "pickup_survivor", "drop_at_hospital", "extinguish".

What is your next command? The output should be a single JSON object.
"""
    
    response = llm_api(prompt, stop=["\n"], log_path=log_path)
    return response.strip()
