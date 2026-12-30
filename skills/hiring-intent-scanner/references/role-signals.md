# Role Signals Reference

Used by SKILL.md Step 2 when the user describes a product but has not chosen job titles. A hire is a budget decision that has already been made: a company that opens a role has agreed it has the problem that role exists to solve. Pick titles whose day-to-day work touches the user's product.

---

## How to Pick Titles

1. **Start from the buyer or the daily user of the product**, not from the industry. If a RevOps manager would run the tool, "RevOps Manager" is the title.
2. **Prefer titles that mark a new function** over titles every company has. "Head of Developer Relations" says a company just decided to invest in developers. "Software Engineer" says nothing.
3. **Use the exact wording employers use.** Titles are matched as phrases inside the job title, so "Growth Engineer" also finds "Senior Growth Engineer" and "Growth Engineer, Lifecycle", but not "Engineer, Growth".
4. **Add the common variants as separate titles.** "Developer Advocate" and "Developer Relations" are different searches. So are "RevOps" and "Revenue Operations".
5. **Keep the list short.** Three to six titles. Every matching posting counts toward the plan.

---

## Starting Points by Product Type

| If the user sells... | Titles that signal the need | What the hire implies |
|---|---|---|
| Developer tools, APIs, SDKs | Head of Developer Relations, Developer Advocate, Developer Experience Engineer | The company is starting to invest in a developer audience and will need docs, community and tooling |
| Product analytics, experimentation | Growth Engineer, Growth Product Manager, Head of Growth | A growth function is being built and will need instrumentation and experiment tooling |
| CRM, sales tooling, data enrichment | RevOps Manager, Revenue Operations Analyst, Sales Operations Manager | The sales process is being formalized, and the stack behind it is about to be reviewed |
| Customer support software | Head of Customer Support, Support Operations Manager | Support volume has outgrown the current setup |
| Security and compliance tooling | Head of Security, GRC Analyst, Compliance Manager | An audit, a certification or an enterprise customer is forcing the issue |
| Data infrastructure | Head of Data, Analytics Engineer, Data Platform Engineer | A data team is forming and will choose a warehouse, pipelines and BI |
| Recruiting and HR software | Head of Talent, People Operations Manager, Technical Recruiter | Headcount growth is planned and the hiring process needs tooling |
| Marketing tooling, content, SEO | Head of Marketing, Content Marketing Manager, Demand Generation Manager | A marketing function is being built or rebuilt |
| Finance and billing software | Head of Finance, Controller, Billing Operations Manager | Finance is moving off spreadsheets, often ahead of a raise or an audit |

These are starting points. Always confirm the list with the user before running the scan.

---

## Narrowing by Industry or Stack

Job data has no industry field. Use `--keywords` to require words in the posting instead:

| Goal | `--keywords` |
|---|---|
| Fintech employers | `fintech OR payments OR banking` |
| Employers that mention a tool | `Salesforce` or `"dbt"` |
| Payments employers, but not crypto | `payments -crypto` |

Keywords match the title, the employer name and the description. All words must match unless you write `OR`. Use `"exact phrase"`, `-exclude` and `prefix*` as needed.

---

## Titles That Rarely Work

| Title | Problem |
|---|---|
| Software Engineer, Account Executive, Customer Success Manager | Nearly every company hires them. No signal, and a large bill. |
| Titles with a level only ("Senior Manager") | Matches thousands of unrelated roles. |
| Internal jargon ("Growth Ninja") | Employers rarely post it. Use the plain title. |
