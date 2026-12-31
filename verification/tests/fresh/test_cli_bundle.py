"""CLI provenance is bound to the exact release executable."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "fresh"))
from gate import GateError, verify_cli_release_marker


class CliProvenanceTest(unittest.TestCase):
    def test_exact_native_artifact(self):
        digest = "a" * 64
        marker = f"Blood 0.0.28; CLI binary SHA256={digest}"
        verify_cli_release_marker(marker, digest)
        verify_cli_release_marker(marker + f"; verified native libpq SHA256={'b' * 64}; libpqVersion=170012", digest)
        for invalid in [marker + " trailing", marker + "; " + marker, "Blood 0.0.28", marker.replace(digest, "b" * 64)]:
            with self.assertRaises(GateError):
                verify_cli_release_marker(invalid, digest)


if __name__ == "__main__":
    unittest.main()
