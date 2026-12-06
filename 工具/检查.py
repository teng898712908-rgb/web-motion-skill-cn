#!/usr/bin/env python3
"""检查离线 HTML 动效及其相邻的本地 CSS、JS，无需第三方库。"""
import argparse
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sys
from urllib.parse import unquote, urlsplit

MAX_FILE = 512_000
MAX_TOTAL = 2_900_000
ALLOWED = {"transform", "opacity"}
REMOTE = re.compile(
    r"(?:[a-z][a-z0-9+.-]*://|(?:^|[\s\"'(`=])//)[^\s\"'`<>)]+", re.I
)
CSS_REF = re.compile(r"""url\(\s*['"]?([^')"\s]+)|@import\s+['"]([^'"]+)""", re.I)
CSS_COMMENTS = re.compile(r"/\*.*?\*/", re.S)
CSS_TOKENS = re.compile(r"""(?:'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*")|[{};]""", re.S)
DECLARATION = re.compile(r"^([\w-]+)\s*:\s*(.*)$", re.S)
JS_MOTION = re.compile(r"\.animate\s*\(|\bnew\s+(?:KeyframeEffect|Animation)\s*\(")
STYLE_WRITE = re.compile(r"\.style\.([\w-]+)\s*(?:=(?!=)|\+=|-=)")
JS_SET = re.compile(r"""\.style\.setProperty\(\s*(['"])([^'"]+)\1""")
FETCH_REF = re.compile(r"""\b(?:fetch|import|Worker|WebSocket|EventSource)\s*\(\s*['"]([^'"]+)""")
ASSET_ATTRS = {"src", "href", "poster", "action", "formaction", "data", "xlink:href"}


class Page(HTMLParser):
    def __init__(self, content):
        super().__init__(convert_charrefs=True)
        self.refs = []
        self.css = []
        self.js = []
        self.ids = set()
        self.capture = None
        self.feed(content)

    def handle_starttag(self, tag, attrs):
        if tag in {"style", "script"}:
            self.capture = tag
        for key, value in attrs:
            if value is None:
                continue
            if key in ASSET_ATTRS:
                self.refs.append(value)
            elif key == "srcset":
                self.refs.extend(option.strip().split()[0] for option in value.split(",") if option.strip())
            elif key == "style":
                self.css.append("inline {" + value + "}")
            elif key == "id":
                self.ids.add(value)
            elif key.startswith("on"):
                self.js.append(value)

    def handle_endtag(self, tag):
        if self.capture == tag:
            self.capture = None

    def handle_data(self, data):
        if self.capture == "style":
            self.css.append(data)
        elif self.capture == "script":
            self.js.append(data)


def is_remote(ref):
    parsed = urlsplit(ref.strip())
    return bool(parsed.netloc or parsed.scheme not in {"", "data"})


def local_reference(ref, file):
    raw_path = unquote(urlsplit(ref.strip()).path)
    return (file.parent / raw_path).resolve() if raw_path else file


def css_declarations(css):
    """读取声明及外层规则，保留字符串里的分隔符。"""
    stack = []
    start = 0
    css = CSS_COMMENTS.sub("", css)
    for token in CSS_TOKENS.finditer(css):
        char = token.group()
        if len(char) != 1:
            continue
        segment = css[start:token.start()].strip()
        start = token.end()
        if char == "{":
            stack.append(segment)
        else:
            decl = DECLARATION.fullmatch(segment)
            if decl:
                yield tuple(stack), decl[1].lower(), decl[2].strip()
            if char == "}" and stack:
                stack.pop()


def transition_tokens(value):
    """去掉缓动函数与时间，从 transition 简写取出属性名。"""
    return re.sub(r"[\w-]+\([^()]*\)", "", value.lower()).split(",")


def motion_findings(css):
    illegal = set()
    used, disabled = set(), set()
    for contexts, prop, value in css_declarations(css):
        raw = re.sub(r"\s*!important\s*$", "", value, flags=re.I)
        keyframes = any(re.match(r"@(?:-webkit-)?keyframes\b", context, re.I) for context in contexts)
        reduce = any(re.match(r"@media\s*\(\s*prefers-reduced-motion\s*:\s*reduce\s*\)\s*$", context, re.I)
                     for context in contexts)
        if keyframes and prop not in ALLOWED:
            illegal.add("关键帧 " + prop)
        prop = prop.removeprefix("-webkit-")
        kind = prop.split("-")[0]
        if kind in {"animation", "transition"} and prop in {kind, kind + "-name", "transition-property"}:
            if raw.lower() == "none":
                if reduce:
                    disabled.add(kind)
            else:
                used.add(kind)
        if prop not in {"transition", "transition-property"} or raw.lower() == "none":
            continue
        for item in transition_tokens(raw):
            tokens = [
                part for part in item.split()
                if not re.fullmatch(r"[-+.\d]+m?s", part) and part not in {
                    "ease", "linear", "ease-in", "ease-out", "ease-in-out", "step-start",
                    "step-end", "normal", "allow-discrete"
                }
            ]
            if len(tokens) != 1 or tokens[0].removeprefix("-webkit-") not in ALLOWED:
                illegal.add("过渡 " + (" ".join(tokens) or "all／无法解析"))
    return illegal, used, disabled


