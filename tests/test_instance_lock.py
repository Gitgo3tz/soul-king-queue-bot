import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from instance_lock import acquire_instance_lock


class InstanceLockTests(unittest.TestCase):
    def test_second_instance_exits_instead_of_double_pinging(self):
        with tempfile.TemporaryDirectory() as directory:
            lock_path = Path(directory) / "data" / "soul-king.lock"
            first = acquire_instance_lock(lock_path)
            try:
                with self.assertRaisesRegex(SystemExit, "already running"):
                    acquire_instance_lock(lock_path)
            finally:
                first.close()

    def test_lock_can_be_retaken_after_first_instance_ends(self):
        with tempfile.TemporaryDirectory() as directory:
            lock_path = Path(directory) / "soul-king.lock"
            acquire_instance_lock(lock_path).close()
            second = acquire_instance_lock(lock_path)
            second.close()


if __name__ == "__main__":
    unittest.main()
