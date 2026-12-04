import argparse
import logging

from . import config as cfg
from .server import serve
from .state import State


def main():
    parser = argparse.ArgumentParser(prog="syncsvc", description="Run the discord-github-sync service.")
    parser.add_argument("--config", default="config.json", help="path to the JSON config file")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    config = cfg.load(args.config)
    serve(config, State(config["state_path"]))


if __name__ == "__main__":
    main()
