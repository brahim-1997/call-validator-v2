"""
Amazon S3 Service
=================
All logic for connecting to S3 and listing / downloading call recordings.

Configure your credentials in config.py or via environment variables:
    AWS_ACCESS_KEY_ID
    AWS_SECRET_ACCESS_KEY
    AWS_REGION
    S3_BUCKET_NAME
"""

import os
import re

# ── Optional boto3 import ─────────────────────────────────────────────────────
# We import lazily so the app still runs in DEMO mode without boto3 installed.
try:
    import boto3
    from botocore.exceptions import ClientError, NoCredentialsError
    BOTO3_AVAILABLE = True
except ImportError:
    BOTO3_AVAILABLE = False


# ── Configuration (override via environment variables) ───────────────────────
AWS_ACCESS_KEY_ID     = os.getenv("AWS_ACCESS_KEY_ID",     "YOUR_ACCESS_KEY")
AWS_SECRET_ACCESS_KEY = os.getenv("AWS_SECRET_ACCESS_KEY", "YOUR_SECRET_KEY")
AWS_REGION            = os.getenv("AWS_REGION",            "eu-west-1")
S3_BUCKET_NAME        = os.getenv("S3_BUCKET_NAME",        "your-call-recordings-bucket")


# ── Filename parser ───────────────────────────────────────────────────────────
# Expected format: VENTE123_0612345678.mp3
FILENAME_PATTERN = re.compile(
    r"^(?P<sale_id>[A-Z]+\d+)_(?P<phone>\d{10})\.(?P<ext>mp3|wav|m4a|ogg)$",
    re.IGNORECASE,
)


def parse_filename(filename: str) -> dict | None:
    """
    Parse a recording filename and return its parts, or None if it doesn't match.

    Example:
        parse_filename("VENTE123_0612345678.mp3")
        → {"sale_id": "VENTE123", "phone": "0612345678", "ext": "mp3"}
    """
    basename = os.path.basename(filename)
    m = FILENAME_PATTERN.match(basename)
    if m:
        return m.groupdict()
    return None


def get_s3_client():
    """Return a boto3 S3 client, or None if boto3 is not available."""
    if not BOTO3_AVAILABLE:
        return None
    return boto3.client(
        "s3",
        aws_access_key_id=AWS_ACCESS_KEY_ID,
        aws_secret_access_key=AWS_SECRET_ACCESS_KEY,
        region_name=AWS_REGION,
    )


def list_recordings(prefix: str = "") -> list[dict]:
    """
    List all .mp3/.wav recordings in the configured S3 bucket.

    Returns a list of dicts:
        [{"key": "VENTE123_0612345678.mp3", "size": 4096, "last_modified": ...}, ...]

    Falls back to an empty list with an error message if S3 is unavailable.
    """
    client = get_s3_client()
    if client is None:
        print("[S3] boto3 not installed — returning empty list.")
        return []

    results = []
    try:
        paginator = client.get_paginator("list_objects_v2")
        pages = paginator.paginate(Bucket=S3_BUCKET_NAME, Prefix=prefix)
        for page in pages:
            for obj in page.get("Contents", []):
                key = obj["Key"]
                if key.lower().endswith((".mp3", ".wav", ".m4a", ".ogg")):
                    results.append({
                        "key":           key,
                        "size":          obj["Size"],
                        "last_modified": obj["LastModified"].isoformat(),
                    })
    except (ClientError, NoCredentialsError) as exc:
        print(f"[S3] Error listing objects: {exc}")

    return results


def download_recording(s3_key: str, local_path: str) -> bool:
    """
    Download a single recording from S3 to a local file path.

    Returns True on success, False on failure.
    """
    client = get_s3_client()
    if client is None:
        print("[S3] boto3 not installed — cannot download.")
        return False

    try:
        client.download_file(S3_BUCKET_NAME, s3_key, local_path)
        print(f"[S3] Downloaded '{s3_key}' → '{local_path}'")
        return True
    except (ClientError, NoCredentialsError) as exc:
        print(f"[S3] Download error: {exc}")
        return False


def generate_presigned_url(s3_key: str, expiry_seconds: int = 3600) -> str | None:
    """
    Generate a temporary public URL for a recording so it can be played in the browser.
    """
    client = get_s3_client()
    if client is None:
        return None
    try:
        url = client.generate_presigned_url(
            "get_object",
            Params={"Bucket": S3_BUCKET_NAME, "Key": s3_key},
            ExpiresIn=expiry_seconds,
        )
        return url
    except ClientError as exc:
        print(f"[S3] Presigned URL error: {exc}")
        return None
