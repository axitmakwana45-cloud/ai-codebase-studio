import hashlib
import hmac

def varify_github_signature(
    payload_body: bytes,
    signature_header: str | None,
    secret: str,
) -> bool:
    """
    Verify GitHub's X-Hub-Signature-256 header.

    Args:
        payload_body: Exact raw HTTP request body.
        signature_header: Value of X-Hub-Signature-256.
        secret: Configured GitHub webhook secret.

    Returns:
        True if the signature is valid, otherwise False.
    """

    if not signature_header or not secret:
        return False

    if not signature_header.startswith("sha256="):
        return False

    expected_signature = "sha256=" + hmac.new(
        key=secret.encode("utf-8"),
        msg=payload_body,
        digestmod=hashlib.sha256,
    ).hexdigest()

    return hmac.compare_digest(
        expected_signature,
        signature_header,
    )
     