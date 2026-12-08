"""Populate OOXML formula results so previews and manual-calculation Excel have opening values."""
import ast
from functools import lru_cache
from io import BytesIO
import math
import operator
import re
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from openpyxl.utils.cell import rows_from_range

REF = r"[A-Z]{1,3}[1-9][0-9]*"
REFERENCE = re.compile(rf"(?:(Inputs|Model)!)?({REF})(?::({REF}))?(?![A-Za-z0-9_])")
NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
       ast.Div: operator.truediv, ast.Pow: operator.pow, ast.Gt: operator.gt,
       ast.GtE: operator.ge, ast.Lt: operator.lt, ast.LtE: operator.le, ast.Eq: operator.eq}


class ExcelError(Exception):
    pass


def workbook_evaluator(wb):
    @lru_cache(maxsize=None)
    def cell(sheet, address):
        c = wb[sheet][address]
        if c.data_type != "f":
            return c.value
        formula = c.value[1:].replace("$", "").replace("^", "**")
        formula = re.sub(r"(?<![<>])=", "==", formula)
        def reference(m):
            tab, start, end = m.groups()
            return f"R({tab or sheet!r},{start!r},{end!r})"
        tree = ast.parse(REFERENCE.sub(reference, formula), mode="eval")
        return evaluate(tree.body)

    def evaluate(node):
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.BinOp):
            return OPS[type(node.op)](evaluate(node.left), evaluate(node.right))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            return (-1 if isinstance(node.op, ast.USub) else 1) * evaluate(node.operand)
        if isinstance(node, ast.Compare):
            left, right = evaluate(node.left), evaluate(node.comparators[0])
            return OPS[type(node.ops[0])](0 if left is None else left, 0 if right is None else right)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            name = node.func.id
            if name == "IF":
                return evaluate(node.args[1] if evaluate(node.args[0]) else node.args[2])
            args = [evaluate(a) for a in node.args]
            if name == "R":
                sheet, start, end = args
                if end is None:
                    return cell(sheet, start)
                return [cell(sheet, addr) for row in rows_from_range(f"{start}:{end}") for addr in row]
            if name == "NA":
                raise ExcelError("#N/A")
            functions = {"MAX": max, "SUM": sum, "AND": lambda *xs: all(xs), "INT": math.floor,
                         "ISNUMBER": lambda x: type(x) in (float, int)}
            if name in functions:
                return functions[name](*args)
        raise ValueError("Unsupported valuation workbook equation")

    return cell


def save_calculated(wb):
    cell = workbook_evaluator(wb)
    wb.calculation.calcMode = "auto"
    wb.calculation.fullCalcOnLoad = True
    source, output = BytesIO(), BytesIO()
    wb.save(source)
    with ZipFile(source) as src, ZipFile(output, "w") as dst:
        for item in src.infolist():
            data = src.read(item)
            match = re.fullmatch(r"xl/worksheets/sheet(\d+)\.xml", item.filename)
            if match and b"<f>" in data:
                sheet = wb.worksheets[int(match[1])-1].title
                root = ET.fromstring(data)
                for c in root.iter(NS+"c"):
                    if c.find(NS+"f") is None:
                        continue
                    try:
                        value = cell(sheet, c.attrib["r"])
                        kind = "str" if isinstance(value, str) else "n"
                    except ExcelError as exc:
                        value, kind = str(exc), "e"
                    except ZeroDivisionError:
                        value, kind = "#DIV/0!", "e"
                    c.set("t", kind)
                    c.find(NS+"v").text = str(value)
                data = ET.tostring(root, encoding="utf-8")
            dst.writestr(item, data)
    return output.getvalue()
