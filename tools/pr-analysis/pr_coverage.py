"""Optional pytest plugin for Analytics CI. Keep pytest's exit status authoritative."""

import os
from pathlib import Path


def pytest_sessionstart(session):
    try:
        from coverage import Coverage

        collector = Coverage(source=["src/analytics"], data_file=None, config_file=False)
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

    session.config.add_cleanup(finish)
