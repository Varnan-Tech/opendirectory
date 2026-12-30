# hiring-intent-scanner

Find companies hiring for roles such as Growth Engineer or RevOps Manager. The skill ranks employers using postings from job boards, employer career sites and applicant tracking systems. Each result links to the evidence behind its score.

The skill searches The [Jobs API](https://thejobsapi.com/). Try the daily US sample without signing in, or connect your account for a full search.

<!-- OPENDIRECTORY_INSTALL_START -->
## Install

### Option A: npx CLI (Recommended)

No global install. Always runs the latest version.

```bash
npx "@opendirectory.dev/skills" install hiring-intent-scanner --target claude
```

### Option B: skills.sh

```bash
npx skills add Varnan-Tech/opendirectory --skill hiring-intent-scanner
```

Requires Node.js. Add `--global` to install to `~/.claude/skills/` instead of the current project.

### Option C: Claude Desktop App

<video src="https://github.com/user-attachments/assets/cea8b565-2002-4a87-8857-d902bfcfdc1c" controls width="100%"></video>

**Step 1: Download the skill from GitHub**

1. Copy the URL of this specific skill folder from your browser's address bar.
2. Go to [download-directory.github.io](https://download-directory.github.io/).
3. Paste the URL and click **Enter** to download.

**Step 2: Install in Claude**

1. Open your **Claude desktop app**.
2. Go to the sidebar on the left side and click on the **Customize** section.
3. Click on the **Skills** tab, then click on the **+** button to create a new skill.
4. Choose **Upload a skill**, then drag and drop the `.zip` file or extracted folder.

> **Note:** For some skills, the `SKILL.md` file might be located inside a subfolder. Always upload the specific folder that contains the `SKILL.md` file.

### Option D: Claude Code Native

Run these commands inside Claude Code:

```bash
/plugin marketplace add Varnan-Tech/opendirectory
/plugin install opendirectory-gtm-skills@opendirectory-marketplace
```

### Option E: Manus AI

<video src="https://github.com/user-attachments/assets/17cbee2a-9e17-4bd4-ac46-68e0e92ffab4" controls width="100%"></video>

[**Install in Manus AI**](https://manus.im/import-skills?githubUrl=https%3A%2F%2Fgithub.com%2FVarnan-Tech%2Fopendirectory%2Ftree%2Fmain%2Fskills%2Fhiring-intent-scanner&utm_source=opendirectory)

Manus AI users can import a skill directly from its OpenDirectory skill page. This is the easiest path when you want Manus to pull the skill from GitHub for you.

1. Open the skill you want from the [opendirectory homepage](https://opendirectory.dev).
2. In the install panel, select the **Manus AI** tab.
3. Click **Install in Manus AI** - this opens Manus with the skill GitHub URL already attached.
4. Confirm the import inside Manus AI.

> If your Manus workspace prefers file uploads, use the **Download** tab instead and upload the downloaded `.skill.zip` file inside Manus.
<!-- OPENDIRECTORY_INSTALL_END -->


## What It Does

- Searches current job postings by title in the United States, Canada, the United Kingdom, Australia or Germany
- Groups postings by employer and removes duplicates and unusable records
- Scores each employer from 0 to 100 on role breadth, open roles, recency and seniority, and shows the four parts next to the total
- Sorts employers into hot, warm and watch tiers
- Has the agent check each top employer by hand: real hiring company or staffing firm, real match or lookalike title, fit with your product
- Writes a "why now" line and a suggested outreach angle per account, each tied to a posting link
- Shows the search and its cost before running it, and caps every run
- Saves output to `docs/hiring-intent/[date]-[run].md`

## Requirements

| Requirement | Purpose | How to Set Up |
|---|---|---|
| Python 3.9+ | Runs `scripts/fetch.py` (standard library only, nothing to install) | python.org |
| The Jobs API key (optional) | Full searches across job boards, employer career sites and applicant tracking systems | [thejobsapi.com/sign-up](https://thejobsapi.com/sign-up) for a 14-day free trial, no card needed |

No external AI API key needed.

## Try with free sample jobs

```bash
python3 scripts/fetch.py Engineer --demo --stdout
```

Search one title in a shared sample of 500 US jobs refreshed daily at midnight UTC. No login or key needed. Even if a key is set, the demo never sends it or uses plan credits. The report includes the current sample size and number of matches. You can add `--remote-only` or `--descriptions`. Multiple titles, other countries, keywords and time filters require an account.

## Connect your account

Set `THEJOBSAPI_KEY` in your shell or your agent's environment. See `.env.example` for details.

For an offline walkthrough with invented companies:

```bash
python3 scripts/fetch.py "Head of Developer Relations" "Growth Engineer" "RevOps Manager" \
  --fixture evals/fixtures/sample-response.json --stdout
```

## How to Use

```
"Find companies hiring a Head of Developer Relations or Developer Advocate. We sell an API docs platform."
"Who is hiring RevOps Managers in the US this week?"
"Build a lead list from hiring signals: Growth Engineer, Head of Growth. Fintech only."
"Scan job posts for buying intent for my product: a data observability tool for analytics teams."
"Which UK companies opened a Head of Security role in the last 30 days?"
"Show me how hiring-intent-scanner works on the sample data."
```

Describe your product in a sentence or two and the skill ties each "why now" line to it. If you do not know which titles to search, describe the product and the skill proposes titles for you to confirm.

## Where the Data Comes From

The [Jobs API](https://thejobsapi.com/) collects postings from job boards, employer career sites and applicant tracking systems. See the [sources page](https://thejobsapi.com/sources) for coverage.

- **Source selection.** The skill does not query LinkedIn directly or filter by specific job board.
- **Five countries:** `US` (default), `CA`, `GB`, `AU`, `DE`. One country per run. Other countries are not covered.
- **No industry or funding-stage field.** Narrow by industry with `--keywords`. Funding stage is not in job data, and the skill will not guess it.
- **Pay is the employer's stated figure or nothing.** It is shown in its own currency and period and is never converted or estimated.

## Why an Intent Score, Not a Posting Count

Rank employers by how many postings match and the top of the list is staffing firms and very large companies. A 60-person company that opened its first developer relations role last week has one posting and is the better lead.

`intent_score = role_breadth + open_roles + recency + leadership`

- `role_breadth`: 15 per distinct requested role the employer is hiring for, up to 45
- `open_roles`: 5 per distinct matching title, up to 20
- `recency`: 20 if the newest posting is at most 7 days old, 14 up to 14 days, 8 up to 30 days, 2 if older
- `leadership`: 15 if any matching title is a leadership or founding role

Hot is 60 and above, warm is 40 to 59, watch is below 40. See `references/intent-scoring.md` for worked examples and for what the score does not know.

## Cost Per Run

- `--demo` uses the free sample. Full searches have a [free 14-day trial](https://thejobsapi.com/sign-up).
- For account searches, requests and returned job records count toward the plan. A default run is capped at 10 requests and 200 job records. Raise the caps with `--max-jobs` and `--max-requests` only when you mean to.
- `--dry-run` and `--fixture` request nothing.
- AI analysis: uses the model already running the skill; no additional cost.

## Standalone Script

Run the search and scoring from the terminal without an agent. Useful for scheduled jobs or for looking at the data before writing outreach.

```bash
# Basic usage
python3 scripts/fetch.py "Head of Developer Relations" "Growth Engineer"

# A shorter window, an industry filter
python3 scripts/fetch.py "RevOps Manager" --country US --window 7d --keywords "fintech OR payments"

# Titles from a file (one per line), with job description excerpts
python3 scripts/fetch.py --roles-file roles.txt --descriptions --output results.json

# See the search and its caps without requesting anything
python3 scripts/fetch.py "Growth Engineer" --dry-run

# Print to stdout
python3 scripts/fetch.py "Growth Engineer" --stdout | jq '.companies[0]'
```

Script output fields per employer:

- `company`, `intent_score`, `tier`, `score_breakdown`, `roles_matched`, `newest_posting_days`
- `postings`: all postings used in the score, newest first, each with `title`, `url`, `posted_at`, `first_seen_at`, `locations`, `remote`, `salary`, `source`
- top level: `usage` (requests and job records spent), `stop_reason`, `stats`, `data_quality_flags`

The script stops only when the API says there are no more results or when a cap is reached. It waits and retries on rate limits and brief outages, does not retry when the plan's allowance is used up, and keeps what it has collected if a later page fails. The key is sent in the `Authorization` header only and is never printed. Errors and limits are described in The [Jobs API](https://thejobsapi.com/docs/errors) documentation.

## Tests

Offline, no key needed:

```bash
python3 -m unittest discover -s scripts -p "test_*.py"
```

## Project Structure

```
hiring-intent-scanner/
├── SKILL.md
├── README.md
├── package.json
├── .env.example
├── scripts/
│   ├── fetch.py           search, de-duplicate, group and score (no agent needed)
│   └── test_fetch.py      offline tests with a stubbed HTTP layer
├── evals/
│   ├── evals.json
│   └── fixtures/
│       └── sample-response.json   invented employers for offline runs
└── references/
    ├── intent-scoring.md
    └── role-signals.md
```

## License

MIT
