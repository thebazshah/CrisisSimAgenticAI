import argparse, os, json, yaml
from pathlib import Path
from env.world import CrisisModel
from reasoning.planner import make_plan

def load_config(path):
    with open(path, "r") as f:
        return yaml.safe_load(f) or {}

def run_episode(map_path, seed=42, ticks=200, provider="mock", strategy="react_reflexion", log_path_base="logs", render=False):
    os.environ["LLM_PROVIDER"] = provider
    cfg = load_config(map_path)
    W = cfg.get("width", 20)
    H = cfg.get("height", 20)

    model = CrisisModel(W, H, rng_seed=seed, config=cfg, render=render)

    run_id = f"seed_{seed}_{Path(map_path).stem}_{provider}_{strategy}"
    
    transcript = []
    for t in range(ticks):
        state = model.summarize_state()
        
        log_path = f"{log_path_base}/strategy={strategy}/run={run_id}/tick={t}.jsonl"
        
        plan = make_plan(state, strategy=strategy, scratchpad="\n".join(transcript[-10:]), log_path=log_path)
        cmds = plan.get("commands", [])
        model.set_plan(cmds)

        transcript.append(f"t={t}: plan={plan}")

        model.step()
        if not model.running:
            break

    metrics = model.datacollector.get_model_vars_dataframe().iloc[-1].to_dict()
    return metrics
# --- context discovery helper -----------------------------------------------
def build_state(model):
    """
    Try to reuse an existing context/export function from the project.
    Falls back to a minimal dict if none is found.
    """
    candidates = [
        ("crisis.context",        ["export_context", "build_context", "get_context", "to_dict"]),
        ("crisis.utils.context",  ["export_context", "build_context", "get_context", "to_dict"]),
        ("crisis.state",          ["export_context", "build_context", "get_context", "to_dict"]),
        ("crisis.server",         ["export_context", "build_context", "get_context", "serialize", "to_dict"]),
    ]

    # 1) Try known modules/functions
    for mod_name, fn_names in candidates:
        try:
            mod = __import__(mod_name, fromlist=["*"])
        except Exception:
            continue
        for fn in fn_names:
            if hasattr(mod, fn):
                try:
                    return getattr(mod, fn)(model)
                except TypeError:
                    # Some projects expose to_dict() with no args
                    try:
                        return getattr(mod, fn)()
                    except Exception:
                        pass
                except Exception:
                    pass

    # 2) Try a method on the model (if it exists)
    for meth in ("export_context", "to_dict", "as_dict"):
        if hasattr(model, meth) and callable(getattr(model, meth)):
            try:
                return getattr(model, meth)()
            except Exception:
                pass

    # 3) Minimal, safe fallback
    tick = getattr(model, "tick", None)
    if tick is None and hasattr(model, "schedule") and hasattr(model.schedule, "time"):
        tick = model.schedule.time

    agents_list = []
    if hasattr(model, "schedule") and hasattr(model.schedule, "agents"):
        for i, a in enumerate(model.schedule.agents):
            agents_list.append({
                "id": getattr(a, "unique_id", i),
                "type": a.__class__.__name__,
                "pos": getattr(a, "pos", None),
            })

    return {
        "tick": tick,
        "map_name": getattr(model, "map_name", getattr(getattr(model, "map", None), "name", None)),
        "agents": agents_list,
        "resources": getattr(model, "resources", {}),
        "events": getattr(model, "events", []),
        "facts": getattr(model, "facts", {}),
    }
# ---------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--map", type=str, default="configs/map_small.yaml")
    ap.add_argument("--provider", type=str, default="mock", choices=["mock","groq","gemini"])
    ap.add_argument("--strategy", type=str, default="react_reflexion")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--ticks", type=int, default=200)
    ap.add_argument("--render", action="store_true")
    args = ap.parse_args()
    m = run_episode(args.map, seed=args.seed, ticks=args.ticks, provider=args.provider, strategy=args.strategy, render=args.render)
    print(json.dumps(m, indent=2))

if __name__ == "__main__":
    main()
