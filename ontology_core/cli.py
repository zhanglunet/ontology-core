"""The ontology-core command."""
import argparse
import importlib
import json
import os
import sys

from . import CORE
from .lookup import FIND_LIMIT, Catalog, discover

# command -> (module in tools/, what it does)
CHECKS = {
    "validate": ("validate", "检查 ontology/ 目录的格式"),
    "entry": ("entry", "第一道门：起草之前检查来源资料"),
    "cross-examine": ("cross_examine", "第二道门：检查源数据"),
    "accept": ("accept", "第三道门：运行验收问题"),
    "identity": ("identity", "检查身份注册表，查某个名字或账号对应谁"),
}


def positive(text):
    number = int(text)
    if number < 1:
        raise argparse.ArgumentTypeError("要大于 0")
    return number


def build_parser():
    parser = argparse.ArgumentParser(
        prog="ontology-core", description="查本体里的概念，检查本体和数据。查询结果都是 JSON。",
        epilog="退出码：0 查到了或没有拦截项，1 没查到、有多个符合或有拦截项，2 命令或文件有误。")
    parser.add_argument("--version", action="version", version=f"ontology-core {CORE['version']}")
    commands = parser.add_subparsers(dest="command", required=True, metavar="命令")
    where = argparse.ArgumentParser(add_help=False)
    where.add_argument("--ontology", action="append", metavar="目录",
                       help="ontology/ 目录，可重复；不写就从当前目录往上找")
    add = commands.add_parser
    add("list", parents=[where], help="有哪些本体和概念")
    find = add("find", parents=[where], help="不知道概念叫什么时，按词找")
    find.add_argument("words", nargs="+")
    find.add_argument("--limit", type=positive, default=FIND_LIMIT)
    describe = add("describe", parents=[where],
                   help="一个概念的完整定义：属性、关系、存在哪里、谁能看、有哪些能力")
    describe.add_argument("concept", help="业务名称、别名、ActionItem 或 meeting:ActionItem")
    value = add("value", parents=[where], help="一个状态值是什么意思，或旧编码现在对应什么")
    value.add_argument("value")
    value.add_argument("--concept", help="只看这个概念")
    mcp = add("mcp", parents=[where], help="只读的 MCP 服务，给智能体查概念（docs/mcp.md）")
    mcp.add_argument("--http", action="store_true", help="用 HTTP 提供服务，默认用标准输入输出")
    mcp.add_argument("--host", default="127.0.0.1", help="HTTP 监听的地址，默认只有本机能连")
    mcp.add_argument("--port", type=int, default=8000)
    for name, (_, text) in CHECKS.items():
        add(name, help=text, add_help=False)
    return parser


def folders(args, parser):
    if args.ontology is None:
        found = discover()
        return [found] if found else []
    for folder in args.ontology:
        if not os.path.isdir(folder):
            parser.error(f"没有这个目录：{folder}")
    return args.ontology


def run_mcp(args, parser):
    where = [os.path.abspath(f) for f in folders(args, parser)]
    try:
        from .mcp_server import serve  # needs an optional package
    except ImportError as e:
        parser.error(f"缺少 {e.name}。需要 Python 3.11 以上，并安装 ontology-core[mcp]，见 docs/mcp.md")
    # stdout belongs to the protocol.
    for problem in Catalog(where).problems:
        print(f"WARN {problem}", file=sys.stderr)
    if args.http:
        serve(where).run("streamable-http", host=args.host, port=args.port, stateless_http=True)
    else:
        serve(where).run()
    return 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] in CHECKS:
        name = f"ontology-core {argv[0]}"
        sys.argv[0] = name  # argparse takes the name in its help from here
        return importlib.import_module(CHECKS[argv[0]][0]).main([name, *argv[1:]])
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "mcp":
        return run_mcp(args, parser)
    catalog = Catalog(folders(args, parser))
    if args.command == "list":
        result = catalog.overview()
    elif args.command == "find":
        result = catalog.find(" ".join(args.words), args.limit)
    elif args.command == "describe":
        result = catalog.describe(args.concept)
    else:
        result = catalog.value(args.value, args.concept)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "found" else 1
