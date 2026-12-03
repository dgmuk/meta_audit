// Read the source verbatim; no second implementation of the questionnaire or model.
const fs = require('node:fs'), vm = require('node:vm'), crypto = require('node:crypto');
const html = fs.readFileSync(require('node:path').join(__dirname,'../index.html'),'utf8');
const part = (a,b) => html.slice(html.indexOf(a),html.indexOf(b,html.indexOf(a)));
const code = part('const QUESTIONS=','function escapeHTML(') + part('function messageFor(','function telegramDraftLink(');
const ctx = vm.createContext({});
vm.runInContext(code+';globalThis.schema={questions:QUESTIONS,period:PERIOD};globalThis.run=a=>({result:model(a),message:messageFor(a,model(a))});',ctx);
const version = crypto.createHash('sha256').update(code).digest('hex');
module.exports={schema:ctx.schema,run:ctx.run,version};
if(require.main===module && process.argv.includes('--schema')) console.log(JSON.stringify({...ctx.schema,version}));
else if(require.main===module) {
 let input=''; process.stdin.setEncoding('utf8'); process.stdin.on('data',x=>input+=x);
 process.stdin.on('end',()=>{
   const data=JSON.parse(input);
   if(process.argv.includes('--digests'))console.log(JSON.stringify(data.map(a=>crypto.createHash('sha256').update(JSON.stringify(ctx.run(a))).digest('hex'))));
   else console.log(JSON.stringify({...ctx.run(data),version}));
 });
}
