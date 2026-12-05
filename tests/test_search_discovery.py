import unittest

from my_actor.search_discovery import build_queries, discover_with_brave


class SearchDiscoveryTests(unittest.TestCase):
    def test_query_generation_is_varied_and_bounded(self):
        queries = build_queries(limit=100)
        self.assertEqual(len(queries), 100)
        self.assertTrue(any("Benin" in query for query in queries))
        self.assertTrue(any("Germany" in query for query in queries))
        self.assertTrue(any("Data Science" in query for query in queries))

    def test_missing_key_is_a_visible_graceful_skip(self):
        report = discover_with_brave(api_key="", max_queries=3)
        self.assertFalse(report.attempted)
        self.assertIn("BRAVE_SEARCH_API_KEY", report.error)
        self.assertEqual(len(report.queries), 3)


if __name__ == "__main__":
    unittest.main()
