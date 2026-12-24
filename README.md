# my-pc-agent

Antigravity plugin that lets an AI agent see and control your PC, then check its work.

**Warning:** the agent gets almost full control. Keep approval prompts on, use an
account without sensitive data, and remember screenshots go to the AI model.
To stop it, push the mouse into a screen corner and press stop in the agent.

## Needs
- [uv](https://docs.astral.sh/uv/getting-started/installation/) and Git
- macOS: Accessibility and Screen Recording permission for your agent app
- Linux: X11 (not Wayland), and `sudo apt install python3-tk python3-dev scrot`

## Install
    agy plugin install https://github.com/YOUR_USERNAME/my-pc-agent

Restart Antigravity.

## Test
"Use my-pc-agent. Open the calculator, calculate 17 x 23 and check the answer."

Actions are logged in `my-pc-agent.log` in your home folder.
Only English text typing is supported.
