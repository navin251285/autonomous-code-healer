import sys

import pytest

from healer.config import load_target
from healer.supervisor import AppProcess


def test_no_url_and_no_command_means_healthy_while_running(tmp_path):
    app = AppProcess([sys.executable, "-c", "import time; time.sleep(30)"], tmp_path, tmp_path / "a.log", None)
    app.start()
    try:
        assert app.healthy() is True
    finally:
        app.stop()
    assert app.healthy() is False


def test_health_command_exit_zero_is_healthy(tmp_path):
    app = AppProcess([sys.executable, "-c", "import time; time.sleep(30)"], tmp_path, tmp_path / "a.log", None,
                     health_cmd=[sys.executable, "-c", "raise SystemExit(0)"])
    app.start()
    try:
        assert app.healthy() is True
    finally:
        app.stop()


def test_health_command_nonzero_is_unhealthy(tmp_path):
    app = AppProcess([sys.executable, "-c", "import time; time.sleep(30)"], tmp_path, tmp_path / "a.log", None,
                     health_cmd=[sys.executable, "-c", "raise SystemExit(2)"])
    app.start()
    try:
        assert app.healthy() is False
    finally:
        app.stop()


def _target(tmp_path, extra):
    f = tmp_path / "t.toml"
    f.write_text(f'''name = "worker"
repo = "{tmp_path / 'src'}"
state_dir = "{tmp_path / "state"}"
start_cmd = ["{sys.executable}", "worker.py"]
test_cmd = ["{sys.executable}", "-m", "pytest", "-q"]
{extra}
''')
    return f


def test_target_without_health_url_loads(tmp_path):
    t = load_target(_target(tmp_path, 'health_cmd = ["true"]'))
    assert t.health_url is None and t.health_cmd == ["true"]


def test_probes_need_an_http_url(tmp_path):
    with pytest.raises(ValueError, match="probes need an HTTP health_url"):
        load_target(_target(tmp_path, 'probes = ["/x"]'))
