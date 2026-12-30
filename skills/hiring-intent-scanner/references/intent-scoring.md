# Intent Scoring Reference

Used by SKILL.md Step 5 and computed by `scripts/fetch.py`. The intent score ranks employers by how strongly their current job postings suggest a need. It is built only from what the postings show, and every part of it is printed next to the total so a reader can check it.

---

## Why Not Count Postings

If you rank employers by how many postings match, the top of the list is staffing firms and very large employers. Neither is a good lead. A 60-person company that opened its first "Head of Developer Relations" role last week is a far better one, and it has exactly one posting.

So the score rewards four things, and caps each of them.

---

## The Formula

`intent_score = role_breadth + open_roles + recency + leadership` (0 to 100)

| Part | Points | Rule |
|---|---|---|
| `role_breadth` | 15, 30 or 45 | 15 for each distinct requested role the employer is hiring for, up to 3 roles |
| `open_roles` | 5 to 20 | 5 for each distinct matching job title, up to 4 titles |
| `recency` | 2 to 20 | Age of the newest matching posting: 20 up to 7 days, 14 up to 14 days, 8 up to 30 days, 2 if older or undated |
| `leadership` | 0 or 15 | 15 if any matching title is a leadership or founding role: head, VP, SVP, EVP, vice president, director, chief, principal, founding, or lead (but not "lead generation") |

```python
breadth = min(max(distinct_roles_matched, 1), 3) * 15
volume = min(distinct_titles, 4) * 5
recency = 20 if newest_days <= 7 else 14 if newest_days <= 14 else 8 if newest_days <= 30 else 2
leadership = 15 if any_leadership_title else 0
intent_score = breadth + volume + recency + leadership
```

The age of a posting is taken from the employer's own posted date. When the employer did not publish one, the date the posting was first collected is used instead.

---

## Tiers

| Tier | Score | Typical shape |
|---|---|---|
| `hot` | 60 and above | Two or more requested roles open at once, with a fresh posting |
| `warm` | 40 to 59 | One requested role, posted in the last week, or an older leadership hire |
| `watch` | below 40 | One requested role, older posting, no leadership title |

---

## Worked Examples

These are the invented employers in `evals/fixtures/sample-response.json`, scored on 23 December 2026.

| Employer | Postings | Breadth | Open roles | Recency | Leadership | Score | Tier |
|---|---|---|---|---|---|---|---|
| Northwind Robotics | Head of Developer Relations (3 days old), Senior Growth Engineer | 30 | 10 | 20 | 15 | 75 | hot |
| Harborline Payments | Growth Engineer (2 days old), RevOps Manager | 30 | 10 | 20 | 0 | 60 | hot |
| Tidewater Analytics | Head of Developer Relations (22 days old) | 15 | 5 | 8 | 15 | 43 | warm |
| Quillfeather Labs | Growth Engineer (25 days old) | 15 | 5 | 8 | 0 | 28 | watch |

The sample dates are fixed, so the recency points fall as the sample ages.

---

## What the Score Does Not Know

- **Whether the employer is the real hiring company.** Staffing firms and recruiters post for clients. Step 5 checks this by hand.
- **Funding stage, headcount, revenue or industry.** Job postings do not carry them. Do not infer them.
- **Whether the role is new or a backfill.** A posting does not say. The description sometimes does ("first hire", "founding", "build the function"); quote it when it does.
- **Roles that are filled without a public posting.** The scan sees only published jobs.

The score is a ranking aid. The posting links are the evidence.
