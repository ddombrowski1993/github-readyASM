import assert from 'node:assert/strict'
import {lookup} from '../../prototype/src/visitLookup.js'

const stores = [
  {store_id:1,store_number:'001',address:'12 Lake Road',city:'Dover',state:'OH',zip:'44622',latitude:40},
  {store_id:2,store_number:'202',address:'15 South St',city:'Dover',state:'OH',latitude:41},
  {store_id:3,store_number:'303',address:'15 South Street',city:'Newton',state:'OH',latitude:42},
  {store_id:4,store_number:'404',address:'17 South St',city:'Newton',state:'OH',latitude:null},
]
const index = lookup(stores)
for (const raw of ['001,202,303','001\t202\t303','Store #001\n15 South St, Dover OH\n303',
  '12 Lake Rd.\tDover\tOH\t44622\r\n#202;15 South St Newton','001, 15 South St Dover OH;303']) {
  const result = index.parse(raw,[])
  assert.deepEqual(result.added,stores.slice(0,3))
  assert.deepEqual(result.issues,[])
}
const result = index.parse('001\n404\n15 South St\n15 South St, Columbus\n1\n303\n303',[stores[0]])
assert.deepEqual(result.added,[stores[2]])
assert.deepEqual(result.issues.map(i=>i.reason),['Already added','Missing coordinates','Ambiguous address','No exact match','No exact match','Already added'])
assert.deepEqual(result.issues[2].choices,stores.slice(1,3))
assert.deepEqual(index.search('Newton'),stores.slice(2))
assert.deepEqual(index.parse('12 Lake Rd\tOther Town\tOH\t44622',[]).added,[])
assert.deepEqual(index.parse('001\t15 South St\tNewton\tOH',[]).added,[stores[0],stores[2]])
