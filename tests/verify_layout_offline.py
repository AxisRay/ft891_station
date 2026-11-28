"""Run Vue production-page layout checks with mocked APIs and no hardware."""
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]

if __name__ == '__main__':
    subprocess.run(['npm', '--prefix', str(ROOT / 'frontend'), 'test', '--',
                    '--grep', 'console layout|settings layout'], check=True)
