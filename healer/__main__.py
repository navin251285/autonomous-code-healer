"""Command line: python -m healer <run|once|dashboard> targets/<name>.toml"""
import argparse
import os
import sys
import time

from dotenv import load_dotenv

from .config import load_target
from .dashboard import serve
from .proposer import AnthropicProposer
from .agent import Healer


def build(target_path, need_key=True):
    target = load_target(target_path)
    if target.env_file and target.env_file.exists():
        load_dotenv(target.env_file)  # loads the provider key into this process only
    if need_key and not os.environ.get("ANTHROPIC_API_KEY"):
        sys.exit("ANTHROPIC_API_KEY is not set (put it in the target's env_file).")
    proposer = AnthropicProposer(target.model)
    return target, Healer(target, proposer)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="healer", description="Keep an app running and heal its failures.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("run", "once", "dashboard", "check", "pause", "resume"):
        p = sub.add_parser(name)
        p.add_argument("target", help="path to the target TOML file")
        if name == "run":
            p.add_argument("--no-dashboard", action="store_true")

    args = parser.parse_args(argv)

    if args.cmd in ("pause", "resume"):
        target = load_target(args.target)
        flag = target.state_dir / "PAUSE"
        if args.cmd == "pause":
            flag.parent.mkdir(parents=True, exist_ok=True)
            flag.write_text("paused by operator\n")
            print(f"'{target.name}' paused: the app keeps running, but no healing will start.")
        else:
            flag.unlink(missing_ok=True)
            print(f"'{target.name}' resumed: healing is active again.")
        return 0

    if args.cmd == "check":
        from .check import check_target, print_report

        target = load_target(args.target)
        if target.env_file and target.env_file.exists():
            load_dotenv(target.env_file)
        print(f"checking target '{target.name}' ({target.repo})")
        ok = print_report(check_target(target))
        print("ready" if ok else "not ready: fix the FAIL items above")
        return 0 if ok else 1

    if args.cmd == "dashboard":
        target = load_target(args.target)
        serve(target.state_dir, target.dashboard_port)
        print(f"dashboard: http://127.0.0.1:{target.dashboard_port}/")
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            return 0

    target, healer = build(args.target)
    if args.cmd == "once":
        healer.start()
        healer.tick()
        healer.stop()
        print(f"state: {healer.ledger.status_path.read_text()}")
        return 0

    if not getattr(args, "no_dashboard", False):
        serve(target.state_dir, target.dashboard_port)
        print(f"dashboard: http://127.0.0.1:{target.dashboard_port}/")
    healer.run_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
