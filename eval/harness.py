\
import argparse, os, json, csv
from pathlib import Path
from tqdm import trange
import pandas as pd
from main import run_episode

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n_seeds", type=int, default=5)
    ap.add_argument("--maps", nargs="+", default=["configs/map_small.yaml"])
    ap.add_argument("--conditions", nargs="+", default=["react_mock"])
    ap.add_argument("--ticks", type=int, default=200)
    args = ap.parse_args()

    raw_results_dir = "results/raw"
    agg_results_dir = "results/agg"
    logs_dir = "logs"
    
    os.makedirs(raw_results_dir, exist_ok=True)
    os.makedirs(agg_results_dir, exist_ok=True)
    os.makedirs(logs_dir, exist_ok=True)

    all_results = []

    for mappath in args.maps:
        mapname = Path(mappath).stem
        
        for cond in args.conditions:
            parts = cond.split('_')
            strategy = parts[0]
            provider = parts[1] if len(parts) > 1 else 'mock'

            for s in trange(args.n_seeds, desc=f"{mapname}-{cond}"):
                seed = 1000 + s
                
                metrics = run_episode(mappath, seed=seed, ticks=args.ticks, provider=provider, strategy=strategy, log_path_base=logs_dir, render=False)
                
                run_id = f"seed_{seed}_{mapname}_{strategy}_{provider}"
                
                # Save per-run metrics
                raw_json_path = f"{raw_results_dir}/{run_id}.json"
                with open(raw_json_path, "w") as f:
                    json.dump(metrics, f, indent=2)

                # Append to results for aggregation
                metrics['seed'] = seed
                metrics['map'] = mapname
                metrics['strategy'] = strategy
                metrics['provider'] = provider
                all_results.append(metrics)

    # Aggregate results into a single CSV
    if all_results:
        summary_df = pd.DataFrame(all_results)
        # Add a crisis score for easier comparison
        summary_df['crisis_score'] = (
            3 * summary_df['rescued'] - 
            2 * summary_df['deaths'] + 
            1 * summary_df['fires_extinguished'] + 
            0.5 * summary_df['roads_cleared'] - 
            0.1 * summary_df.get('energy_used', 0) - 
            0.05 * summary_df['hospital_overflow_events']
        )
        summary_csv_path = f"{agg_results_dir}/summary.csv"
        summary_df.to_csv(summary_csv_path, index=False)
        print(f"Aggregated results saved to {summary_csv_path}")

    print("Done.")

if __name__ == "__main__":
    main()