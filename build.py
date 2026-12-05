from pathlib import Path
import shutil


ROOT = Path(__file__).resolve().parent
STATIC_SOURCE = ROOT / "static"
VERCEL_STATIC = ROOT / "public" / "static"


def main():
    shutil.copytree(STATIC_SOURCE, VERCEL_STATIC, dirs_exist_ok=True)


if __name__ == "__main__":
    main()
