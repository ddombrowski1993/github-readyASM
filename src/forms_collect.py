"""Authenticated assignments and capability-based collection share one response engine."""

from datetime import datetime, timezone, timedelta
from io import BytesIO
import json
import re
import secrets
from zoneinfo import ZoneInfo

from PIL import Image, ImageOps
from sqlalchemy import text
from starlette.responses import Response

from src.forms_access import digest, one, rows, require, uid
from src.forms_engine import public_doc, evaluate
from src.react_api import ApiError
from src.react_turnover import _string


def response_url(origin, token, audience):
    # The non-secret marker lets the browser recognize an incomplete scan.
    # Only the fragment contains the credential. The database decides access.
    marker = "?respond=1" if audience == "anyone" else ""
    return f"{origin}/{marker}#collect={token}"


def qr(origin, token, link):
    url = response_url(origin, token, link["audience"])
    access = "no-sign-in" if link["audience"] == "anyone" else "sign-in-required"
    filename = f"Form-{access}-{link['id'][-6:]}.png"
    from reportlab.graphics.barcode.qrencoder import QRCode, QRErrorCorrectLevel

    code = QRCode(None, QRErrorCorrectLevel.M)
    code.addData(url)
    code.make()
    n = code.getModuleCount()
    image = Image.new("1", (n + 8, n + 8), 1)
    for y in range(n):
        for x in range(n):
            if code.isDark(y, x):
                image.putpixel((x + 4, y + 4), 0)
    b = BytesIO()
    image.resize(((n + 8) * 8,) * 2, Image.Resampling.NEAREST).save(b, "PNG")
    return Response(
        b.getvalue(),
        media_type="image/png",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def issue_link(db, f, d, external, origin):
    audience = d["audience"]
    require(audience in ("anyone", "authenticated", "selected"))
    require(audience != "anyone" or external, "An administrator must enable account-free collection first.")
    expires = datetime.fromisoformat(d["expires"]) if d.get("expires") else None
    require(
        not expires or expires.tzinfo and expires > datetime.now(timezone.utc),
        "Choose a future expiration.",
        422,
    )
    recipient = _string(d.get("recipient", ""), 120)
    settings = {k: d.get(k) is True for k in ("multiple", "edit", "name", "email", "employee")}
    settings["maximum"] = int(d.get("maximum") or 0)
    require(0 <= settings["maximum"] <= 1000000)
    if recipient:
        settings["multiple"] = False
        settings["maximum"] = 1
    token = secrets.token_urlsafe(32)
    key = uid()
    db.execute(
        text("""insert into public.fa_links(id,form_id,version,digest,audience,recipient,expires,settings)
        values(:id,:f,:v,:digest,:audience,:recipient,:expires,cast(:s as jsonb))"""),
        dict(
            id=key,
            f=f["id"],
            v=f["version"],
            digest=digest(token),
            audience=audience,
            recipient=recipient,
            expires=expires,
            s=json.dumps(settings),
        ),
    )
    return dict(token=token, id=key, audience=audience, url=response_url(origin, token, audience))


def link_for(db, token, lock=True):
    return one(
        db,
        """select l.* from public.fa_links l cross join public.fa_settings s
        where digest=:d and active and (expires is null or expires>now()) and
        (audience!='anyone' or s.external)"""
        + (" for share of l,s" if lock else ""),
        d=digest(_string(token, 100)),
    )


def version(db, form, v):
    return one(db, "select doc from public.fa_versions where form_id=:f and version=:v", f=form, v=v)["doc"]


def evidence(db, r, file, name, *, documents):
    require(len(file) and len(file) <= 5 * 1024**2, "Choose a file up to 5 MB.", 413)
    n = db.scalar(text("select count(*) from public.fa_files where response_id=:id"), dict(id=r["id"]))
    require(n < 60, "This response has reached its attachment limit.", 422)
    if documents and file.startswith(b"%PDF-") and b"%%EOF" in file[-1024:]:
        mime = "application/pdf"
        suffix = ".pdf"
    else:
        try:
            with Image.open(BytesIO(file), formats=["JPEG", "PNG"]) as im:
                require(im.width * im.height <= 24000000, "Choose a smaller image.", 422)
                im.draft("RGB", (2200, 2200))
                im.thumbnail((2200, 2200))
                buf = BytesIO()
                ImageOps.exif_transpose(im).convert("RGB").save(buf, "JPEG", quality=87)
                file = buf.getvalue()
        except (OSError, ValueError, Image.DecompressionBombError):
            raise ApiError(422, "Choose a JPEG, PNG or PDF.") from None
        mime, suffix = "image/jpeg", ".jpg"
    name = re.sub(r"[^\w .-]", "_", _string(name, 255).rsplit(".", 1)[0])[:100] + suffix
    ident = uid()
    db.execute(
        text("""delete from public.fa_files where not attached and created_at<now()-interval '24 hours'""")
    )
    db.execute(
        text("""insert into public.fa_files(id,response_id,mime,name,content)
                      values(:id,:r,:m,:n,:file)"""),
        dict(id=ident, r=r["id"], m=mime, n=name, file=file),
    )
    return dict(id=ident, name=name, type=mime)


def reconcile_files(db, r, result, complete):
    ids = result["attachments"]
    if ids:
        files = {
            f["id"]: f
            for f in rows(
                db,
                """select id,mime,name from public.fa_files
            where response_id=:r and id=any(:ids)""",
                r=r["id"],
                ids=ids,
            )
        }

        def visit(v):
            if isinstance(v, dict):
                if "type" in v and "name" in v and "id" in v:
                    file = files.get(v["id"])
                    require(
                        file and file["mime"] == v["type"] and file["name"] == v["name"],
                        "Check the uploaded file.",
                        422,
                    )
                for value in v.values():
                    visit(value)
            elif isinstance(v, list):
                for value in v:
                    visit(value)

        require(len(files) == len(ids))
        visit(result["answers"])
    db.execute(
        text("""update public.fa_files set attached=(id=any(:ids))
          where response_id=:r"""),
        dict(r=r["id"], ids=ids),
    )
    if complete:
        db.execute(
            text("delete from public.fa_files where response_id=:id and not attached"), dict(id=r["id"])
        )


def snapshot(db, r):
    db.execute(
        text("""insert into public.fa_edits(response_id,revision,snapshot)
        select id,revision,to_jsonb(r)-'participant'-'receipt' from public.fa_responses r where id=:id"""),
        dict(id=r["id"]),
    )


def receipt(r, doc):
    return dict(
        submitted=True,
        id=r["id"],
        revision=r["revision"],
        attempt=r["attempt"],
        date=r["submitted_at"],
        score=r["data"]["score"] if doc.get("release") is True else None,
    )


def collect(db, f, user, rights, d, action, link=None, file=None):
    require(f["status"] == "published", "This form is not accepting responses.", 409)
    now = datetime.now(timezone.utc)
    fid = f["id"]
    user_id = user and user["id"]
    link_id = link and link["id"]
    opts = link["settings"] if link else {}
    job = None
    if not link and d.get("assignment"):
        job = one(
            db,
            """select * from public.fa_assignments where id=:id and form_id=:f
            and user_id=:u for update""",
            id=d["assignment"],
            u=user_id,
            f=fid,
        )
        today = now.astimezone(ZoneInfo(job["info"].get("timezone", "UTC"))).date()
        require(
            (not job["starts"] or job["starts"] <= today)
            and (not job["closes"] or today <= job["closes"])
            and (job["info"].get("late", True) or not job["due"] or today <= job["due"]),
            "This assignment is outside its submission window.",
            409,
        )
    elif not link or link["audience"] == "selected":
        require("respond" in rights, "This form is restricted to selected participants.")
    jid = job and job["id"]
    # An account-free link never doubles as a response credential.
    secret = _string(d.get("secret", ""), 100)
    browser = _string(d.get("browser", ""), 100)
    if not user:
        require(len(secret) >= 32 and len(browser) >= 32 and not d.get("website"))
    participant = f"u{user_id}" if user else digest(link_id + browser)
    if f.get("catalog_live"):
        participant = f"c{f['version']}:{participant}"
    label = (
        user["name"]
        if user
        else ("Invitation · " + link["recipient"] + " (unverified)" if link["recipient"] else "Anonymous")
    )
    if not user and any(opts[k] for k in ("name", "email", "employee")):
        label = "External (self-reported)" if not link["recipient"] else label
    v = (job or link or f)["version"]
    key = dict(f=fid, p=participant, j=jid, l=link_id)
    db.execute(text("select pg_advisory_xact_lock(hashtextextended(:key,1))"), dict(key=fid + participant))
    if link and opts.get("maximum"):
        db.execute(text("select pg_advisory_xact_lock(hashtextextended(:key,2))"), dict(key=link_id))
    prior = rows(
        db,
        """select id,status,attempt,receipt,version,created_at from public.fa_responses
        where form_id=:f and participant=:p and not superseded and assignment_id is not distinct from :j
        and link_id is not distinct from :l order by attempt desc limit 1""",
        **key,
    )
    previous = prior[0] if prior else None
    if action == "start" and not d.get("id"):
        unfinished = previous and previous["status"] == "draft"
        if unfinished:
            v = previous["version"]
        doc = version(db, fid, v)
        cap = doc.get("maxAttempts", 0)
        timed_out = bool(
            unfinished
            and doc.get("timeLimit")
            and now > previous["created_at"] + timedelta(minutes=doc["timeLimit"])
        )
        lost = bool(
            unfinished and not user and not secrets.compare_digest(previous["receipt"], digest(secret))
        )
        replacing = bool(unfinished and d.get("restart") is True and (lost or timed_out))
        if previous and not replacing and (unfinished or d.get("edit")):
            require(
                user or secrets.compare_digest(previous["receipt"], digest(secret)),
                "Another response is in progress. Use its private session to continue.",
                403,
            )
            d["id"] = previous["id"]
        else:
            attempt = previous["attempt"] + 1 if previous else 1
            if replacing:
                # A lost tab must never receive the old receipt, identity or draft.
                # Time-limited quizzes consume an attempt even if the tab was lost.
                if not doc.get("timeLimit"):
                    attempt = previous["attempt"]
                db.execute(
                    text("update public.fa_responses set superseded=true where id=:r and status='draft'"),
                    dict(r=previous["id"]),
                )
            require(not cap or attempt <= cap, "No attempts remain.", 409)
            if previous and not replacing and not (opts.get("multiple") if link else not job or cap > 1):
                if (
                    opts.get("edit")
                    and not doc.get("timeLimit")
                    and not cap
                    and (user or secrets.compare_digest(previous["receipt"], digest(secret)))
                ):
                    raise ApiError(409, "Your submission is available to edit in this session.")
                raise ApiError(409, "A response has already been submitted.")
            if link and opts["maximum"]:
                count = db.scalar(
                    text("select count(*) from public.fa_responses where link_id=:l and status='submitted' and not superseded"),
                    key,
                )
                require(count < opts["maximum"], "This invitation is complete.", 409)
            d["id"] = uid()
            db.execute(
                text("""insert into public.fa_responses(id,form_id,version,user_id,respondent,assignment_id,
                link_id,attempt,participant,receipt) values(:id,:f,:v,:u,:n,:j,:l,:a,:p,:token)"""),
                dict(
                    **key,
                    id=d["id"],
                    v=v,
                    u=user_id,
                    n=label,
                    a=attempt,
                    token=digest(secret) if not user else None,
                ),
            )
    r = one(
        db,
        """select * from public.fa_responses where id=:id and form_id=:f and participant=:p and not superseded
        and assignment_id is not distinct from :j and link_id is not distinct from :l for update""",
        id=d["id"],
        **key,
    )
    require(user or secrets.compare_digest(r["receipt"], digest(secret)))
    doc = version(db, fid, r["version"])
    submitted = r["status"] == "submitted"
    if action == "submit" and submitted and r["request_id"] == d.get("requestId"):
        return receipt(r, doc)
    if action == "save" and d.get("requestId") and r["request_id"] == d["requestId"] and not submitted:
        return dict(revision=r["revision"])
    if submitted:
        require(
            opts.get("edit") and d.get("edit") and not doc.get("timeLimit") and not doc.get("maxAttempts"),
            "This submitted response is locked.",
            409,
        )
    deadline = r["created_at"] + timedelta(minutes=doc["timeLimit"]) if doc.get("timeLimit") else None
    if deadline and now > deadline:
        available = not doc.get("maxAttempts") or r["attempt"] < doc["maxAttempts"]
        raise ApiError(
            409, "The time limit has elapsed." if available else "Time expired. No attempts remain."
        )
    if action == "start":
        can_repeat = opts.get("multiple") if link else not job or doc.get("maxAttempts", 0) > 1
        can_repeat = bool(can_repeat and (not doc.get("maxAttempts") or r["attempt"] < doc["maxAttempts"]))
        return dict(
            id=r["id"],
            canRepeat=can_repeat,
            doc=public_doc(
                doc, directory=bool(user and user_id > 0 and not link and not f.get("catalog_live"))
            ),
            revision=r["revision"],
            attempt=r["attempt"],
            deadline=deadline,
            data={k: r["data"].get(k, {}) for k in ("answers", "notes")},
            identity=r["identity"],
            settings=dict(
                opts, edit=bool(opts.get("edit") and not doc.get("maxAttempts") and not doc.get("timeLimit"))
            ),
            lesson=doc.get("lesson") if user and user_id > 0 and not link else None,
            guest=not user,
            tracking=bool(link and link["recipient"]),
            edit=submitted,
            store=job and job["store"],
        )
    if action == "upload":
        kinds = {
            field["type"]
            for s in doc["sections"]
            for q in s["questions"]
            for field in (q["fields"] if q["type"] == "repeat" else [q])
        }
        require(kinds.intersection({"photo", "file"}), "This form does not accept uploads.", 422)
        return evidence(db, r, file, d["name"], documents="file" in kinds)
    require(
        d.get("revision") == r["revision"], "This response changed elsewhere. Reopen before continuing.", 409
    )
    request_id = _string(d["requestId"], 100)
    require(request_id and action in ("save", "submit"))
    done = action == "submit"
    require(done or not submitted, "Submit your edits together.", 409)
    if done and link and opts["maximum"] and not submitted:
        count = db.scalar(
            text("select count(*) from public.fa_responses where link_id=:l and status='submitted' and not superseded"), key
        )
        require(count < opts["maximum"], "This invitation is complete.", 409)
    identity = {}
    for field in ("name", "email", "employee"):
        if opts.get(field):
            value = _string(d.get("identity", {}).get(field, ""), 180)
            require(
                not done
                or (value and (field != "email" or re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value))),
                "Complete the requested contact details.",
                422,
            )
            identity[field] = value
    result = evaluate(doc, d["data"], complete=done)
    if submitted:
        snapshot(db, r)
    reconcile_files(db, r, result, done)
    saved = one(
        db,
        """update public.fa_responses set data=cast(:data as jsonb),identity=cast(:identity as jsonb),
        status=:status,submitted_at=case when :done then now() else null end,updated_at=now(),
        revision=revision+1, request_id=:request where id=:id returning *""",
        data=json.dumps(result),
        identity=json.dumps(identity),
        done=done,
        id=r["id"],
        request=request_id,
        status="submitted" if done else "draft",
    )
    if done and job:
        db.execute(text("update public.fa_assignments set status='completed' where id=:j"), key)
    return receipt(saved, doc) if done else dict(revision=saved["revision"])
