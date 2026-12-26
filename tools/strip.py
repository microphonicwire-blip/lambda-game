import ast
import sys


def strip(src):
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            b = node.body
            if b and isinstance(b[0], ast.Expr) and isinstance(getattr(b[0], 'value', None), ast.Constant) \
                    and isinstance(b[0].value.value, str):
                node.body = b[1:] or [ast.Pass()]
    # numba can't use natively compiled functions, so the kernels go in as text
    for i, node in enumerate(tree.body):
        if isinstance(node, ast.FunctionDef) and node.name == '_build_kernels':
            tree.body[i] = ast.parse(f'_build_kernels = _kernels_from({ast.unparse(node)!r}) if HAVE_NUMBA else None').body[0]
    return ast.unparse(ast.fix_missing_locations(tree)) + '\n'


if __name__ == '__main__':
    with open(sys.argv[1], encoding='utf-8') as f:
        out = strip(f.read())
    with open(sys.argv[2], 'w', encoding='utf-8') as f:
        f.write(out)
