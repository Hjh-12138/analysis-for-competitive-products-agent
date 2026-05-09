# Find Skills

This skill helps you discover and install skills from the open agent skills ecosystem.

## When to Use This Skill

Use this skill when the user:
- Asks "how do I do X" where X might be a common task with an existing skill
- Says "find a skill for X" or "is there a skill for X"
- Asks "can you do X" where X is a specialized capability
- Expresses interest in extending agent capabilities

## What is the Skills CLI?

The Skills CLI (`npx skills`) is the package manager for the open agent skills ecosystem.

**Key commands:**
- `npx skills find [query]` - Search for skills
- `npx skills add <package>` - Install a skill
- `npx skills check` - Check for updates

**Browse skills at:** https://skills.sh/

## How to Help Users Find Skills

### Step 1: Understand What They Need
Identify domain, specific task, and whether a skill likely exists.

### Step 2: Check the Leaderboard First
Check [skills.sh](https://skills.sh/) for popular skills.

### Step 3: Search for Skills
```bash
npx skills find [query]
```

### Step 4: Verify Quality
- Prefer 1K+ installs, be cautious under 100
- Prefer official sources (vercel-labs, anthropics, microsoft)
- Check GitHub stars on source repo

### Step 5: Present Options
Show skill name, description, install count, source, and install command.

### Step 6: Offer to Install
```bash
npx skills add <owner/repo@skill> -g -y
```

## Common Skill Categories

| Category | Example Queries |
|---|---|
| Web Development | react, nextjs, typescript, tailwind |
| Testing | jest, playwright, e2e |
| DevOps | docker, kubernetes, ci-cd |
| Documentation | docs, readme, changelog |
| Code Quality | review, lint, refactor |
| Design | ui, ux, design-system |
| Productivity | workflow, automation, git |

## When No Skills Are Found
1. Acknowledge no skill found
2. Offer direct help
3. Suggest: `npx skills init my-skill`
