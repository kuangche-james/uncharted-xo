"""Optional pytest plugin for Analytics CI. Keep pytest's exit status authoritative."""

import os
from pathlib import Path


def pytest_load_initial_conftests(early_config):
    try:
        from coverage import Coverage

        collector = Coverage(source=["src/analytics"], data_file=None, config_file=False)
        collector.set_option("report:include_namespace_packages", True)
        collector.start()
    except Exception as error:  # noqa: BLE001 - only the optional collector can fail here
        print(f"Coverage unavailable: {error}")
        return

    def finish():
        try:
            collector.stop()
            collector.xml_report(outfile=str(Path(os.environ["RUNNER_TEMP"]) / "coverage.xml"))
        except Exception as error:  # noqa: BLE001 - only the optional collector can fail here
            print(f"Coverage XML unavailable: {error}")

    early_config.add_cleanup(finish)
