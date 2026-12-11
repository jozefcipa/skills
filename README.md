# skills

My personally crafted skills for AI coding agents. They work with Claude Code, Codex, Cursor and any other agent supported by the [`skills`](https://github.com/vercel-labs/skills) CLI.

## Skills

- [`3d-enclosure`](skills/3d-enclosure) - Design 3D-printable enclosures for electronics with manifold-3d: interactive preview, simulated assembly with collision checks, print-ready STLs
- [`product-studio`](skills/product-studio) - Turn a photo of your product into studio shots and animations: cutout, relighting, backdrop, glowing LEDs, real 3D movement (macOS only)

## Usage

Requires Node.js 22.20 or later. Some skills need more, see their readme.

```bash
# Pick skills and agents interactively
npx skills add jozefcipa/skills

# See what is available without installing
npx skills add jozefcipa/skills --list

# Install one skill for one agent, available in all projects (-g)
npx skills add jozefcipa/skills --skill <name> -a claude-code -g
```

Skills are installed into the current project unless you pass `-g`.

```bash
npx skills list             # list installed skills
npx skills update [name]    # update to the latest version
npx skills remove [name]    # uninstall
```

## Adding a skill

Each skill is a folder in `skills/` with a `SKILL.md` file.

```bash
mkdir -p skills && cd skills
npx skills init <name>
```

1. Fill in `name` and `description` in the frontmatter. The description tells the agent when to use the skill.
2. Try it locally from another project: `npx skills add /path/to/this/repo --skill <name>`
3. Add it to the list above.

## License

[MIT](LICENSE)
