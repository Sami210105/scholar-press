"""
MinIO (S3-compatible) client for the Research Paper Analyser.

Handles paper PDF storage and retrieval.
"""

import os
import uuid
from typing import Optional, BinaryIO
from dotenv import load_dotenv

load_dotenv()

try:
    import boto3
    from botocore.config import Config
    from botocore.exceptions import ClientError
    MINIO_AVAILABLE = True
except ImportError:
    MINIO_AVAILABLE = False


def get_minio_client():
    """Get a MinIO (S3-compatible) client."""
    if not MINIO_AVAILABLE:
        raise RuntimeError("boto3 not installed. Run: pip install boto3")

    endpoint = os.environ.get("MINIO_ENDPOINT", "localhost:9000")
    access_key = os.environ.get("MINIO_ACCESS_KEY")
    secret_key = os.environ.get("MINIO_SECRET_KEY")
    secure = os.environ.get("MINIO_SECURE", "false").lower() == "true"

    if not access_key or not secret_key:
        raise RuntimeError("Configure MINIO_ACCESS_KEY and MINIO_SECRET_KEY.")

    # Use path-style addressing for MinIO compatibility
    config = Config(s3={"addressing_style": "path"})

    return boto3.client(
        "s3",
        endpoint_url=f"http{'s' if secure else ''}://{endpoint}",
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        config=config,
    )


def ensure_bucket_exists(client, bucket: str):
    """Create bucket if it doesn't exist."""
    try:
        client.head_bucket(Bucket=bucket)
    except ClientError as e:
        if e.response["Error"]["Code"] == "404":
            client.create_bucket(Bucket=bucket)
        else:
            raise


def upload_paper_to_minio(
    session_id: str,
    file_content: bytes | BinaryIO,
    filename: str,
    bucket: Optional[str] = None,
) -> str:
    """
    Upload a paper PDF to MinIO.

    Returns the S3 object key.
    """
    if bucket is None:
        bucket = os.environ.get("MINIO_BUCKET", "papers")

    client = get_minio_client()
    ensure_bucket_exists(client, bucket)

    # Generate object key: session_id/paper_id.pdf
    object_key = f"{session_id}/{filename}"

    client.put_object(
        Bucket=bucket,
        Key=object_key,
        Body=file_content,
        ContentType="application/pdf",
    )

    return object_key


def download_paper_from_minio(
    object_key: str,
    bucket: Optional[str] = None,
) -> bytes:
    """Download a paper PDF from MinIO."""
    if bucket is None:
        bucket = os.environ.get("MINIO_BUCKET", "papers")

    client = get_minio_client()
    response = client.get_object(Bucket=bucket, Key=object_key)
    with response["Body"] as body:
        return body.read()


def list_session_papers(session_id: str, bucket: Optional[str] = None) -> list[str]:
    """List all paper object keys for a session."""
    if bucket is None:
        bucket = os.environ.get("MINIO_BUCKET", "papers")

    client = get_minio_client()
    prefix = f"{session_id}/"

    paginator = client.get_paginator("list_objects_v2")
    papers = []
    try:
        for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
            papers.extend(obj["Key"] for obj in page.get("Contents", []))
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "NoSuchBucket":
            raise

    return papers


def delete_session_papers(session_id: str, bucket: Optional[str] = None):
    """Delete all papers for a session."""
    if bucket is None:
        bucket = os.environ.get("MINIO_BUCKET", "papers")

    client = get_minio_client()
    papers = list_session_papers(session_id, bucket)

    for offset in range(0, len(papers), 1000):
        result = client.delete_objects(
            Bucket=bucket,
            Delete={"Objects": [{"Key": k} for k in papers[offset:offset + 1000]]},
        )
        if result.get("Errors"):
            raise RuntimeError("Object storage could not delete all session papers")


if __name__ == "__main__":
    # Test MinIO connection
    try:
        client = get_minio_client()
        bucket = os.environ.get("MINIO_BUCKET", "papers")
        ensure_bucket_exists(client, bucket)
        print(f"MinIO connected. Bucket '{bucket}' ready.")
    except Exception as e:
        print(f"MinIO connection failed: {e}")