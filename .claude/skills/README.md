# Vendored Claude Code skills

Third-party animation skills, copied as-is (MIT) so every Claude Code session on this repo loads them.
Repo docs, git history and showcase media were left out.

| Skills | Source | Commit |
|---|---|---|
| 60fps-animation, accessible-animation, ascii-animation, glassmorphism, gsap-web, lottie-animation, micro-interaction, page-transition-animation, svg-animation | https://github.com/iart-ai/web-animation-skills (`skills/*`; the shared root `scripts/` is copied into each skill's `scripts/`) | 4aeef54 |
| motion-dev-animations | https://github.com/199-biotechnologies/motion-dev-animations-skill | 3feedfb |

To update: re-clone the source, read the diff, and copy the skill folders over these.
Project rules in `CLAUDE.md` (dark monochrome UI, `prefers-reduced-motion`, no raw HTML, CSP) still apply
to anything these skills generate; e.g. the CSP blocks CDN scripts, so add libraries via npm.