def check_page(path, boundary):
    issues = set()
    sizes = {}
    externals = set()
    motion = set()
    used, disabled = set(), set()
    pending = [path]
    while pending:
        file = pending.pop()
        name = str(file.relative_to(boundary))
        if name in sizes:
            continue
        data = file.read_bytes()
        sizes[name] = len(data)
        if len(data) > MAX_FILE:
            issues.add(f"单文件超过 {MAX_FILE} 字节：{name}")
        if file.suffix.lower() not in {".html", ".htm", ".css", ".js", ".mjs"}:
            issues.add("不属于纯 HTML/CSS/JS 组件资源：" + name)
            continue
        content = data.decode("utf-8")
        css, js, refs = [], [], []
        if file.suffix.lower() in {".html", ".htm"}:
            page = Page(content)
            css, js, refs = page.css, page.js, page.refs
        elif file.suffix.lower() == ".css":
            css.append(content)
        else:
            js.append(content)

        for code in css:
            illegal, active, stopped = motion_findings(code)
            motion.update(illegal)
            used.update(active)
            disabled.update(stopped)
            refs.extend(match[0] or match[1] for match in CSS_REF.findall(CSS_COMMENTS.sub("", code)))
        for code in js:
            if JS_MOTION.search(code):
                motion.add("JavaScript Web Animations API 需要人工复核")
            motion.update("JavaScript 样式写入 " + prop for prop in STYLE_WRITE.findall(code) if prop not in ALLOWED)
            motion.update("JavaScript 动态样式 " + prop for _, prop in JS_SET.findall(code)
                          if prop not in ALLOWED | {"--wm-value"})
            refs.extend(FETCH_REF.findall(code))
        externals.update(match[0:].strip().lstrip("\"'`(=") for match in REMOTE.findall(content))
        for ref in refs:
            if is_remote(ref):
                externals.add(ref)
                continue
            if ref.startswith("data:"):
                issues.add("内嵌资源需要人工复核：" + name)
                continue
            asset = local_reference(ref, file)
            if not asset.is_relative_to(boundary) or not asset.is_file():
                issues.add(f"本地资源无法读取：{name} → {ref}")
                continue
            if asset != file:
                pending.append(asset)
    if not used:
        issues.add("未识别到 CSS 动画或过渡")
    for kind in used - disabled:
        issues.add(f"缺少减少动态规则：{kind}: none")
    issues.update(motion)
    if externals:
        issues.add("含外链")
    return {
        "文件": path.name,
        "减少动态": bool(used) and used <= disabled,
        "仅过渡和动画 transform/opacity": not motion,
        "外链": sorted(externals),
        "文件体积明细": dict(sorted(sizes.items())),
        "问题": sorted(issues),
    }


def run(source):
    source = source.resolve()
    if not source.exists():
        raise ValueError(f"路径不存在：{source}")
    files = sorted(source.rglob("*.html")) if source.is_dir() else [source]
    if not files:
        raise ValueError("未找到 HTML 文件")
    boundary = source if source.is_dir() else source.parent
    if any(not file.resolve().is_relative_to(boundary) for file in files):
        raise ValueError("HTML 文件越出检查目录")
    rows = [check_page(file.resolve(), boundary) for file in files]
    sizes = {name: size for row in rows for name, size in row["文件体积明细"].items()}
    total = sum(sizes.values())
    return {
        "动效数": len(rows),
        "通过数": sum(not row["问题"] for row in rows),
        "资源总字节": total,
        "总量上限": MAX_TOTAL,
        "通过": total <= MAX_TOTAL and all(not row["问题"] for row in rows),
        "动效": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("路径", type=Path, nargs="?", default=Path(__file__).resolve().parents[1] / "动效")
    parser.add_argument("--json", type=Path, metavar="输出路径")
    args = parser.parse_args()
    try:
        report = run(vars(args)["路径"])
        if args.json:
            args.json.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except (OSError, UnicodeError, ValueError) as exc:
        print(f"检查失败：{exc}", file=sys.stderr)
        return 2
    for row in report["动效"]:
        details = "；".join(row["问题"]) or "通过"
        print(f'{row["文件"]} · {sum(row["文件体积明细"].values())} 字节 · {details}')
    print(f'{report["通过数"]}/{report["动效数"]} 款通过，资源合计 {report["资源总字节"]} 字节。')
    if report["资源总字节"] > MAX_TOTAL:
        print(f"资源总量超过 {MAX_TOTAL} 字节。")
    return 0 if report["通过"] else 1


if __name__ == "__main__":
    sys.exit(main())
