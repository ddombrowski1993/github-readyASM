"""Contract tests for link audiences, collection controls and private guest data.

The optional independent QR decoding check uses zxing-cpp as a test dependency.
"""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from io import BytesIO
import json
from urllib.parse import quote

from PIL import Image
import pytest
from sqlalchemy import text

from test_forms_api import (ANS, DOC, GUEST, ORIGIN, P, api_environment, call,
                            clients, create, private_postgres, react_test_url)


def guest_link(owner, admin, form, **options):
    call(admin, 'external', enabled=True)
    return call(owner, 'link', form=form, audience='anyone', **options)


def test_sign_in_and_respond_permission_are_distinct(clients):
    owner, member, outside, guest = [clients(who) for who in ('manager', 'member', 'outside', None)]
    f = create(owner)
    signed = call(owner, 'link', form=f, audience='authenticated')['token']
    selected = call(owner, 'link', form=f, audience='selected')['token']
    for token in (signed, selected):
        call(guest, 'start', 401, token=token, **GUEST)
    call(outside, 'start', 403, token=selected)
    call(member, 'start', 403, token=selected)
    call(owner, 'grant', form=f, people=[3], rights=['aggregate'])
    call(member, 'start', 403, token=selected)
    call(owner, 'grant', form=f, people=[3], rights=['respond'])
    first = call(member, 'start', token=selected)
    assert not first['guest']
    call(outside, 'start', 403, token=selected)
    x = call(outside, 'start', token=signed)
    assert x['id'] != first['id'] and not x['guest']
    call(outside, 'results', 403, form=f)
    call(outside, 'open', 403, form=f)
    call(outside, 'link', 403, form=f, audience='authenticated')
    call(owner, 'grant', form=f, people=[3], rights=[])
    call(member, 'submit', 403, token=selected, id=first['id'], data=ANS, revision=0, requestId='member')
    call(owner, 'revoke', form=f, id=next(i['id'] for i in call(owner, 'open', form=f)['links']
                                         if i['audience'] == 'authenticated'))
    call(outside, 'start', 404, token=signed)


def test_link_lifecycle_and_form_controls(clients, api_environment):
    c, admin, guest = clients('member'), clients('admin'), clients()
    f = create(c)
    call(c, 'external', 403, enabled=True)
    expires = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    link = guest_link(c, admin, f, expires=expires)
    ctx = dict(GUEST, token=link['token'])
    session = call(guest, 'start', **ctx)
    payload = dict(ctx, id=session['id'], data=ANS, revision=0, requestId='test')
    call(c, 'state', form=f, state='close')
    call(guest, 'start', 409, **ctx)
    call(guest, 'submit', 409, **payload)
    call(c, 'state', form=f, state='reopen')
    assert call(guest, 'start', **ctx)['id'] == session['id']
    # Simulate the expiration boundary without a wall-clock sleep.
    with api_environment.begin() as db:
        db.execute(text("update public.fa_links set expires=now()-interval '1 second' where id=:id"),
                   dict(id=link['id']))
    call(guest, 'start', 404, **ctx)
    call(guest, 'save', 404, **payload)
    call(guest, 'submit', 404, **payload)
    second = call(c, 'link', form=f, audience='anyone')
    third = call(c, 'link', form=f, audience='authenticated')
    call(admin, 'external', enabled=False)
    call(c, 'link', 403, form=f, audience='anyone')
    call(guest, 'start', 404, token=second['token'], **GUEST)
    call(admin, 'external', enabled=True)
    call(guest, 'start', 404, token=second['token'], **GUEST)
    assert not call(c, 'start', token=third['token'])['guest']
    assert all(not item['active'] for item in call(c, 'open', form=f)['links']
               if item['audience'] == 'anyone')


def test_response_data_minimization_and_required_identity(clients):
    c, admin, guest = clients('member'), clients('admin'), clients()
    doc = deepcopy(DOC)
    doc['sections'][0]['questions'] += [
        dict(id='tech', type='employee', text='Name', options=[dict(id='t', label='Private suggestion')]),
        dict(id='quiz', type='choice', text='Pick one', points=1, correct=['a'], feedback='Private feedback',
             options=[dict(id='a', label='Left'), dict(id='b', label='Right', flag=True)])]
    f = create(c, doc)
    invitation = guest_link(c, admin, f, recipient='Invitation label', name=True, email=True, employee=True)
    ctx = dict(GUEST, token=invitation['token'])
    session = call(guest, 'start', **ctx)
    assert session['guest'] and session['tracking'] and session['identity'] == {}
    for private in ('Private suggestion', 'correct', 'Private feedback', 'flag', 'Invitation label'):
        assert private not in json.dumps(session)
    for action in ('library', 'people', 'directory', 'results', 'history'):
        call(guest, action, 401, form=f, **ctx)
    reply = dict(ctx, id=session['id'], data=ANS, revision=0, requestId='identity')
    who = dict(name='Fictional Person', email='member@example.test', employee='T-012')
    for invalid in ({}, dict(who, employee=''), dict(who, email='incorrect')):
        call(guest, 'submit', 422, identity=invalid, **reply)
    assert call(guest, 'submit', identity=who, **reply)['score'] is None
    details = call(c, 'open', form=f)
    assert details['links'][0]['completed'] == 1 and invitation['token'] not in json.dumps(details)
    call(guest, 'start', 409, **ctx)


