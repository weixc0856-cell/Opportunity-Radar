"""Token-efficiency guard hooks (see CLAUDE.md「Token 节约约定」).

pre  : PreToolUse/Bash — deny leading grep/sed/cat/head/tail/find; use Read/Grep/Glob.
post : PostToolUse — after 150 tool calls (then every 50), remind to wrap up the session.
"""
import json
import re
import sys

BLOCKED = {"grep", "egrep", "fgrep", "rg", "sed", "cat", "head", "tail", "find"}


def first_tokens(command):
    # strip env assignments and `cd ... &&` prefixes; yield first word of each segment
    for seg in re.split(r"&&|\|\||;|\n", command):
        words = seg.strip().split()
        while words and ("=" in words[0].split("/")[0] or words[0] in ("cd", "MSYS_NO_PATHCONV=1")):
            if words[0] == "cd":
                words = words[2:] if len(words) > 2 else []
            else:
                words = words[1:]
        if words:
            yield words[0]


def pre(inp):
    cmd = (inp.get("tool_input") or {}).get("command", "")
    for tok in first_tokens(cmd):
        if tok in BLOCKED:
            print(json.dumps({
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": (
                        f"Token 节约约定：`{tok}` 读文件/搜索请改用 Read/Grep/Glob 专用工具"
                        "（CLAUDE.md）。管道内过滤（如 pytest | tail）不受限；"
                        "若专用工具确实不适用，用 python 脚本完成。"
                    ),
                }
            }))
            return
    print("{}")


def post(inp):
    path = inp.get("transcript_path")
    if not path:
        return
    n = 0
    try:
        with open(path, encoding="utf-8", errors="ignore") as f:
            for line in f:
                n += line.count('"type":"tool_use"') + line.count('"type": "tool_use"')
    except OSError:
        return
    if n >= 150 and (n - 150) % 50 < 3:
        print(json.dumps({
            "hookSpecificOutput": {
                "hookEventName": "PostToolUse",
                "additionalContext": (
                    f"[token-guard] 本会话已约 {n} 次工具调用。按 CLAUDE.md Token 节约约定："
                    "若当前任务已到自然节点，总结收尾并建议用户开新会话继续下一任务。"
                ),
            }
        }))


if __name__ == "__main__":
    try:
        data = json.load(sys.stdin)
    except Exception:
        sys.exit(0)
    if len(sys.argv) > 1 and sys.argv[1] == "pre":
        pre(data)
    else:
        post(data)