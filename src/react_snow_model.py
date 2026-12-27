"""Read the public Open-Meteo ECMWF IFS grid locally. No store data leaves the server."""
import atexit
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import logging
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from urllib.request import urlopen

# The 00/12 UTC forecasts run to 360 hours. The intervening runs end earlier.
_ROOT = "https://openmeteo.s3.us-west-2.amazonaws.com/data_run/ecmwf_ifs025"
_MAX_BYTES = 32 * 1024 * 1024
_lock = Lock()
_files = ExitStack()
atexit.register(_files.close)
_active = None
_retry = None


def _download(run, path):
    url = f"{_ROOT}/{run:%Y/%m/%d/%H00Z}/snowfall_water_equivalent.om"
    with urlopen(url, timeout=15) as response, path.open("wb") as output:
        size = int(response.headers["Content-Length"])
        if not 0 < size <= _MAX_BYTES:
            raise ValueError("Unexpected forecast file size")
        while block := response.read(256 * 1024):
            if output.tell() + len(block) > size:
                raise ValueError("Unexpected forecast response")
            output.write(block)
        if output.tell() != size:
            raise ValueError("Incomplete forecast file")


def _open(run):
    from omfiles import OmFileReader

    with ExitStack() as resources:
        path = Path(resources.enter_context(TemporaryDirectory())) / "snow.om"
        _download(run, path)
        reader = resources.enter_context(OmFileReader(str(path)))
        child = reader.get_child_by_name
        times = [datetime.fromtimestamp(int(t), timezone.utc) for t in child("time")[:]]
        if (reader.shape != (721, 1440, len(times)) or child("unit").read_scalar() != "mm"
                or child("forecast_reference_time").read_scalar() != run.timestamp()
                or child("coordinates").read_scalar() != "lat lon time"
                or "BBOX[-90.0,-180.0,90.0,179.75]" not in child("crs_wkt").read_scalar()
                or times[-1] != run + timedelta(days=15)):
            raise ValueError("Unexpected snow model grid")
        periods = list(zip([run, *times[:-1]], times))
        for start, end in periods:
            expected = 3 if start < run + timedelta(days=6) else 6
            if end - start != timedelta(hours=expected):
                raise ValueError("Missing model steps")
        _files.close()
        _files.enter_context(resources.pop_all())
        return run, reader, periods


def forecast(point, now):
    """Read only the nearest quarter-degree cell. Cache one compressed public grid per process."""
    global _active, _retry
    lat, lon = map(float, point.split(","))
    y, x = round((lat+90)*4), round((lon+180)*4) % 1440
    ready = now - timedelta(hours=8)
    run = ready.replace(hour=12 if ready.hour >= 12 else 0, minute=0, second=0, microsecond=0)
    with _lock:
        if _retry and now < _retry:
            return None
        try:
            if not _active or _active[0] != run:
                _active = _open(run)
            _, reader, periods = _active
            values = reader[y, x, :]
        except Exception as exc:
            # A delayed publication, missing reader or bad file must leave the NWS check usable.
            logging.getLogger(__name__).warning("Snow model %s unavailable (%s)", run, type(exc).__name__)
            _retry = now + timedelta(minutes=30)
            return None

    # Open-Meteo's snowfall convention is 7 mm of snow per mm water equivalent.
    # This is a planning estimate. Actual snow density varies by storm.
    intervals = [(a, b, Decimal(str(v)) * 7) for (a, b), v in zip(periods, values)
                 if 0 <= v < float("inf")]
    return run, intervals
