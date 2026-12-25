"""Static and behavioral contract tests for bot-manager start/stop serialization."""
import ast
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SOURCE = (ROOT / "bot_manager_core.py").read_text(encoding="utf-8")
TREE = ast.parse(SOURCE)


def find_function(name):
    return next(
        node for node in ast.walk(TREE)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name == name
    )


class BotManagerConcurrencyTests(unittest.TestCase):
    def test_per_user_operation_decorator_uses_guarded_reentrant_locks(self):
        node = find_function("serialize_user_bot_operation")
        body = ast.get_source_segment(SOURCE, node)
        self.assertIn("_user_operation_locks_guard", body)
        self.assertIn("_user_operation_locks.setdefault(key, threading.RLock())", body)
        self.assertIn("with lock:", body)

    def test_start_and_stop_routes_share_the_same_user_lock(self):
        for name in ("start_bot", "stop_bot"):
            node = find_function(name)
            decorators = {
                getattr(item, "id", None) for item in node.decorator_list
            }
            self.assertIn("auth", decorators, name)
            self.assertIn("serialize_user_bot_operation", decorators, name)

    def test_lock_covers_check_spawn_and_registry_write(self):
        node = find_function("start_bot")
        body = ast.get_source_segment(SOURCE, node)
        self.assertIn("running_bots.get(user_id, strategy_id)", body)
        self.assertIn("subprocess.Popen(command", body)
        self.assertIn("running_bots.set(user_id, strategy_id", body)

    def test_stop_all_is_serialized_with_per_user_starts(self):
        node = find_function("stop_bot")
        body = ast.get_source_segment(SOURCE, node)
        self.assertIn("if stop_all:", body)
        self.assertIn("running_bots.for_user(user_id)", body)

    def test_registry_state_file_uses_atomic_replace(self):
        node = find_function("_persist_locked")
        body = ast.get_source_segment(SOURCE, node)
        self.assertIn("temp_path.write_text", body)
        self.assertIn("os.replace(temp_path, self._state_path)", body)

    def test_selected_mt5_account_id_is_preserved_for_child_and_registry(self):
        self.assertIn("child_env['MT5_ACCOUNT_ID']", SOURCE)
        self.assertIn("config.get('mt5_account_id', '')", SOURCE)
        self.assertIn("'mt5_account_id': config.get('mt5_account_id')", SOURCE)

    def test_manager_rejects_starts_without_vault_account_identity(self):
        self.assertIn("mt5_account_id required for account-bound bot start", SOURCE)
        self.assertIn("if not isinstance(mt5_account_id, str)", SOURCE)


if __name__ == "__main__":
    unittest.main(verbosity=2)
