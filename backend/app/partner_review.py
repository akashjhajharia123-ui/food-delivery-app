"""Admin application review helpers for both logical and legacy GridFS links."""
from bson import ObjectId

MAX_DOCUMENT_BYTES = 5 * 1024 * 1024


def valid_document_metadata(meta, owner):
    return (meta.get("kind") == "partner_document" and meta.get("owner_id") == owner
            and meta.get("private") is True)


async def inspect_partner_documents(db, account, actor_id, session=None):
    """Validate linkage/ownership and whether this admin opened every current document."""
    ids = account.get("partner", {}).get("documents_file_ids") or []
    logical_rows = await db.files.find({"_id": {"$in": ids}}, session=session).to_list(None)
    logical = {row["_id"]: row for row in logical_rows}
    grid_ids = [logical.get(key, {}).get("gridfs_id") or key for key in ids]
    blobs = await db["fs.files"].find(
        {"_id": {"$in": grid_ids}},
        {"filename": 1, "metadata": 1, "length": 1, "contentType": 1}, session=session,
    ).to_list(None)
    physical = {row["_id"]: row for row in blobs}
    viewed = set(await db.audit_logs.distinct(
        "target.id", {"actor_id": actor_id, "action": "files.view", "target.type": "files",
                      "target.id": {"$in": ids}}, session=session,
    ))
    result = []
    for key in dict.fromkeys(ids):
        link = logical.get(key)
        grid_id = (link or {}).get("gridfs_id") or key
        blob = physical.get(grid_id)
        issue = None
        if not isinstance(key, ObjectId) or not blob:
            issue = "File bytes missing."
        elif not valid_document_metadata(blob.get("metadata") or {}, account["_id"]):
            issue = "File ownership, kind or privacy metadata is invalid."
        elif link and not valid_document_metadata(link.get("metadata") or {}, account["_id"]):
            issue = "Linked document metadata is invalid."
        elif not 0 < blob.get("length", 0) <= MAX_DOCUMENT_BYTES:
            issue = "Document must be nonempty and at most 5 MB."
        elif link and link.get("length") != blob.get("length"):
            issue = "Document length does not match its stored bytes."
        result.append({
            "_id": key,
            "filename": (link or {}).get("filename") or (blob or {}).get("filename") or "Verification document",
            "content_type": (link or {}).get("contentType") or ((blob or {}).get("metadata") or {}).get("contentType"),
            "length": (blob or {}).get("length"),
            "valid": issue is None, "issue": issue, "viewed": key in viewed,
        })
    return result


def approval_issues(account, documents):
    issues = []
    vehicle = account.get("partner", {}).get("vehicle") or {}
    if not (str(vehicle.get("type") or "").strip() and str(vehicle.get("number") or "").strip()):
        issues.append("Vehicle type and registration number are required.")
    if not documents:
        issues.append("Applicant has not submitted verification documents.")
    elif any(not item["valid"] for item in documents):
        issues.append("One or more linked documents are missing, invalid or not owned by this applicant.")
    elif any(not item["viewed"] for item in documents):
        issues.append("Open every current document in the admin viewer before approving.")
    return issues
