
from app.services.github.pr_diff import parse_patch


def test_parse_added_and_removed_lines():
    patch = """@@ -10,2 +10,3 @@
 def login():
-    return False
+    validate_user()
+    return True
"""

    result = parse_patch(patch)

    assert result["patch_available"] is True
    assert result["added_line_count"] == 2
    assert result["removed_line_count"] == 1
    assert len(result["hunks"]) == 1


def test_parse_multiple_hunks():
    patch = """@@ -1,2 +1,2 @@
 old_context
-old_value
+new_value
@@ -20,1 +20,2 @@
+another_line
 existing_line
"""

    result = parse_patch(patch)

    assert len(result["hunks"]) == 2
    assert result["added_line_count"] == 2
    assert result["removed_line_count"] == 1


def test_parse_zero_line_hunk():
    patch = """@@ -10,0 +11,2 @@
+first_line
+second_line
"""

    result = parse_patch(patch)

    assert result["hunks"][0]["old_lines"] == 0
    assert result["hunks"][0]["new_lines"] == 2
    assert result["added_line_count"] == 2
    assert result["removed_line_count"] == 0


def test_missing_patch():
    result = parse_patch(None)

    assert result["patch_available"] is False
    assert result["hunks"] == []
    assert result["added_lines"] == []
    assert result["removed_lines"] == []


def test_empty_patch():
    result = parse_patch("")

    assert result["patch_available"] is False
    assert result["added_line_count"] == 0
    assert result["removed_line_count"] == 0
