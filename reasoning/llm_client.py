\
import os
import json
from datetime import datetime

def llm_api(prompt: str, model: str = None, temperature: float = 0.2, stop: list = None, log_path: str = None):
    """
    Wrapper for LLM API calls that logs prompts and responses.
    """
    provider = os.getenv("LLM_PROVIDER", "mock").lower()
    
    # Log the prompt
    if log_path:
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        with open(log_path, "a") as f:
            log_entry = {"timestamp": datetime.now().isoformat(), "type": "prompt", "content": prompt}
            f.write(json.dumps(log_entry) + "\n")

    response_text = ""
    if provider == "groq":
        try:
            from groq import Groq
            client = Groq(api_key=os.getenv("GROQ_API_KEY"))
            resp = client.chat.completions.create(
                model=model or "llama3-70b-8192",
                messages=[{"role":"system","content":"You are a rigorous crisis planner."},
                          {"role":"user","content":prompt}],
                temperature=temperature,
                stop=stop,
            )
            response_text = resp.choices[0].message.content
        except Exception as e:
            response_text = f"FinalAnswer: ERROR calling Groq: {e}"
    elif provider == "gemini":
        try:
            import google.generativeai as genai
            genai.configure(api_key=os.getenv("GEMINI_API_KEY"))
            mdl = genai.GenerativeModel(model or "gemini-1.5-flash")
            resp = mdl.generate_content(prompt, generation_config=genai.types.GenerationConfig(
                temperature=temperature,
                stop_sequences=stop
            ))
            response_text = resp.text
        except Exception as e:
            response_text = f"FinalAnswer: ERROR calling Gemini: {e}"
    else: # Mock provider
        response_text = '{"type": "move", "to": [1, 1]}' # Example mock response

    # Log the response
    if log_path:
        with open(log_path, "a") as f:
            log_entry = {"timestamp": datetime.now().isoformat(), "type": "response", "content": response_text}
            f.write(json.dumps(log_entry) + "\n")
            
    return response_text

