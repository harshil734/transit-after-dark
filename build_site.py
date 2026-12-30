"""Collect the figures' numbers from results/ into docs/data.json."""
import json

from shared import ROOT


def result(name):
    return json.loads((ROOT / "results" / f"{name}.json").read_text("utf8"))


def main():
    alerts, labels, waits = result("alerts"), result("labels"), result("waits")
    seen, flagged = labels["visibility"], labels["equity"]["raw_count"]
    dark = alerts["after_dark"]
    long = waits["after_dark"]["long_wait_stops"]
    data = {
        "hidden": [[name, seen[key]["no_location_pct"]] for name, key in (
            ("Rape", "Rape"), ("Threats and intimidation", "Intimidation"), ("Simple assault", "Simple Assault"),
            ("Aggravated assault", "Aggravated Assault"), ("Robbery", "Robbery"), ("Property crime", "property"))],
        "flagged": [[name, flagged[key]["pct"], flagged[key]["ci95"]] for name, key in (
            ("Highest priority", "Highest Equity Priority"), ("Second highest", "Second Highest"), ("Middle", "Middle"),
            ("Second lowest", "Second Lowest"), ("Lowest priority", "Lowest"))],
        "alerts": {"broad": dark["sensitivity"]["wireframe"], "serious": dark["sensitivity"]["serious"]},
        "violent": {"broad": dark["policies"]["broad, any remaining stop"]["alerts_closed_as_violence_or_weapon"],
                    "serious": dark["policies"]["serious, any remaining stop"]["alerts_closed_as_violence_or_weapon"]},
        "late": [[int(m), row["base_mean_wait"], row["least_mean_wait"]]
                 for m, row in waits["after_dark"]["risk"]["first_bus_late_by_minutes"].items()],
        "fixes": [[name, round(100 * long["way_around"][key] / long["trips"], 1)] for name, key in (
            ("Take a direct bus", "direct"), ("Leave later", "leave_later"),
            ("Take another route", "other_route"), ("Only a tight connection", "tight_connection"), ("Nothing better found", "none"))],
        "trips": waits["examples"],
    }
    (ROOT / "docs" / "data.json").write_text(json.dumps(data, separators=(",", ":")) + "\n", "utf8")


if __name__ == "__main__":
    main()
