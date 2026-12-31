# Architecture

```mermaid
flowchart TD
  F[Folder of files] --> B[batch.py: mark QUEUED]
  B --> R[Workers: clean image + two OCR engines]
  R -->|unreadable| X[FAILED with reason]
  R --> M{Match a saved template}
  M -->|one clear match| P[Parse and merge]
  M -->|two close matches| P
  M -->|none| D{Draft already waiting?}
  D -->|no| L[Local LLM proposes labels]
  L --> C[Code checks the proposal] --> A[DRAFT template]
  A --> H[Person runs approve.py] --> T[ACTIVE template]
  T --> M
  D -->|yes| P
  A --> P
  P --> V[Validation rules]
  V --> Q{Any reason to doubt?}
  Q -->|no| OK[AUTO_ACCEPT]
  Q -->|yes| HR[HUMAN_REVIEW, status PENDING]
  OK --> S[(SQLite)]
  HR --> S
  S --> K[Re-check all cards of the same student]
  K --> S
```

A record with no matching, ambiguous or unapproved template is always `HUMAN_REVIEW`.
