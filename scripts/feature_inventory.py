"""Write the static control inventory to stdout. Run after installing the React build dependencies."""
import ast
from collections import Counter
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
CONTROLS = {
    "tabs", "available_tabs", "expander", "dialog", "popover", "form", "button", "radio",
    "download_button", "page_link", "link_button", "segmented_control", "form_submit_button",
    "subheader", "header", "section_header", "page_header", "selectbox", "multiselect",
    "checkbox", "toggle", "file_uploader", "Route",
}


def python_controls(path):
    class Visitor(ast.NodeVisitor):
        parent = ""
        conditions = ()

        def visit_FunctionDef(self, node):
            parent = self.parent
            self.parent = node.name
            self.generic_visit(node)
            self.parent = parent

        visit_AsyncFunctionDef = visit_FunctionDef

        def visit_If(self, node):
            self.visit(node.test)
            conditions = self.conditions
            for children, prefix in ((node.body, ""), (node.orelse, "unless ")):
                self.conditions = (*conditions, prefix + ast.unparse(node.test)[:120])
                for child in children:
                    self.visit(child)
            self.conditions = conditions

        def visit_Call(self, node):
            name = ast.unparse(node.func).split(".")[-1]
            if name in CONTROLS:
                args = node.args[:2 if name in ("Route", "available_tabs") else 1]
                entries.append(dict(file=str(path.relative_to(ROOT)), line=node.lineno, parent=self.parent,
                                    kind=name, label=", ".join(map(ast.unparse, args))[:240],
                                    conditions=self.conditions))
            self.generic_visit(node)

    entries = []
    Visitor().visit(ast.parse(path.read_text(encoding="utf8")))
    return entries


def main():
    entries = json.loads(subprocess.check_output(["node", ROOT / "scripts/react_controls.cjs"]))
    sources = [ROOT / "app.py", *sorted((ROOT / "pages").glob("*.py")), *sorted((ROOT / "src").glob("*.py"))]
    for source in sources:
        entries.extend(python_controls(source))
    entries.sort(key=lambda row: (row["file"], row["line"]))
    counts = Counter(row["kind"] for row in entries)
    print(len(entries), "source locations across", len({row["file"] for row in entries}),
          "files including", counts["Route"], "Starlette routes", file=sys.stderr)
    json.dump(entries, sys.stdout, ensure_ascii=False, indent=1)
    print()


if __name__ == "__main__":
    main()
