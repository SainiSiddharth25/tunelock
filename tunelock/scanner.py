"""Conservative, read-only discovery of numeric tuning candidates in Python source.

Finding a constant is NOT proof it is safe to parameterise. Human review required.
"""
import ast
from pathlib import Path
import re

HINT = re.compile(r"(limit|threshold|timeout|retry|batch|ttl|size|top_k|debounce|cache|candidate|workers|interval)", re.I)

def scan(path):
    path=Path(path).resolve()
    if not path.is_file() or path.suffix != ".py":
        raise ValueError("Expected an existing Python source file")
    tree=ast.parse(path.read_text(encoding="utf-8"),filename=str(path))
    hits=[]
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign,ast.AnnAssign)):
            names=[]
            targets = node.targets if isinstance(node,ast.Assign) else [node.target]
            for t in targets:
                if isinstance(t,ast.Name): names.append(t.id)
            val=node.value
            if isinstance(val,ast.Constant) and type(val.value) in (int,float):
                for name in names:
                    if HINT.search(name):
                        hits.append({"line":node.lineno,"name":name,"value":val.value,"risk":"requires review"})
    return {"file":str(path),"candidates":sorted(hits,key=lambda x:x["line"])}
