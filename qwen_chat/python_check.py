"""Bounded static checks for generated Python. Never import or execute the submitted program."""
import ast
import json
import re
import sys
from collections import defaultdict


def row_shape(expr):
    """Infer only simple literal rows and explicit SQLite SELECT projections."""
    if isinstance(expr, (ast.List, ast.Tuple)) and expr.elts:
        widths = {len(row.elts) if isinstance(row, (ast.List, ast.Tuple))
                  and not any(isinstance(e, ast.Starred) for e in row.elts) else None for row in expr.elts}
        width = widths.pop() if len(widths) == 1 else None
        return (None,) * width if width else None
    if isinstance(expr, ast.ListComp) and isinstance(expr.elt, ast.Tuple):
        if not any(isinstance(e, ast.Starred) for e in expr.elt.elts):
            return tuple(e.id if isinstance(e, ast.Name) else None for e in expr.elt.elts)
    if isinstance(expr, ast.Call) and isinstance(expr.func, ast.Attribute):
        if expr.func.attr == "fetchall":
            expr = expr.func.value
        if (isinstance(expr, ast.Call) and isinstance(expr.func, ast.Attribute)
                and expr.func.attr == "execute" and expr.args and isinstance(expr.args[0], ast.Constant)):
            match = re.match(r"\s*SELECT\s+([\w.,\s]+?)\s+FROM\s", str(expr.args[0].value), re.I)
            if match:
                return tuple(col.strip().split()[-1].split(".")[-1] for col in match[1].split(",") if col.strip())
    return None


def local_nodes(scope):
    pending = list(scope.body)
    while pending:
        node = pending.pop()
        yield node
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            pending.extend(ast.iter_child_nodes(node))


def replace_node(lines, node, text):
    """AST offsets are UTF-8 bytes. Never rewrite a multi-line expression."""
    if node.lineno == node.end_lineno:
        raw = lines[node.lineno - 1].encode()
        return (raw[:node.col_offset] + text.encode() + raw[node.end_col_offset:]).decode()


def bound_before(scope, call, param, params):
    """Follow only the statement path reaching the call, never a sibling branch."""
    bound = param in params
    parents = {child: node for node in ast.walk(scope) for child in ast.iter_child_nodes(node)}
    path = []
    while call is not scope:
        path.append((parents[call], call))
        call = parents[call]
    for node, child in reversed(path):
        if isinstance(node, (ast.With, ast.AsyncWith)) and child in node.body:
            if any(isinstance(item.optional_vars, ast.Name) and item.optional_vars.id == param
                   for item in node.items):
                bound = True
        if not isinstance(child, ast.stmt):
            continue
        for _, statements in ast.iter_fields(node):
            if not isinstance(statements, list) or child not in statements:
                continue
            for stmt in statements[:statements.index(child)]:
                if isinstance(stmt, (ast.Assign, ast.AnnAssign)):
                    targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
                    if stmt.value and any(isinstance(t, ast.Name) and t.id == param for t in targets):
                        bound = True
                elif any(isinstance(n, ast.Name) and n.id == param and isinstance(n.ctx, ast.Del)
                         for n in ast.walk(stmt)):
                    bound = False
    return bound


