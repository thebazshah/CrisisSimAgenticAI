from reasoning.llm_client import llm_api
from reasoning.react import react_plan as react_plan_func
import json

def reflexion_plan(context, scratchpad="", log_path=None):
    """
    Entry point for Reflexion-based planning.
    """
    # 1. Reflect on past actions and generate rules
    reflection = critique_and_update(scratchpad, log_path)
    
    # 2. Use the reflection to inform the next plan
    # We'll pass the reflection to the ReAct planner
    return react_plan_func(context, scratchpad=reflection, log_path=log_path)

def critique_and_update(transcript: str, log_path: str = None):
    """
    Asks the LLM to critique the transcript and generate rules.
    """
    if not transcript:
        return ""

    prompt = (
        "As a crisis ops critic, read the transcript and list exactly 3 mistakes "
        "and 3 concrete rules to apply next phase. One line per item."
    )
    
    # Assuming llm_api can be used here. If llm_complete is different, adjust accordingly.
    txt = llm_api(prompt + "\n\nTranscript:\n" + transcript, stop=["\n\n"], log_path=log_path)
    
    # The original code saved rules to a file. We'll just return the text for now.
    # If you want to persist the rules, you can re-add the file operations.
    return txt

