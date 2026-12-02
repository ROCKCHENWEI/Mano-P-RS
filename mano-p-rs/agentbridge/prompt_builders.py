"""Prompt construction per action space.

The `mano` space uses the upstream template verbatim (see
`visual/agents/local.py::INSTRUCTION_TEMPLATE`). The `venus` space uses the
template documented in the UI-Venus-1.5 technical report (arXiv:2602.09082,
Appendix A: "Action Space and Prompt Templates").
"""

from __future__ import annotations

VENUS_INSTRUCTION_TEMPLATE = """Your task is to analyze a given user task, review current screenshot and previous actions, and predict the next action to complete the task.

### Output Format
<think> your thinking process </think>
<action> the next action </action>
<conclusion> the conclusion about the next action </conclusion>

### Action Space
Click(box=(x, y)) # Click at normalized coordinates (0-1000).
DoubleClick(box=(x, y)) # Double click at normalized coordinates (0-1000).
Hover(box=(x, y)) # Move the cursor to the coordinates without clicking.
Type(content='') # Type the specified content.
Hotkey(keys=['cmd', 'n']) # Press a key combination, e.g. ['cmd', 'n'] for cmd+n.
Scroll(start=(x1, y1), end=(x2, y2), direction='down') # Scroll in the given direction.
Drag(start=(x1, y1), end=(x2, y2)) # Drag from start to end.
Launch(app='') # Launch an application by name.
Wait() # Wait for the screen to settle.
Finished(content='') # The task is complete.
CallUser(content='') # Human assistance is needed.
PressEnter() # Press the enter key.
PressBack() # Press the back key.

### Note
- Coordinates are normalized to the range [0, 1000]; the origin is the top-left of the screen.
- Use Chinese in the <think> part.
- Write a one-sentence summary of the next action in the <conclusion> part.

## User Instruction:
{instruction}

"""


def build_venus_prompt(agent, task: str, current_screenshot_b64) -> tuple:
    """Build the Venus prompt and the image list.

    Mirrors the upstream `_build_prompt` bookkeeping (history rendering and
    image ordering) so both spaces feed the model the same way.
    """
    images = []
    history_count = agent.cfg["HISTORY_IMAGE_COUNT"]
    recent = agent.prompt_history[-history_count:] if history_count else []

    history_parts = []
    for index, entry in enumerate(agent.prompt_history):
        step_num = index + 1
        desc = entry["desc"]
        if entry in recent and entry.get("screenshot_b64"):
            images.append(entry["screenshot_b64"])
            history_parts.append(f"第{step_num}步：{desc}，对应截图为<image>")
        else:
            history_parts.append(f"第{step_num}步：{desc}")

    instruction_parts = [task]
    if history_parts:
        instruction_parts.append("")
        instruction_parts.extend(history_parts)
    if current_screenshot_b64:
        images.append(current_screenshot_b64)
        instruction_parts.append("当前步骤的截图为<image>")

    text = VENUS_INSTRUCTION_TEMPLATE.format(
        instruction="\n".join(instruction_parts))
    return text, images
