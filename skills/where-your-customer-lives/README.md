# where-your-customer-lives

Give this skill a product utility and ICP. It searches Reddit, Hacker News, and DuckDuckGo to find the specific communities where your customer actually gathers -- then builds a per-channel playbook: evidence your ICP is there, one entry tactic, one content angle, and specific anti-patterns.

Stop guessing which communities to post in. Get signal-traced evidence.

<!-- OPENDIRECTORY_INSTALL_START -->
## Install

### Option A: npx CLI (Recommended)

No global install. Always runs the latest version.

```bash
npx "@opendirectory.dev/skills" install where-your-customer-lives --target claude
```

### Option B: skills.sh

```bash
npx skills add Varnan-Tech/opendirectory --skill where-your-customer-lives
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

[**Install in Manus AI**](https://manus.im/import-skills?githubUrl=https%3A%2F%2Fgithub.com%2FVarnan-Tech%2Fopendirectory%2Ftree%2Fmain%2Fskills%2Fwhere-your-customer-lives&utm_source=opendirectory)

Manus AI users can import a skill directly from its OpenDirectory skill page. This is the easiest path when you want Manus to pull the skill from GitHub for you.

1. Open the skill you want from the [opendirectory homepage](https://opendirectory.dev).
2. In the install panel, select the **Manus AI** tab.
3. Click **Install in Manus AI** - this opens Manus with the skill GitHub URL already attached.
4. Confirm the import inside Manus AI.

> If your Manus workspace prefers file uploads, use the **Download** tab instead and upload the downloaded `.skill.zip` file inside Manus.
<!-- OPENDIRECTORY_INSTALL_END -->


## What It Does

- Accepts: product description + ICP role + ICP pain + competitors (any combination)
- Signal-traces: searches Reddit/HN for posts matching your ICP, extracts which communities those posts came from
- Competitor layer: searches where competitors are discussed -- those communities have evaluating ICP
- Discovers 7 channel types: Reddit, Slack, Discord, Newsletter, Podcast, Conference, YouTube
- Fetches actual member counts from Reddit API and DuckDuckGo snippets -- no estimates
- Scores channels: ICP signal count (10x) + size (log scale) + activity + competitor mentions - entry penalty
- Generates per-channel playbook: who is here, entry tactic, content angle, anti-patterns
- Saves to `docs/channel-map/[slug]-[date].md` + JSON snapshot

## Requirements

| Requirement | Purpose | How to Set Up |
|---|---|---|
| GITHUB_TOKEN | Optional -- improves competitor layer rate limit | github.com/settings/tokens (no scopes needed) |

No other API keys required.

## Setup

```bash
cp .env.example .env
# Add GITHUB_TOKEN if you want higher GitHub rate limits for competitor enrichment
```

## How to Use

```
"Where does my customer live? I build observability tools for DevOps engineers."
"Find communities for my ICP: sales leaders at B2B SaaS startups dealing with low reply rates."
"Where should I post? Competitors: Clay, Apollo. ICP: growth engineers."
"What channels does my ICP use? Product: compliance automation for community banks."
"I build payment APIs for marketplaces. Who should I reach out to and where?"
```

Include competitor names for richer channel discovery. Include ICP role + pain for accurate signal-tracing.

## Why This Instead of Googling

A founder doing this manually would:
- Google "devops communities" and get listicles with outdated or generic results
- Post in r/devops without knowing if their ICP is actually there
- Spend a month in the wrong Slack before realizing it's not their market

This skill traces backwards from actual ICP pain posts to their source communities. The channels it returns are the ones where your ICP is already discussing the exact problem you solve.

## Channel Scoring

```
channel_score = (
    icp_signal_count * 10              # signals traced here -- highest weight
    + log10(members) * 15, max 50      # community size (log scale)
    + activity_score, max 30           # posts/week proxy
    + competitor_mentions * 5          # competitor discussed = ICP evaluating
) - entry_penalty                      # -20 paid, -10 invite-only, 0 open
```

Score tiers: top-priority (100+), high (60-99), medium (30-59), low (<30).

## Velocity Tracking

Run the skill every quarter. JSON snapshots in `docs/channel-map/` let you track which communities grow or shrink for your ICP over time.

## Cost Per Run

- Reddit, HN: free, no auth
- Optional Reddit fallback: if Reddit blocks the public JSON endpoint and APIFY_API_TOKEN is set, blocked searches are read through an Apify Actor, which charges per result
- DuckDuckGo: free, no auth
- GitHub: free with optional token
- AI analysis: uses the model running the skill
- Total: free unless the optional Apify fallback is enabled, in which case it is paid per result

## Standalone Script

Run channel discovery without Claude. Useful when you want raw channel data first, then bring it to any AI for analysis.

```bash
# Basic usage
python3 scripts/fetch.py "devops monitoring" --icp-role "DevOps engineers" --icp-pain "alert fatigue"

# With competitors
python3 scripts/fetch.py "B2B sales" --competitors "Clay,Apollo,HubSpot" --output results.json

# Print to stdout
python3 scripts/fetch.py "startup gtm" --icp-role "technical co-founders" --stdout | jq '.summary'

# With GitHub token
GITHUB_TOKEN=your_token python3 scripts/fetch.py "devops tools" --competitors "Datadog,Grafana"
```

The script writes a JSON file with all discovered channels. Open it with Claude and ask: "Generate a channel playbook from this data."

## Project Structure

```
where-your-customer-lives/
├── SKILL.md
├── README.md
├── .env.example
├── scripts/
│   └── fetch.py           standalone channel discovery script
├── evals/
│   └── evals.json         5 test cases
└── references/
    ├── channel-types.md   7 channel types, discovery methods, scoring notes
    ├── entry-tactics.md   entry tactic templates per channel type
    └── scoring-guide.md   channel scoring formula and tier thresholds
```

## What map-your-market Does vs. This Skill

| | map-your-market | where-your-customer-lives |
|---|---|---|
| Question answered | What does my market care about? | Where does my market gather? |
| Output | Pain clusters, ICP profile, positioning framework | Ranked channel list with per-channel playbook |
| Data sources | Reddit, HN, GitHub Issues, G2, Trends | Reddit, HN, DuckDuckGo (7 channel types) |
| Primary use | Market research, messaging | Distribution, outreach, GTM channels |

Run both for a complete picture: map-your-market tells you what to say, where-your-customer-lives tells you where to say it.

## License

MIT
