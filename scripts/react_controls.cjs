// Parse the same JSX source as Vite. Only index modules reachable from main.jsx.
const fs = require('node:fs')
const path = require('node:path')
const root = path.resolve(__dirname, '../prototype/src')
const {parseAst} = require('node:module').createRequire(path.join(root, 'main.jsx'))('rollup/parseAst')
const visited = new Set()
const records = []
const tags = new Set(['Panel','h1','h2','h3','h4','Button','IconButton','button','form','dialog',
  'details','summary','nav','Select','select','fieldset','Grid','table','GeographicMap','Stat','Menu'])
const interactive = new Set(['confirm','prompt','alert','showModal','navigate','window.confirm','window.prompt','window.alert'])
function parse(file) {
  if (visited.has(file)) return
  visited.add(file)
  const source = fs.readFileSync(file,'utf8')
  const relative = 'prototype/src/'+path.relative(root,file)
  const lines = [0]
  for (let i=0; i<source.length; i++) if (source[i]==='\n') lines.push(i+1)
  const text = node=>source.slice(node.start,node.end).trim().replace(/\s+/g,' ')
  function walk(node, parent='', conditions=[]) {
    if (!node?.type) return
    function add(kind, label) {
      records.push({file:relative, line:lines.findLastIndex(pos=>pos<=node.start)+1,
        parent, kind, label:label?.slice(0,240)||'', conditions})
    }
    if (node.type==='ImportDeclaration' || node.type==='ImportExpression' || node.type==='ExportNamedDeclaration') {
      const target=node.source?.value
      if (target?.startsWith('.')) {
        const base=path.resolve(path.dirname(file),target)
        const dep=[base,base+'.jsx',base+'.js'].find(name=>/\.jsx?$/.test(name)&&fs.existsSync(name))
        if (dep) parse(dep)
      }
    }
    if (node.type==='CallExpression' && interactive.has(text(node.callee))) add(text(node.callee),text(node))
    if (node.type==='VariableDeclarator' && /tabs?|groups|sections|views|pages|modes|options/i.test(node.id.name||'') &&
        ['ObjectExpression','ArrayExpression'].includes(node.init?.type)) add(node.id.name,text(node.init))
    if (node.type==='FunctionDeclaration' && node.id) parent=node.id.name
    if (node.type==='VariableDeclarator' && node.init?.type==='ArrowFunctionExpression') parent=node.id.name
    if (node.type==='JSXElement') {
      const tag=text(node.openingElement.name)
      const attrs=node.openingElement.attributes
      const label=attrs.find(a=>['title','aria-label','label','aria-labelledby'].includes(a.name?.name))
      const role=attrs.find(a=>a.name?.name==='role')
      const kind=role?.value?.value||tag
      if (tags.has(tag) || role || /Dialog|Tabs?|Modal$/.test(tag)) {
        const caption=label?.value ? text(label.value) : node.children.filter(c=>c.type!=='JSXElement').map(text).join(' ').trim()
        add(kind,caption||text(node.openingElement))
        if (['Panel','details','dialog','form','nav'].includes(tag)) {
          const summary = tag==='details' && node.children.find(c=>c.openingElement?.name?.name==='summary')
          parent+=' / '+(caption || (summary && text(summary)) || tag).slice(0,80)
        }
      }
    }
    for (const [field,child] of Object.entries(node)) {
      if (Array.isArray(child)) {for(const item of child) walk(item,parent,conditions);continue}
      let test
      if (node.type==='LogicalExpression' && field==='right') test=text(node.left)+(node.operator==='||'?' false':'')
      if (node.test && ['consequent','alternate'].includes(field)) test=(field==='alternate'?'unless ':'')+text(node.test)
      walk(child,parent,test ? [...conditions,test.slice(0,120)] : conditions)
    }
  }
  walk(parseAst(source,{jsx:true}))
}
parse(path.join(root,'main.jsx'))
process.stdout.write(JSON.stringify(records))
