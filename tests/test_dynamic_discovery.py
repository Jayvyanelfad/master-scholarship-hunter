import unittest

from my_actor.dynamic_discovery import build_dynamic_adapters, dynamic_candidates, safe_public_https_url
from my_actor.search_discovery import SearchCandidate


def lead(url="https://cs.example.edu/funding/masters", title="Fully funded Master's Computer Science scholarship", description="Tuition and stipend for international students"):
    return SearchCandidate(title=title, url=url, description=description, query="fixture")


class DynamicDiscoveryTests(unittest.TestCase):
    def test_private_and_non_https_urls_are_rejected(self):
        for url in ("http://example.edu/x", "https://localhost/x", "https://127.0.0.1/x", "https://169.254.169.254/latest"):
            self.assertFalse(safe_public_https_url(url), url)

    def test_new_institutional_domain_is_retained_but_unverified(self):
        adapter = build_dynamic_adapters((lead(),), limit=2, per_domain=1)[0]
        self.assertTrue(adapter.enabled)
        self.assertFalse(adapter.detail_is_official)
        self.assertTrue(adapter.is_detail_url("https://cs.example.edu/funding/masters"))

    def test_domain_and_duplicate_caps_are_enforced(self):
        candidates = (lead(), lead("https://cs.example.edu/funding/ai"), lead("https://other.example.edu/funding/master"))
        kept = dynamic_candidates(candidates, limit=10, per_domain=1)
        self.assertEqual(len(kept), 2)


if __name__ == "__main__":
    unittest.main()
