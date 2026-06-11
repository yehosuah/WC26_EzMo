# WC26 Command Center End Goal

Date: 2026-06-10

## Product Direction

WC26 is a World Cup 2026 prediction operations product.

The command center should focus only on the FIFA World Cup 2026 tournament prediction slate. It should not feel like a generic model lab, backtesting dashboard, historical analytics surface, or previous-match review tool.

## Command Center Scope

In the command center, we care about:

- Current World Cup 2026 fixtures.
- Latest tournament prediction run.
- Prediction coverage across the World Cup 2026 slate.
- Calibration mismatch risk for current tournament predictions.
- Biggest model-vs-baseline disagreements for upcoming World Cup 2026 matches.
- Stale or missing tournament inputs that could affect predictions.
- Operator focus: what should be inspected or rerun next.

In the command center, we do not care about:

- Backtesting.
- Previous matches as a primary product surface.
- Prior seasons.
- Historical league data.
- Generic model experimentation.
- Old tournament analytics.

## Design-System Implication

The Model Ops command center should become the anchor screen for a new WC26 product design language.

The design language should feel:

- Professional and artistic-grade.
- Operator-first.
- Tournament-specific.
- Dense, but elegant.
- Built for confident prediction monitoring.
- Focused on World Cup 2026 decisions, not abstract model diagnostics.

Future screens such as Matches, Teams, Tournaments, Reports, and Data Health should inherit from this direction once it is implemented and validated.

## Working Principle

Every design or implementation decision should be checked against this question:

Does this help an operator understand and improve the current World Cup 2026 prediction slate?

If the answer is no, it probably does not belong in the command center.
