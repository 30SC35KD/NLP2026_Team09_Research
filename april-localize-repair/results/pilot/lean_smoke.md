# P0-E: Lean smoke test

- Lean project: `/home/alanliu/april-lean-env` (Lean 4.22.0-rc4 + Mathlib)
- records attempted: 20 (per error type: {'tme': 5, 'thme': 5, 'lme': 5, 'mlme': 5})
- `correct_proof` elaborates: 14/20
- `incorrect_proof` fails as expected: 18/20
- replayed gold patch elaborates (== correct): 14/20
- timeouts: 0
- dataset `line` reproduced by the live compiler: 15/15

| split | type | lines | dataset line | lean error lines (incorrect) | correct ok | incorrect ok | replay ok |
|---|---|---:|---:|---|---|---|---|
| val | tme | 2 | 1 | [1, 2] | True | False | True |
| val | tme | 2 | 2 | [2] | True | False | True |
| val | thme | 2 | None | [2] | True | False | True |
| test | thme | 2 | None | [1] | False | False | False |
| val | tme | 2 | 2 | [2] | True | False | True |
| val | lme | 2 | 2 | [2] | True | False | True |
| val | tme | 2 | 1 | [1] | False | False | False |
| val | thme | 2 | None | [1, 2] | False | False | False |
| val | tme | 2 | 2 | [2] | True | False | True |
| val | thme | 2 | None | [] | True | True | True |
| val | thme | 2 | None | [] | True | True | True |
| val | lme | 2 | 2 | [2] | True | False | True |
| val | lme | 2 | 1 | [1] | False | False | False |
| val | lme | 2 | 2 | [2] | True | False | True |
| test | lme | 2 | 2 | [2] | True | False | True |
| val | mlme | 2 | 1 | [1] | False | False | False |
| val | mlme | 2 | 1 | [1] | True | False | True |
| test | mlme | 2 | 1 | [1] | True | False | True |
| val | mlme | 2 | 1 | [1] | True | False | True |
| val | mlme | 2 | 1 | [1] | False | False | False |

**Reading.** A `correct_proof` that does not elaborate means the gold is not a standalone unit in this environment; an `incorrect_proof` that elaborates means the recorded error does not reproduce. Both are environment/protocol findings, not model findings.

