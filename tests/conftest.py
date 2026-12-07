from importlib.util import find_spec

# The Home Assistant tests need Linux, and their plugin blocks test_portal's sockets.
HAS_HA = find_spec("pytest_homeassistant_custom_component") is not None
collect_ignore = ["test_portal.py"] if HAS_HA else ["test_ha.py"]
