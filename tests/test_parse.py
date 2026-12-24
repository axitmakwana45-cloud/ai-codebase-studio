
from app.services.github.pr_diff import parse_patch

patch = """@@ -10,2 +10,3 @@
 def login():
-    return False
+    validate_user()
+    return True
"""

result = parse_patch(patch)

print(result)

assert result["patch_available"] is True
assert result["added_line_count"] == 2
assert result["removed_line_count"] == 1
assert len(result["hunks"]) == 1

print("All basic parser checks passed.")
