import tempfile
import unittest
from pathlib import Path

from agent.knowledge import KnowledgeBase


class KnowledgeBaseTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.base = KnowledgeBase(Path(self.temp_dir.name) / "knowledge.db", Path(self.temp_dir.name) / "workspace")

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_replace_namespace_removes_deleted_and_disabled_documents(self):
        self.base.replace_namespace("profile_knowledge", {
            "profile_knowledge/one.md": "The user's preferred language is Arabic.",
            "profile_knowledge/two.md": "The user prefers dark mode.",
        })
        self.assertEqual(len(self.base.search("Arabic", path_prefix="profile_knowledge/")), 1)
        self.base.replace_namespace("profile_knowledge", {
            "profile_knowledge/two.md": "The user prefers dark mode.",
        })
        self.assertEqual(self.base.search("Arabic", path_prefix="profile_knowledge/"), [])
        self.assertEqual(len(self.base.search("dark mode", path_prefix="profile_knowledge/")), 1)

    def test_same_title_documents_can_coexist(self):
        self.base.replace_namespace("profile_knowledge", {
            "profile_knowledge/id-a.md": "Alpha project detail.",
            "profile_knowledge/id-b.md": "Beta project detail.",
        })
        results = self.base.search("project detail", path_prefix="profile_knowledge/")
        self.assertEqual({result["doc_path"] for result in results}, {"profile_knowledge/id-a.md", "profile_knowledge/id-b.md"})


    def test_search_deduplicates_chunks_from_same_document(self):
        long_text = "alpha beta " * 160
        self.base.index_text("profile_knowledge/long.md", long_text)
        hits = self.base.search("alpha beta", path_prefix="profile_knowledge/")
        self.assertEqual([hit["doc_path"] for hit in hits].count("profile_knowledge/long.md"), 1)

    def test_search_handles_punctuation_and_fts_syntax(self):
        self.base.index_text("profile_knowledge/punct.md", "Notes about C++ and node.js deployment")
        hits = self.base.search('C++ "node.js" OR (deployment:', path_prefix="profile_knowledge/")
        self.assertTrue(any(hit["doc_path"] == "profile_knowledge/punct.md" for hit in hits))


if __name__ == "__main__":
    unittest.main()
