\
import argparse
import os
import pandas as pd
import matplotlib.pyplot as plt
import seaborn as sns

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", type=str, default="results/agg/summary.csv", help="Path to the summary CSV file.")
    ap.add_argument("--out", type=str, default="results/plots", help="Directory to save the plots.")
    args = ap.parse_args()
    
    os.makedirs(args.out, exist_ok=True)

    try:
        df = pd.read_csv(args.input)
    except FileNotFoundError:
        print(f"Error: The file {args.input} was not found.")
        return

    # --- Plot 1: Crisis Score by Strategy and Provider ---
    plt.figure(figsize=(12, 7))
    sns.barplot(data=df, x="strategy", y="crisis_score", hue="provider", ci="sd")
    plt.title("Average Crisis Score by Strategy and Provider", fontsize=16)
    plt.ylabel("Crisis Score (Higher is Better)")
    plt.xlabel("Strategy")
    plt.xticks(rotation=45, ha="right")
    plt.tight_layout()
    plt.savefig(os.path.join(args.out, "crisis_score_comparison.png"))
    plt.close()

    # --- Plot 2: Rescued vs. Deaths ---
    plt.figure(figsize=(10, 6))
    sns.scatterplot(data=df, x="rescued", y="deaths", hue="strategy", style="provider", s=100)
    plt.title("Rescued vs. Deaths", fontsize=16)
    plt.xlabel("Survivors Rescued")
    plt.ylabel("Survivor Deaths")
    plt.grid(True)
    plt.tight_layout()
    plt.savefig(os.path.join(args.out, "rescued_vs_deaths.png"))
    plt.close()

    # --- Plot 3: Fires and Rubble Cleared ---
    df_melted = df.melt(id_vars=['strategy', 'provider'], value_vars=['fires_extinguished', 'roads_cleared'],
                        var_name='task', value_name='count')
    plt.figure(figsize=(12, 7))
    sns.boxplot(data=df_melted, x="strategy", y="count", hue="task")
    plt.title("Fires Extinguished and Rubble Cleared", fontsize=16)
    plt.ylabel("Count")
    plt.xlabel("Strategy")
    plt.tight_layout()
    plt.savefig(os.path.join(args.out, "fires_and_rubble.png"))
    plt.close()

    print(f"Plots saved to {args.out}")

if __name__ == "__main__":
    main()