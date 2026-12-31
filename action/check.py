"""What action.yml runs: the checks in tools/, reported the way GitHub shows them.

Stdlib only. What blocks becomes an annotation on the pull request; the whole
result, reminders included, goes to the log and the job summary. Exit code 0 = nothing blocks, 1 = something
does, 2 = an input is wrong.
"""
import html
import json
import os
import subprocess
import sys

TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools")
MARKS = {"block": "拦截", "warn": "提醒", "info": "说明"}
SHOWN = 200  # per check, in the summary; the log has all of them
# How validate.py starts a message -> the file to mend.
FILES = [("entity", "model.json"), ("mapping", "mappings.json"), ("capability", "capabilities.json"),
         ("alias", "aliases.json"), ("code table", "aliases.json"), ("probe", "probes.json"),
         ("core_version", "manifest.json"), ("namespace", "manifest.json")]


class InputError(Exception):
    pass


def escape(text, prop=False):
    """For a workflow command: one line, and nothing GitHub would read as another."""
    for char, code in (("%", "%25"), ("\r", "%0D"), ("\n", "%0A"),
                       *(((":", "%3A"), (",", "%2C")) if prop else ())):
        text = text.replace(char, code)
    return text


def run(tool, *args):
    """(exit code, stdout) of one tool. Exit code 2 is a wrong input."""
    done = subprocess.run([sys.executable, os.path.join(TOOLS, tool), *args],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8",
                          env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    if done.returncode not in (0, 1) or not done.stdout.strip():
        raise InputError(f"{tool} 没有运行成功：{done.stderr.strip()[-2000:]}")
    return done.returncode, done.stdout


def file_of(message, folder):
    for name in ("model.json", *(f for _, f in FILES)):
        if name in message:
            return os.path.join(folder, name)
    return next((os.path.join(folder, name) for start, name in FILES if message.startswith(start)),
                None)


def check_definitions(folder):
    code, out = run("validate.py", folder, "--json")
    doc = json.loads(out)
    return code == 0, [("block", e, file_of(e, folder)) for e in doc["errors"]] + [
        ("info", n, None) for n in doc["notes"]]


def check_identity(path):
    code, out = run("identity.py", "check", path)
    kinds = {"ERROR ": "block", "WARN ": "warn"}
    return code == 0, [(kind, line[len(start):], path) for line in out.splitlines()
                       for start, kind in kinds.items() if line.startswith(start)]


def problems_of(findings):
    return [(f["severity"], f"{f['check']}: {f['detail']}", None) for f in findings]


def check_data(data, folder):
    code, out = run("cross_examine.py", data, "--ontology", folder)
    return code == 0, problems_of(json.loads(out)["findings"])


def check_answers(data, folder, reported):
    code, out = run("accept.py", data, "--ontology", folder)
    doc = json.loads(out)
    rows = []
    for probe in doc["probes"]:
        if probe["status"] == "pass":
            rows.append(("info", f"答对：{probe['question']}", None))
            continue
        why = "；".join(probe["problems"])
        if "actual" in probe:
            why += f"；应为 {probe['answer']}，实际 {probe['actual']}"
        verdict = "答错" if probe["status"] == "fail" else "没能运行"
        rows.append(("block", f"{verdict}：{probe['question']}（{why}）",
                     os.path.join(folder, "probes.json")))
    # Both gates load the same tables; say each thing once.
    return code == 0, rows + [r for r in problems_of(doc["findings"]) if r not in reported]


def show(title, passed, rows):
    """Print one check; return its part of the summary."""
    print(f"{'通过' if passed else '没通过'}：{title}")
    rows = sorted(rows, key=lambda r: list(MARKS).index(r[0]))
    for severity, text, path in rows:
        if severity == "block":
            where = f" file={escape(os.path.relpath(path), True)}" if path else ""
            print(f"::error{where}::{escape(text)}")
        else:
            print(f"  {MARKS[severity]}  {' '.join(text.split())}")
    lines = [f"### {'✅' if passed else '❌'} {title}", ""]
    if rows:
        body = [f"{MARKS[s]}  {' '.join(t.split())}" for s, t, _ in rows[:SHOWN]]
        if len(rows) > SHOWN:
            body.append(f"还有 {len(rows) - SHOWN} 条，见运行日志")
        lines += [f"<pre>{html.escape(chr(10).join(body))}</pre>", ""]
    return "\n".join(lines) + "\n"


def write(variable, text):
    path = os.environ.get(variable)
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(text)


def main():
    folder, data, identity = (os.environ.get(f"ONTOLOGY_{name}", "").strip()
                              for name in ("DIR", "DATA", "IDENTITY"))
    write("GITHUB_OUTPUT", f"tools={TOOLS}\n")
    for name, path, exists in (("ontology", folder, os.path.isdir), ("data", data, os.path.isdir),
                               ("identity", identity, os.path.isfile)):
        if (path or name == "ontology") and not exists(path):
            raise InputError(f"{name} 指的 {path!r} 不存在。路径从仓库根目录写起，"
                             "并且要先用 actions/checkout 取出仓库")

    failed = False

    def report(title, passed, rows):
        nonlocal failed
        failed = failed or not passed
        write("GITHUB_STEP_SUMMARY", show(title, passed, rows))

    valid, rows = check_definitions(folder)
    report("本体定义", valid, rows)
    if identity:
        report("身份注册表", *check_identity(identity))
    if data and valid:
        passed, rows = check_data(data, folder)
        report("数据", passed, rows)
        report("验收问题", *check_answers(data, folder, rows))
    elif data:
        report("数据和验收问题", False, [("info", "本体定义没通过，这两项没有运行", None)])
    return 1 if failed else 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    try:
        sys.exit(main())
    except InputError as e:
        print(f"::error::{escape(str(e))}")
        write("GITHUB_STEP_SUMMARY", f"### ❌ 本体检查没有运行\n\n<pre>{html.escape(str(e))}</pre>\n")
        sys.exit(2)
