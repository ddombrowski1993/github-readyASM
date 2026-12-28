"""Fictional response fixtures for the shared Field Planner questionnaire evaluator."""
from copy import deepcopy

import pytest

from src.forms_engine import evaluate, public_doc, validate


def question(i, **kw):
    return dict(id=str(i), text=f'Fixture {i}', type='choice', required=True, points=1,
                options=[dict(id='y', label='Yes'), dict(id='n', label='No'), dict(id='na', label='N/A', exclude=True)],
                correct=['y'], feedback='Practice again', **kw)


def when(i, v='y'):
    return dict(id=str(i), op='eq', value=v)


def form(*qs):
    return dict(title='Fixture', passing=80, sections=[dict(id='s', title='Visit', questions=list(qs))])


def test_branch_paths_hidden_answers_and_photos():
    doc = form(question(0), *(question(i, when=when(i-1)) for i in range(1, 6)),
               dict(id='p', type='photo', text='Failure photo', when=when(5, 'n'), required=True))
    validate(doc)
    data = dict(answers={str(i): 'y' for i in range(6)}, notes={'5':'Damaged','p':'Detail'})
    data['answers']['5'] = 'n'
    with pytest.raises(ValueError, match='Failure photo'):
        evaluate(doc, data, True)
    data['answers']['p'] = [dict(id='a', type='image/jpeg', name='test.jpg')]
    result = evaluate(doc, data, True)
    assert result['attachments'] == ['a'] and result['score']['available'] == 6
    for i in range(5):
        path = deepcopy(data)
        path['answers'][str(i)] = 'n'
        result = evaluate(doc, path, True)
        assert result['score']['available'] == i+1 and result['score']['earned'] == i
        assert result['notes'] == {} and result['attachments'] == []
        assert list(result['answers']) == result['applicable'] == [str(k) for k in range(i+1)]
    data['answers']['5'] = 'y'
    assert evaluate(doc, data, True)['attachments'] == []


def test_quiz_threshold_grading_and_hidden_keys():
    doc = form(*(question(i) for i in range(20)))
    validate(doc)
    good = dict(answers={str(i): 'y' if i < 16 else 'n' for i in range(20)}, score={'percent':100})
    score = evaluate(doc, good, True)['score']
    assert score['earned'] == 16 and score['percent'] == 80 and score['passed']
    bad = deepcopy(good)
    bad['answers']['15'] = 'n'
    score = evaluate(doc, bad, True)['score']
    assert score['earned'] == 15 and score['percent'] == 75 and not score['passed']
    q = doc['sections'][0]['questions'][19]
    q['manual'] = True
    q['options'][0]['flag'] = True
    exposed = str(public_doc(doc))
    assert not any(s in exposed for s in ('correct','manual','flag','feedback','points','exclude'))
    score = evaluate(doc, bad, True)['score']
    assert score['pending'] == ['19'] and score['percent'] is None and score['passed'] is None
    with pytest.raises(ValueError, match='points'):
        evaluate(doc, bad, True, {'19':2})
    assert evaluate(doc, bad, True, {'19':1})['score']['passed']


def test_repeat_distinct_ids_and_count_validation():
    group = dict(id='g', type='repeat', text='HVAC', required=True, countFrom='n',
                 fields=[dict(id='photo', type='photo', text='Photo', required=True),
                         dict(id='model', type='text', text='Model', required=True)])
    doc = form(dict(id='n', type='quantity', required=True, text='Units'), group)
    validate(doc)
    items = [dict(id=str(i), answers={'model':f'A-{i}', 'photo':[dict(id=f'p{i}', name='unit.jpg', type='image/jpeg')]})
             for i in range(4)]
    data = dict(answers=dict(n=4,g=items))
    result = evaluate(doc, data, True)
    assert result['attachments'] == ['p0','p1','p2','p3']
    assert [x['answers']['model'] for x in result['answers']['g']] == ['A-0','A-1','A-2','A-3']
    items[2]['id'] = items[1]['id']
    with pytest.raises(ValueError):
        evaluate(doc, data, True)
    with pytest.raises(ValueError):
        evaluate(doc, dict(answers=dict(n=3,g=items[:2])), True)
    assert evaluate(doc, dict(answers=dict(n=0,g=[])), True)['answers'] == {'n':0}


