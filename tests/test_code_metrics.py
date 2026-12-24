
from app.services.code_intelligence.metrics import calculate_file_metrics
from app.services.code_intelligence.parser_registry import parse_file
from app.services.code_intelligence.symbol_extractor import extract_symbols


def get_metrics(source: str, path: str):
    parsed = parse_file(source, path)
    assert parsed.result is not None

    extraction = extract_symbols(parsed.result, path)

    return calculate_file_metrics(
        parsed.result,
        extraction,
        path,
    )


def test_python_file_metrics():
    source = """# module comment

def greet(name):
    return name

class User:
    pass
"""

    metrics = get_metrics(source, "app.py")

    assert metrics.language == "python"
    assert metrics.total_lines == 7
    assert metrics.blank_lines == 2
    assert metrics.comment_lines == 1
    assert metrics.function_count == 1
    assert metrics.class_count == 1
    assert metrics.max_cyclomatic_complexity == 1


def test_javascript_function_metrics():
    source = """function greet(name) {
    return name;
}
"""

    metrics = get_metrics(source, "src/app.js")

    assert metrics.language == "javascript"
    assert metrics.function_count == 1
    assert metrics.functions[0].name == "greet"
    assert metrics.functions[0].lines_of_code == 3


def test_empty_file_metrics():
    metrics = get_metrics("", "empty.py")

    assert metrics.total_lines == 0
    assert metrics.function_count == 0
    assert metrics.class_count == 0
    assert metrics.average_cyclomatic_complexity == 0.0


def test_typescript_interface_count():
    source = """interface User {
    id: number;
}
"""

    metrics = get_metrics(source, "src/user.ts")

    assert metrics.language == "typescript"
    assert metrics.class_count == 1

def test_cyclomatic_complexity_for_python_branching():
    source = """def choose(value):
    if value > 10:
        return "large"
    else:
        return "small"
"""

    metrics = get_metrics(source, "choose.py")

    function = metrics.functions[0]
    assert function.cyclomatic_complexity == 2
    assert function.max_nesting_depth >= 1


def test_cyclomatic_complexity_for_python_logical_operator():
    source = """def allowed(a, b):
    if a and b:
        return True
    return False
"""

    metrics = get_metrics(source, "logic.py")

    function = metrics.functions[0]
    assert function.cyclomatic_complexity == 3


def test_javascript_branching_complexity():
    source = """function choose(value) {
    if (value > 10) {
        return "large";
    }
    return "small";
}
"""

    metrics = get_metrics(source, "choose.js")

    function = metrics.functions[0]
    assert function.cyclomatic_complexity == 2
    assert function.max_nesting_depth >= 1


def test_simple_function_complexity_is_one():
    source = """def greet(name):
    return name
"""

    metrics = get_metrics(source, "greet.py")

    assert metrics.functions[0].cyclomatic_complexity == 1
    assert metrics.functions[0].max_nesting_depth == 0


def test_nested_function_does_not_inflate_parent_complexity():
    source = """def outer(value):
    if value:
        def inner(flag):
            if flag:
                return 1
        return inner(value)
    return 0
"""

    metrics = get_metrics(source, "nested.py")

    outer = next(f for f in metrics.functions if f.name == "outer")
    inner = next(f for f in metrics.functions if f.name == "inner")

    assert outer.cyclomatic_complexity == 2
    assert inner.cyclomatic_complexity == 2


def test_elif_increases_complexity():
    source = """def classify(value):
    if value < 0:
        return "negative"
    elif value == 0:
        return "zero"
    else:
        return "positive"
"""

    metrics = get_metrics(source, "classify.py")

    assert metrics.functions[0].cyclomatic_complexity == 3


def test_exception_handler_increases_complexity():
    source = """def parse_value(value):
    try:
        return int(value)
    except ValueError:
        return 0
"""

    metrics = get_metrics(source, "parse_value.py")

    assert metrics.functions[0].cyclomatic_complexity == 2


def test_javascript_class_method_metrics():
    source = """class UserService {
    getUser(id) {
        if (id) {
            return id;
        }
        return null;
    }
}
"""

    metrics = get_metrics(source, "user_service.js")

    method = next(f for f in metrics.functions if f.name == "getUser")

    assert method.cyclomatic_complexity == 2
    assert method.max_nesting_depth >= 1
