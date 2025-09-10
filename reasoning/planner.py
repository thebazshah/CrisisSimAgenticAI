import json
from reasoning.react import react_plan
from reasoning.reflexion import reflexion_plan
from reasoning.plan_and_execute import plan_and_execute_plan

def make_plan(context, strategy="react", scratchpad="", log_path=None):
    """
    Selects and executes a planning strategy based on the 'strategy' parameter.
    Passes the log_path to the underlying planning function.
    """
    if strategy == "react":
        kind, payload = react_plan(context, scratchpad=scratchpad, log_path=log_path)
    elif strategy == "reflexion":
        kind, payload = reflexion_plan(context, scratchpad=scratchpad, log_path=log_path)
    elif strategy == "plan_and_execute":
        kind, payload = plan_and_execute_plan(context, scratchpad=scratchpad, log_path=log_path)
    else:
        # Default to react_plan if strategy is unknown or not provided
        kind, payload = react_plan(context, scratchpad=scratchpad, log_path=log_path)

    if kind == "final":
        try:
            # The payload is already a dictionary from the new implementations
            if isinstance(payload, dict):
                return payload
            # For react_reflexion_mock, it's a JSON string
            return json.loads(payload)
        except (json.JSONDecodeError, TypeError):
            return {"commands": []}
    else:
        return {"commands": []}
