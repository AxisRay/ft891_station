"""Run login layout checks against the built Vue page with offline fixtures."""
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]

if __name__ == '__main__':
    subprocess.run(['npm', '--prefix', str(ROOT / 'frontend'), 'test', '--',
                    '--grep', 'login layout'], check=True)