def test_guest_photo_branch_upload_and_access(clients):
    c, admin, guest = clients('member'), clients('admin'), clients()
    item = dict(id='gate', type='passfail', text='Condition', required=True,
                options=[dict(id='p', label='Pass'), dict(id='f', label='Fail')])
    photo = dict(id='pic', type='photo', text='Photo', required=True, when=dict(id='gate', op='eq', value='f'))
    f = create(c, dict(title='Maintenance', sections=[dict(id='s', title='Check', questions=[item, photo])]))
    ctx = dict(GUEST, token=guest_link(c, admin, f)['token'])
    session = call(guest, 'start', **ctx)
    ctx['id'] = session['id']
    missing = dict(ctx, data=dict(answers={'gate':'f'}), revision=0, requestId='photo')
    call(guest, 'submit', 422, **missing)
    blob = BytesIO()
    Image.new('RGB', (64, 64), 'blue').save(blob, 'JPEG')
    header = {'X-Form-Data': quote(json.dumps(dict(ctx, name='unit.jpg')))}
    upload = guest.post(P+'upload', content=blob.getvalue(), headers=header)
    assert upload.status_code == 200
    image = upload.json()
    photo_path = P+'file/'+image['id']
    call(guest, 'save', **dict(missing, data=dict(answers=dict(gate='f', pic=[image]))))
    assert guest.get(photo_path).status_code == 401
    assert c.get(photo_path).status_code == 403
    call(guest, 'submit', **dict(missing, data=dict(answers=dict(gate='p', pic=[image])), revision=1, requestId='pass'))
    assert c.get(photo_path).status_code == 404
    assert image['id'] not in json.dumps(call(c, 'results', form=f, id=session['id']))


def test_guest_submission_throttle_and_retry_budget(clients):
    c, admin, guest = clients('member'), clients('admin'), clients()
    f = create(c)
    ctx = dict(GUEST, token=guest_link(c, admin, f)['token'])
    call(guest, 'start', 403, website='bot field', **ctx)
    session = call(guest, 'start', **ctx)
    payload = dict(ctx, id=session['id'], data=ANS, revision=0, requestId='first-submit')
    receipts = [call(guest, 'submit', **payload) for _ in range(20)]
    assert all(r == receipts[0] for r in receipts)
    call(guest, 'submit', 429, **payload)
    assert call(c, 'open', form=f)['links'][0]['completed'] == 1


def test_independent_qr_reader(clients):
    reader = pytest.importorskip('zxingcpp')
    c = clients('member')
    f = create(c)
    link = call(c, 'link', form=f, audience='authenticated')
    png = call(c, 'qr', form=f, token=link['token'])
    result = reader.read_barcode(Image.open(BytesIO(png)).convert('RGB'))
    assert result and result.text == link['url'] == ORIGIN + '/#collect=' + link['token']


def test_private_session_replacement_and_capped_timer(clients, api_environment):
    owner, admin, guest = clients("member"), clients("admin"), clients()
    f = create(owner)
    link = guest_link(owner, admin, f, edit=True, name=True)
    ctx = dict(GUEST, token=link["token"])
    old = call(guest, "start", **ctx)
    call(guest, "save", **ctx, id=old["id"], data=ANS, requestId="old", revision=0,
         identity={"name":"Fictional name"})
    new = dict(ctx, secret="N"*40)
    call(guest, "start", 403, **new)
    fresh = call(guest, "start", restart=True, **new)
    assert fresh["id"] != old["id"] and fresh["attempt"] == 1
    assert fresh["data"]["answers"] == {} and fresh["identity"] == {}
    call(guest, "start", 404, id=old["id"], **ctx)
    call(guest, "submit", **new, id=fresh["id"], data=ANS, revision=0,
         requestId="new", identity={"name":"Guest"})
    call(guest, "start", 409, restart=True, **new)
    call(guest, "start", 403, edit=True, **ctx)
    assert call(guest, "start", edit=True, **new)["identity"] == {"name":"Guest"}
    assert call(owner, "results", form=f)["totals"]["drafts"] == 0

    f = create(owner, dict(DOC, maxAttempts=2, timeLimit=5))
    first = call(owner, "start", form=f)
    assert first["canRepeat"]
    def expire():
        with api_environment.begin() as db:
            db.execute(text("update public.fa_responses set created_at=now()-interval '6 minutes' where form_id=:f"), {"f":f})
    expire()
    call(owner, "start", 409, form=f)
    second = call(owner, "start", form=f, restart=True)
    assert second["attempt"] == 2 and not second["canRepeat"]
    assert [d["id"] for d in call(owner, "library")["drafts"]] == [second["id"]]
    expire()
    call(owner, "start", 409, form=f, restart=True)
