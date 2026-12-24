
from app.services.code_intelligence.parser_registry import parse_file

samples = {
    "src/users.js": """
import { readFile } from "node:fs";

function greet(name) {
    return name;
}

class UserService {
    getUser(id) {
        return id;
    }
}
""",
    "src/greet.ts": """
export function greet(name: string): string {
    return name;
}
""",
    "src/user.ts": """
export interface User {
    id: number;
    name: string;
}
""",
}

for path, source in samples.items():
    result = parse_file(source, path)

    print(f"\n--- {path} ---")
    print("Detected language:", result.language)
    print("Supported:", result.supported)
    print("Parse error:", result.error)

    if result.result is None:
        continue

    print("Parsed language:", result.result.language)
    print("Syntax errors:", result.result.error_count)

    stack = [result.result.root_node]

    while stack:
        node = stack.pop()
        print(
            "  " * min(node.start_point.row, 10),
            node.type,
            repr(
                result.result.source_bytes[
                    node.start_byte:node.end_byte
                ].decode("utf-8", errors="replace")[:70]
            ),
        )
        stack.extend(reversed(node.named_children))
