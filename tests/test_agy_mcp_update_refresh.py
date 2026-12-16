"""#2112: the real /cpp:update CPP_SHARED_REFRESH block over an adopted Antigravity install whose
~/.gemini/config/mcp_config.json is empty - the reader behind the reported manual follow-up item."""
import shutil

import pytest

from tests.test_host_update_adapters import cli
from tests.test_host_update_adapters import source as source_fixture
from tests.test_host_update_adapters import source_template as template_fixture
from tests.test_host_update_command import run_maintained

source_template = template_fixture
source = source_fixture
pytestmark = [pytest.mark.skipif(not shutil.which("bash"), reason="real maintained fences require bash"),
              pytest.mark.skipif(not shutil.which("git"), reason="the fixture source is a git repository")]


@pytest.mark.parametrize("content", [b"", b" \n\t\r\n"], ids=["zero-bytes", "whitespace"])
def test_update_shared_refresh_reports_antigravity_current_over_an_empty_mcp_config(source, install_home, content):
    home = install_home
    home.mkdir()
    adopted, report = cli(source, home, "refresh", "--select", "antigravity")
    assert adopted.returncode == 0, report
    config = home / ".gemini/config/mcp_config.json"
    assert not config.exists(), "precondition: a skills-only install writes no MCP config"
    config.write_bytes(content)
    result = run_maintained(source, home)
    out = result.stdout
    agy = next((line for line in out.splitlines() if line.startswith("antigravity: ")), "")
    assert agy.startswith("antigravity: current;"), out
    assert "exit 0" in agy, out
    assert "mcp_config.json" not in out, "an empty MCP config is no longer a manual follow-up item"
    assert config.read_bytes() == content, "a refresh leaves the empty MCP config alone"
