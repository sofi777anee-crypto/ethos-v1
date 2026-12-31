import tempfile
import unittest
from pathlib import Path

from agent.accounts import AccountManager
from agent.cache import LLMCache
from agent.persistent_cache import PersistentToolCache, SemanticQueryCache


class AccountAndCacheTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_account_lifecycle_and_key_revocation(self):
        manager = AccountManager(self.root / "accounts.db")
        account = manager.register("User@Example.com", "secret123")
        self.assertEqual(account["email"], "user@example.com")
        self.assertTrue(manager.auth_required())
        self.assertIsNotNone(manager.verify_api_key(account["api_key"]))

        logged_in = manager.login("user@example.com", "secret123")
        self.assertEqual(logged_in["user_id"], account["user_id"])

        remaining_ok, remaining = manager.check_quota(account["user_id"])
        self.assertTrue(remaining_ok)
        self.assertEqual(remaining, account["token_quota"])

        manager.record_usage(account["user_id"], 2500)
        self.assertEqual(manager.get_account(account["user_id"])["tokens_used"], 2500)
        manager.update_account(account["user_id"], new_password="newsecret456", current_password="secret123")
        self.assertEqual(manager.login("user@example.com", "newsecret456")["user_id"], account["user_id"])

        updated = manager.update_plan(account["user_id"], "pro")
        self.assertEqual(updated["plan"], "pro")
        self.assertEqual(updated["remaining_tokens"], 2_000_000 - 2500)

        self.assertTrue(manager.revoke_api_key(account["api_key"]))
        self.assertIsNone(manager.verify_api_key(account["api_key"]))
        self.assertTrue(manager.delete_account(account["user_id"]))
        self.assertIsNone(manager.get_account(account["user_id"]))

    def test_llm_cache_roundtrip(self):
        cache = LLMCache(self.root / "llm.db")
        key = cache.make_key("model", "system", [{"role": "user", "content": "hi"}])
        self.assertIsNone(cache.get(key))
        cache.put(key, "model", {"content": "hello"})
        self.assertEqual(cache.get(key), {"content": "hello"})
        self.assertEqual(cache.stats()["entries"], 1)

    def test_persistent_tool_cache_roundtrip_and_expiry(self):
        cache = PersistentToolCache(self.root / "tool.db")
        cache.put("web_search", {"query": "ethos"}, '{"results": []}', now_ts=100.0)
        self.assertEqual(
            cache.get("web_search", {"query": "ethos"}, now_ts=101.0),
            '{"results": []}',
        )
        self.assertIsNone(cache.get("web_search", {"query": "ethos"}, now_ts=5000.0))

    def test_semantic_cache_roundtrip(self):
        cache = SemanticQueryCache(self.root / "semantic.db")
        cache.put("What is the weather in Paris?", "Sunny", model="model", now_ts=100.0)
        hit = cache.get("What is the weather in Paris?", model="model", now_ts=101.0)
        self.assertIsNotNone(hit)
        self.assertEqual(hit[0], "Sunny")
        self.assertEqual(hit[1], 1.0)
        self.assertIsNone(cache.get("What is the weather in Paris?", model="model", now_ts=5000.0))


if __name__ == "__main__":
    unittest.main()
