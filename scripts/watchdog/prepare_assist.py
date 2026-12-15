"""Prepare local configs for the existing shadow deployment. No network or secrets."""
import argparse
from pathlib import Path
import tomllib


def prepare(path):
    raw = path.read_text(encoding="utf8")
    config = tomllib.loads(raw)
    variables = config["vars"]
    if (config["name"] != "casares-news-watchdog"
            or config["triggers"]["crons"] != ["16,20,46,50 * * * *"]
            or "fetch_redirect_error" not in config["compatibility_flags"]
            or variables.get("MODE") != "shadow" or variables.get("CANARY_PERCENT") != "0"
            or variables.get("SLOT_ASSIST_BUDGET_APPROVED") != "false"
            or variables.get("ALLOW_LEGACY_TOKEN") != "false"
            or not all(variables.get(k) for k in ("APP_CLIENT_ID", "APP_INSTALLATION_ID", "APP_REPOSITORY_ID"))
            or "APP_PRIVATE_KEY" in variables):
        raise ValueError("expected existing shadow config with GitHub App and slot fences")
    worker = path.parent / config["main"]
    if ("slotFence: true" not in worker.read_text(encoding="utf8")
            or "nominalCronMinute" not in worker.with_name("policy.mjs").read_text(encoding="utf8")):
        raise ValueError("worker lacks nominal minute handling or slot fencing")
    for mode in ("provision", "slot_assist"):
        output = raw.replace('MODE = "shadow"', f'MODE = "{mode}"').replace('WATCHDOG_TRACE = "on"', 'WATCHDOG_TRACE = "off"')
        if mode == "slot_assist":
            output = output.replace('CANARY_PERCENT = "0"', 'CANARY_PERCENT = "100"').replace(
                'SLOT_ASSIST_BUDGET_APPROVED = "false"', 'SLOT_ASSIST_BUDGET_APPROVED = "true"')
        candidate = tomllib.loads(output)
        settings = candidate["vars"]
        active = mode == "slot_assist"
        if (settings["MODE"] != mode or settings["CANARY_PERCENT"] != ("100" if active else "0")
                or settings["SLOT_ASSIST_BUDGET_APPROVED"] != ("true" if active else "false")):
            raise ValueError("unexpected variable format")
        target = path.with_name(f"wrangler.{mode}.toml")
        target.write_text(output, encoding="utf8")
        print(target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("shadow", type=Path)
    prepare(parser.parse_args().shadow)
