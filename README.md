# 🎯 Opportunity Hunter

**Discover. Verify. Qualify.**

Opportunity Hunter is an evidence-first platform being evolved from Master Scholarship Hunter. Phase 1 establishes a single verified applicant profile and a normalized, category-aware opportunity contract for four independent engines:

- Master's scholarships
- Technology jobs and internships
- Music and creative opportunities
- English/French and international opportunities

Only the Master's scholarship engine performs discovery in this phase. The other categories have deliberately not been given placeholder crawlers or synthetic results.

### Global discovery and verification

The scholarship engine combines an expandable registry of official government, university, and institutional adapters with reputable discovery sources. Current coverage includes Erasmus Mundus, DAAD, VLIR-UOS, Chevening, MEXT, Mastercard Foundation, Government of Ireland, Swedish Institute, Study in Finland, Study in Norway, Swiss Government Excellence, OeAD/Austria, Australia Awards, and WeMakeScholars. Sources that cannot be fetched reliably are listed as disabled with their reason rather than silently dropped.

Every listing is only a lead. The Actor preserves it with a lifecycle status (`official_verification_pending`, `needs_nationality_verification`, `needs_funding_verification`, `needs_degree_verification`, `needs_deadline_verification`, `potentially_relevant`, `verified_eligible`, `ineligible`, or `expired`) and follows official programme/application evidence before it can become a strict match. Full funding always means both tuition and living support are verified; citizenship and residence are evaluated separately.

For newly announced calls, set `search_provider` to `brave` and add the `BRAVE_SEARCH_API_KEY` Actor secret. This uses Brave's permitted JSON Search API with varied country/field/2027 queries; it never scrapes search-engine HTML. Safe API results from new university and institutional domains enter a bounded dynamic-lead crawler (HTTPS only; private/metadata hosts rejected; per-domain and total caps). They remain unverified leads and cannot become strict matches until official evidence is confirmed. Without the secret the run continues with a visible skipped-search diagnostic.

Published admission evidence (IELTS, TOEFL, PTE, Duolingo English Test, GRE, GMAT, entrance exams, interviews, research proposals, portfolios, work experience, and academic thresholds) is stored with an explicit required/waivable/optional/not-required/unknown classification. It signals preparation work; it does not silently reject a scholarship.

Each run stores source health history and reports configured, attempted, successful, failed, and zero-record sources; pages searched; candidates discovered and deduplicated; official verifications; rejections; and whether request limits truncated coverage. A zero strict-match result is therefore diagnostic evidence, not a claim that no scholarships exist.

Email is event-driven: new or changed promising/verified leads and approaching deadlines send immediately. Unchanged leads only appear at the configurable `email_digest_days` interval. Runs with no actionable lead do not send repetitive empty-result mail.

Powered by Python, Apify, Crawlee, and BeautifulSoup, it searches scholarship databases, university websites, government programmes, and official funding portals.

Unlike basic aggregators, it does not simply collect titles and label them as opportunities. Every future engine will use source-backed evidence, retain unknowns as unknowns, and record why an item matched, was rejected, or still needs verification.

### 🎯 Phase 1 foundation

`my_actor/applicant_profile.py` holds the shared structured applicant profile. It explicitly marks paid remote-work authorization in India and the exact music qualification as unresolved rather than guessing.

`my_actor/opportunity_models.py` defines common fields for identifiers, category, source provenance, location/work arrangement, support, deadlines, eligibility, evidence, match reasons, missing evidence, and verification time. It keeps category-specific scholarship, technology-work, music/creative, and language/international details separate.

The contract enforces two rules that callers cannot bypass:

- **A strong match requires verified gates.** Unknown or unverified eligibility (nationality, destination, application location, paid compensation, work authorization, remote eligibility, music qualification, notation, language proficiency) raises an error instead of becoming a strong match. Empty evidence also blocks it.
- **Unknowns stay unknown.** Records that are not fully proven are `needs_verification` or `possible_match`, with the unanswered questions listed. Uncertainty that does not block a decision (for example an unstated residence rule) is kept in `unresolved_notes` rather than discarded or silently upgraded.

`my_actor/opportunity_bridge.py` converts an already-evaluated scholarship record from the strict pipeline into this shared contract. It is deliberately one-way and faithful: it never upgrades a match, never invents a URL or timestamp, and downgrades a legacy `strong_match` to `needs_verification` if the shared contract disagrees.

The active scholarship evaluator continues to use its legacy profile dictionary, generated from the centralized profile, so its Master's-only, full-tuition-plus-living, nationality, destination, application-location, deadline, and official-evidence gates are unchanged. Every value in that dictionary is now derived from `APPLICANT_PROFILE`, so the profile is the single source of truth rather than a parallel copy.

### 🎓 Active scholarship engine

Help identify genuinely accessible, fully funded international Master's opportunities in:

- Computer Science
- Artificial Intelligence and Machine Learning
- Software Engineering
- Data Science and Data Engineering
- Cybersecurity
- Information Technology
- Robotics and related computing disciplines

### 🔍 Core Capabilities

- Multi-source scholarship discovery.
- Official programme and application-page verification.
- Master's degree eligibility analysis.
- Full tuition and living-support verification.
- Nationality and residency eligibility checks.
- Destination-country validation.
- Application deadline tracking.
- Duplicate detection and source consolidation.
- Automated email reporting.
- Evidence-based match classification.

### 🛡️ Evidence-First Matching

Every opportunity passes through strict eligibility checks.

A scholarship is recommended only when the available official evidence confirms all required conditions.

Unknown information is never automatically treated as eligibility.

### ⚙️ Technology Stack

- Python
- Apify Actors
- Crawlee
- BeautifulSoup
- HTML parsing and web scraping
- SMTP email notifications
- Automated testing with Python unittest

### 🌍 Active research coverage

The system includes adapters for multiple scholarship discovery sources, including Erasmus Mundus, DAAD, VLIR-UOS, Chevening, MEXT, Mastercard Foundation, Government of Ireland scholarships, and other national scholarship programmes.

### 🚀 Next phase

Add one independently tested technology opportunity engine, including paid-compensation, remote-work, no-relocation, and India work-authorization evidence gates. Music and language/international engines should then be added with their own category-specific evaluators and official-source adapters.
