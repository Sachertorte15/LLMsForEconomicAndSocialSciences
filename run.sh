#!/bin/bash
#SBATCH --job-name=paraphrase_exp
#SBATCH --output=results/slurm_%j.out
#SBATCH --error=results/slurm_%j.err
#SBATCH --time=12:00:00
#SBATCH --partition=gpu     # Passe je nach Cluster-Konfiguration an (z.B. --partition=gpu_cuda oder ähnlich)
#SBATCH --gpus=1
#SBATCH --cpus-per-task=8
#SBATCH --mem=32G

# Module laden (falls auf eurem Cluster nötig, z.B. Anaconda / CUDA)
module load compiler/gnu
module load cuda

# Virtuelle Umgebung aktivieren
source /pfad/zu/eurer/venv/bin/activate

# Skript ausführen
python experiments.py