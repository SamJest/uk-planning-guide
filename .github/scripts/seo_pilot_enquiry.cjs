const fs = require('node:fs'), vm = require('node:vm'), assert = require('node:assert/strict');
const read = process.argv[2] || 'enquiry-src/assets/js/planning-route-check.js';
const src = fs.readFileSync(read,'utf8');
const context = {window:{UKPG_LEAD_CONFIG:{enabled:false,owner_email:'guidance@example.org'},location:{href:'https://ukplanningguide.co.uk/england/tools/planning-route-check/'}}, document:{readyState:'loading',addEventListener(){},referrer:''},navigator:{userAgent:'regression'}};
vm.runInNewContext(src.replace(/\}\)\(\);\s*$/, 'window.__test = {renderHelpPanel, buildPayload, buildSummary, validateLead, mailtoLink};})();'),context);
const {renderHelpPanel,buildPayload,buildSummary,validateLead,mailtoLink}=context.window.__test;
const answers={project_type:'single-storey-extension',property_type:'semi-detached',postcode_or_town:'Colchester',council:'Colchester City Council',timeframe:'three-months',desired_help:'drawings',restrictions:[],user_notes:''};
const result={route:'Planning permission may be needed',confidence:'Low'};
const lead={name:'QA only',email:'qa@example.org',phone:'',postcode_or_town:'Colchester',consent_contact:true,consent_share:false,notes:''};
const summarize=(l)=>buildSummary(l,answers,result);
const noNotes=renderHelpPanel(answers);
assert.match(noNotes,/name="notes" rows="6"><\/textarea>/);
assert.doesNotMatch(noNotes,/NEW UK PLANNING GUIDE ENQUIRY/);
assert.match(renderHelpPanel({...answers,user_notes:'<old> input'}),/&lt;old&gt; input/);
assert.equal(validateLead(lead,0).length,0);
assert.match(validateLead({...lead,consent_contact:false},0).join(' '),/may contact/);
for(const share of [false,true]) {
 const l={...lead,consent_share:share,notes:'One original short note'};
 const summary=summarize(l);
 assert.equal(summary.match(/Consent:/g).length,1);
 assert.equal(summary.match(/Contact consent: yes/g).length,1);
 assert.match(summary,new RegExp('Share consent: '+(share?'yes':'no')));
 assert.equal(summary.match(/One original short note/g).length,1);
 assert.equal(new URL(mailtoLink(summary,l,answers)).searchParams.get('body'),summary);
 assert.equal(buildPayload(l,answers,result,3000).user_notes,l.notes);
}
assert.match(buildSummary(lead,{...answers,user_notes:'deleted note'},result),/No additional project details supplied/);
assert.doesNotMatch(buildSummary(lead,{...answers,user_notes:'deleted note'},result),/deleted note/);
console.log('PASS: blank notes, preserved user text, required contact consent, optional sharing both ways, email draft body, and endpoint notes.');
