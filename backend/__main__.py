"""Local API entry point: python -m backend."""
import argparse
import os
from pathlib import Path

import uvicorn


def main():
    parser = argparse.ArgumentParser(description='Run the local EZ SQL API')
    parser.add_argument('--port', type=int, default=8000)
    parser.add_argument('--data-dir', type=Path, help='Directory for persistent project databases')
    args = parser.parse_args()
    if args.data_dir is not None:
        os.environ['EZSQL_DATA_DIR'] = str(args.data_dir.resolve())
    uvicorn.run('backend.app:app', host='127.0.0.1', port=args.port)


if __name__ == '__main__':
    main()
