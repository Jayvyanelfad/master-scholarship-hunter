# 🎯 Opportunity Hunter

**Discover. Verify. Qualify.**

Opportunity Hunter is an evidence-first platform being evolved from Master Scholarship Hunter. Phase 1 establishes a single verified applicant profile and a normalized, category-aware opportunity contract for four independent engines:

- Master's scholarships
- Technology jobs and internships
- Music and creative opportunities
- English/French and international opportunities

Only the Master's scholarship engine performs discovery in this phase. The other categories have deliberately not been given placeholder crawlers or synthetic results.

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