def diagnose(code, fixes=None):
    lines = code.splitlines(keepends=True)
    try:
        tree = ast.parse(code)
        compile(tree, "<answer>", "exec", dont_inherit=True)
    except SyntaxError as exc:
        return {exc.lineno or 1: "Sai cú pháp Python"}
    functions = {f.name: f for f in tree.body if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))
                 and not f.decorator_list}
    issues = {}
    shapes = defaultdict(set)
    loops = []
    for scope in [tree, *functions.values()]:
        nodes = list(local_nodes(scope))
        names = {n.id for n in nodes if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
        params = set()
        if scope is not tree:
            params = {a.arg for a in [*scope.args.posonlyargs, *scope.args.args, *scope.args.kwonlyargs]}
            names.update(params)
        names.update(n.name for n in nodes if isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                     and n is not functions.get(n.name))
        for n in nodes:
            if isinstance(n, ast.Assign):
                for target in n.targets:
                    if isinstance(target, ast.Name):
                        shapes[scope, target.id].add(row_shape(n.value))
            if isinstance(n, (ast.For, ast.comprehension)) and isinstance(n.target, (ast.Tuple, ast.List)):
                loops.append((scope, n))
        for call in nodes:
            if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Name) or call.func.id in names:
                continue
            fn = functions.get(call.func.id)
            if not fn or any(isinstance(a, ast.Starred) for a in call.args) or any(k.arg is None for k in call.keywords):
                continue
            spec = fn.args
            positional = [a.arg for a in spec.posonlyargs + spec.args]
            provided = set(positional[:len(call.args)])
            keywords = {k.arg for k in call.keywords}
            required = set(positional[:len(positional)-len(spec.defaults)])
            required.update(a.arg for a, default in zip(spec.kwonlyargs, spec.kw_defaults) if default is None)
            missing = required - provided - keywords
            if missing:
                issues[call.lineno] = f"{fn.name} thiếu tham số {', '.join(sorted(missing))}"
                # Only fill a single empty call with a same-name, already bound variable.
                if (fixes is not None and len(missing) == 1 and not call.args and not call.keywords
                        and positional and positional[0] in missing and call.lineno == call.end_lineno):
                    param = positional[0]
                    if bound_before(scope, call, param, params):
                        fixes[call.lineno] = replace_node(lines, call, f"{fn.name}({param})")
            elif len(call.args) > len(positional) and not spec.vararg:
                issues[call.lineno] = f"{fn.name} nhận quá nhiều đối số"
            elif not spec.kwarg and keywords - set(positional) - {a.arg for a in spec.kwonlyargs}:
                issues[call.lineno] = f"{fn.name} có tham số không tồn tại"
            for param, value in zip(positional, call.args):
                if isinstance(value, ast.Name):
                    shapes[fn, param].update(shapes.get((scope, value.id)) or {None})
                else:
                    shapes[fn, param].add(row_shape(value))
    for scope, loop in loops:
        if any(isinstance(e, ast.Starred) for e in loop.target.elts):
            continue
        sizes = (shapes[scope, loop.iter.id] if isinstance(loop.iter, ast.Name) else {row_shape(loop.iter)})
        if len(sizes) == 1:
            shape = next(iter(sizes))
            width = len(shape) if shape else 0
            if width and width != len(loop.target.elts):
                issues[loop.target.lineno] = f"Mỗi dòng có {width} trường nhưng giải nén {len(loop.target.elts)}"
                targets = [e.id for e in loop.target.elts if isinstance(e, ast.Name)]
                if (fixes is not None and len(targets) == len(loop.target.elts) and width > len(targets)
                        and all(shape) and len(set(shape)) == width and "_" not in targets
                        and [name for name in shape if name in targets] == targets
                        and not any(isinstance(node, ast.Name) and node.id == "_" for node in local_nodes(scope))):
                    fields = ", ".join(name if name in targets else "_" for name in shape)
                    fixes[loop.target.lineno] = replace_node(lines, loop.target, fields)
    return dict(sorted(issues.items())[:6])


if __name__ == "__main__":
    import resource
    resource.setrlimit(resource.RLIMIT_CPU, (2, 2))
    resource.setrlimit(resource.RLIMIT_AS, (192 << 20, 192 << 20))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    original = sys.stdin.buffer.read().decode("utf8")
    fixes = {}
    issues = diagnose(original, fixes)
    if issues and issues.keys() == fixes.keys() and all(fixes.values()):
        lines = original.splitlines(keepends=True)
        for line, replacement in fixes.items():
            lines[line-1] = replacement
        if diagnose("".join(lines)):
            fixes.clear()
    else:
        fixes.clear()
    print(json.dumps([issues, fixes]))
