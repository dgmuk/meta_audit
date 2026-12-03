const fs=require('node:fs'),path=require('node:path');
const {schema,version}=require('./model.cjs');
fs.writeFileSync(path.join(__dirname,'audit_schema.json'),JSON.stringify({...schema,version},null,2)+'\n');
console.log('Built audit schema from unchanged index.html.');
