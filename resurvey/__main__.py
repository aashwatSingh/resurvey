"""python -m resurvey: run every check on the committed snapshots and print the results."""

from __future__ import annotations

import json
from pathlib import Path

from . import checks, evaluate, network

DATA = Path(__file__).resolve().parent.parent / "data"


def load(city: str) -> dict:
    return json.loads((DATA / f"{city}.json").read_text())


def main() -> None:
    brookline, beverly = load("brookline"), load("beverly")

    print("Survey against survey: streets with no work on record")
    pairs = [network.compare(brookline, "2023", "2025", label="Brookline 2023 to 2025, as published"),
             network.compare(brookline, "2023", "2025", rescored=True,
                             label="Brookline 2023 (scored again) to 2025")]
    pairs += [network.compare(beverly, p.prev, p.now, label=f"Beverly {p.label}")
              for p in network.history(beverly)]
    for p in pairs:
        print(f"  {p.label:<42} {p.untouched:>5} streets  median {p.median_change:+5.1f}  "
              f"rose {p.share_risen:4.0%}  -> {p.verdict}")

    verdicts = checks.run(brookline)
    s = evaluate.score(brookline, verdicts)
    print("\nBrookline, street by street (2023 scored again, against 2025)")
    print(f"  flagged                 {s.flagged} of {s.segments}")
    for name, c in sorted(s.by_check.items()):
        print(f"    {name:<12} {c['flagged']:>4}  (reviewers adjusted {c['adjusted']}, looked at {c['reviewed']})")
    print(f"  reviewers adjusted      {s.adjusted}; Resurvey flagged {s.adjusted_flagged} of them")
    print(f"  reviewers looked at     {s.reviewed}; Resurvey flagged {s.reviewed_flagged} of them")
    print(f"  proposed scores         {s.proposals}; {s.proposals_matched} within 2 points of the reviewers'")
    print(f"  flagged, never reviewed {s.flagged_unreviewed}")
    print(f"  treatment cost moved    reviewers ${s.reviewer_dollars:,.0f}; "
          f"Resurvey's proposals ${s.resurvey_dollars:,.0f}")
    print("\n  Largest flags no reviewer looked at:")
    for v in s.unreviewed[:8]:
        print(f"    ${v.dollars_at_stake:>9,.0f}  {v.name:<24} {v.before:5.1f} -> {v.now:5.1f}  "
              f"{', '.join(f.title for f in v.findings)}")


if __name__ == "__main__":
    main()
