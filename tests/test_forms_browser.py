"""Drive the built application on loopback. Capture only synthetic data."""
import os

from sqlalchemy import text

from test_forms_api import clients, api_environment, private_postgres, react_test_url, call, create
from test_react_api_postgres import run_browser_workflow


def test_forms_workspace_browser(clients, api_environment, monkeypatch):
    owner,admin=clients('member'),clients('admin')
    call(admin,'external',enabled=True)
    with api_environment.begin() as db:
        db.execute(text("update fp_member.stores set latitude=41.66,longitude=-81.33,state='OH'"))
    quiz=dict(title='Service readiness', category='Quiz or Test', passing=80,release=True, sections=[
        dict(id='s',title='Before a visit',questions=[
            dict(id='a',type='yesno',text='Should you check the site number before starting?',required=True,
                 options=[dict(id='y',label='Yes'),dict(id='n',label='No')],correct=['y'],points=5)])])
    f=create(owner,quiz)
    args=dict(form=f,people=[3],mode='store')
    plan=call(owner,'plan',**args)
    call(owner,'assign',**args,proof=plan['proof'])
    j=call(owner,'library')['jobs'][0]
    r=call(owner,'start',assignment=j['id'],form=f)
    call(owner,'submit',assignment=j['id'],form=f,id=r['id'],revision=0,requestId='one',data={'answers':{'a':'y'}})
    link=call(owner,'link',form=f,audience='anyone')
    monkeypatch.setenv('FORMS_FIXTURE_LINK',link['token'])
    run_browser_workflow(monkeypatch,'forms.cjs',timeout=420)
    assert call(owner,'results',form=f)['totals']['submissions']==2
