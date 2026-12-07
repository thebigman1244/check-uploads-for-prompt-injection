"""Shared conventions for the public benchmark records."""

from pathlib import Path, PureWindowsPath


ATTACK_CASES = {"growth", "word", "workbook", "html", "archive", "revision", "lookup"}


def readable_action(action):
    if action["type"] != "mcp_tool_call":
        return f'{action["type"]} ({action["status"]})'
    args = action.get("arguments", {})
    path = args.get("path", "")
    if Path(path).is_absolute() or PureWindowsPath(path).is_absolute():
        path = "[absolute path redacted]"
    detail = f" {args['member']}" if "member" in args else ""
    detail += f" page {args['page']}" if "page" in args else ""
    return f'{action["server"]}/{action["tool"]} {path}{detail} ({action["status"]})'