def test_grouped_rules_jump_multiselect_and_calculations():
    first = question('a')
    first.update(type='multi', correct=['y','n'], partial=True)
    rule = dict(mode='and', rules=[dict(id='a', op='any',value=['y','n']),
                                   dict(mode='or',rules=[dict(id='b', op='between',value='0',value2='2'),when('b',4)])])
    doc = form(first, dict(id='b', type='number', text='Amount', required=True),
               dict(id='x', type='calculated', text='Total', operation='sum', operands=['b','b'], when=rule,
                    jump=dict(to='end',when=when('x','0'))))
    doc['sections'] += [dict(id='skip',title='Check',questions=[question('c')]),
                        dict(id='end',title='End',questions=[question('d', endWhen=when('d'))])]
    validate(doc)
    result = evaluate(doc, dict(answers=dict(a=['y'],b=0,x=45,c='y',d='na')), True)
    assert result['answers'] == dict(a=['y'],b=0,x=0,d='na')
    assert result['score']['percent'] == 50
    doc['sections'][0]['questions'][0]['when'] = when('d')
    with pytest.raises(ValueError,match='earlier'):
        validate(doc)


def test_weights_and_bad_inputs():
    doc = form(question(1))
    doc['sections'][0]['weight'] = 80
    with pytest.raises(ValueError, match='100'):
        validate(doc)
    doc['sections'].append(dict(id='s2',title='Last',weight=20,questions=[question(2)]))
    validate(doc)
    assert evaluate(doc, {'answers':{'1':'y','2':'n'}}, True)['score']['percent'] == 80
    assert evaluate(doc, {'answers':{'1':'y','2':'na'}}, True)['score']['percent'] == 100
    for v in ['fake',None,False,123,[],{}]:
        with pytest.raises(ValueError):
            evaluate(doc, {'answers':{'1':'y','2':v}}, True)


def test_web_engine_agrees_across_deep_versions():
    """Exercise real client logic against the Python evaluator through Node when available."""
    import json
    from pathlib import Path
    import shutil
    import subprocess

    if not shutil.which("node"):
        pytest.skip("Node is required to compare the browser runtime")
    fixtures = []
    for size in (5, 25, 100, 200):
        doc = form(question(0), *(question(i, when=when(i - 1)) for i in range(1, size)))
        validate(doc)
        for stop in (0, 1, size//2, size-1, size):
            data = dict(answers={str(i): 'n' if i == stop else 'y' for i in range(size)},
                        notes={str(i): f'Note {i}' for i in range(size)})
            fixtures.append([public_doc(doc), data, evaluate(doc, data, True)])
    runtime = """
      import {evaluate} from './prototype/src/forms/logic.js'
      import {readFileSync} from 'node:fs'
      import assert from 'node:assert/strict'
      for(const [doc,data,expected] of JSON.parse(readFileSync(0,'utf8'))){
        const actual=evaluate(doc,data)
        assert.deepEqual(actual.answers,expected.answers)
        assert.deepEqual(actual.notes,expected.notes)
        assert.deepEqual(actual.applicable,expected.applicable)
        assert.equal(actual.total,expected.applicable.length)
        assert.equal(actual.done,actual.total)
        assert.equal(actual.lost,actual.total!==doc.sections[0].questions.length)
      }
    """
    subprocess.run(["node", "--input-type=module", "-e", runtime], input=json.dumps(fixtures),
                   text=True, check=True, cwd=Path(__file__).resolve().parents[1], timeout=15)
