// GJS harness: fake DOM/network only. Never calls the live robot service.
const elements=new Map();
function element(id){if(!elements.has(id))elements.set(id,{id,checked:false,disabled:false,hidden:false,value:'',textContent:'',dataset:{},children:[],replaceChildren(){},querySelectorAll(){return [];},append(){},add(){},click(){}});return elements.get(id);}
const document={getElementById:element,createElement:()=>element('generated')};
const location={hash:'',pathname:'/',hostname:'localhost'};
const browserStore={};
const sessionStorage={getItem(k){return browserStore[k]??null;},setItem(k,v){browserStore[k]=v;},removeItem(k){delete browserStore[k];}};
const history={replaceState(){}};
const window={addEventListener(){}};
const performance={now:()=>clock};let clock=1000;
const AbortSignal={timeout:()=>({})};
const setTimeout=()=>0,setInterval=()=>0;
const fetch=()=>new Promise(()=>{});
const Option=function(){};
const URLSearchParams=class{get(){return null;}};
const URL={revokeObjectURL(){}};
function assert(value,message){if(!value)throw Error(message);}
let confirmationAnswer=true;function confirm(){return confirmationAnswer;}

// Application source is inserted here by the offline harness runner.
/* APP_SOURCE */

async function checks(){
 const state={current:null,last_sequence:0,recoverable:false,status_stale:false,service_instance_id:'instance-a'};
 api=async path=>path.startsWith('events')?{events:[]}:state;
 await refresh();await Promise.resolve();
 assert(taskStatusText({message:'正在返航'},false)==='正在返航','web and voice use the same live task status text');
 assert(taskStatusText({message:'正在返航'},true).includes('暂未更新'),'stale status is not announced as live');
 assert(taskLiveText({streams:{scan:{receipt_state:'stale'}}}).includes('雷达 已过期'),'task receive freshness is visible');
 assert(taskLiveText(null).includes('暂不可用'),'missing task telemetry does not claim failure');
 // Failed terminal persistence can leave an in-memory success result although
 // the durable outcome was not committed; never present it as a final result.
 state.current={id:'uncertain-terminal',state:'finished',outcome:{message:'任务成功'},result:{stopped_verified:true,returned:true},summary:{checks:[{name:'成功',status:'通过'}],next_step:'可开始下一任务'}};
 state.maintenance_required=true;state.recovery_error={code:'TASK_TERMINAL_WRITE_UNCERTAIN',message:'任务终态写入未确认，停车状态需现场核对。'};
 state.motion_ownership={state:'reserved',record:{task_id:'uncertain-terminal'}};await refresh();$('ready').checked=true;buttons();
 assert($('message').textContent.includes('终态写入未确认')&&$('result').textContent.includes('停车状态未知'),'maintenance supersedes uncommitted success and stop result');
 assert(!$('result').textContent.includes('任务成功')&&!$('result').textContent.includes('停止已确认')&&!$('nextStep').textContent.includes('可开始下一任务'),'maintenance never displays old success or next-task advice');
 assert($('state').textContent.includes('维护')&&$('nextStep').textContent.includes('现场确认车辆停车')&&$('start').disabled,'maintenance identifies stop verification and blocks new task');
 state.preparation={task_id:'preparing-task'};await refresh();assert($('message').textContent.includes('终态写入未确认'),'maintenance warning wins over preparation message');
 state.preparation=null;state.maintenance_required=false;state.recovery_error=null;state.motion_ownership=null;state.current=null;await refresh();
 const missingResource=resourceTrendText({samples:[{memory_available_mib:null,max_temperature_c:null}],note:'仅样本'});
 assert(missingResource.includes('最高记录温度 未知')&&!missingResource.includes('0℃')&&missingResource.includes('内存 未知'),'missing resource data must not become a measured zero');
 assert(resourceTrendText({samples:[{memory_available_mib:100,max_temperature_c:41}],note:''}).includes('41℃'),'valid measured temperatures are shown');
 state.current={id:'failed-task',state:'finished',outcome:{message:'底盘故障'},
   summary:{checks:[],failure:{code:'BASE_FAULT'},next_step:'保持停车'},
   result:{returned:false,stopped_verified:true,error:'Navigation failed: 5',
     base_fault_evidence:{name:'HEALTH_MANAGER'},navigation_result:{status:5}}};
 await refresh();
 const displayed=JSON.parse($('result').textContent);
 assert(displayed.底盘故障==='HEALTH_MANAGER'&&displayed.导航终止状态===5&&displayed.原始错误==='Navigation failed: 5','show base fault and original navigation result together');
 state.current={id:'unknown-stop',state:'finished',result:{returned:true},summary:{checks:[],next_step:'确认停车'}};
 await refresh();$('ready').checked=true;buttons();
 assert($('start').disabled&&!$('ack').hidden,'missing stop evidence blocks a new task and offers acknowledgement');
 state.current={id:'cleanup-task',state:'finished',result:{stopped_verified:true,cleanup_errors:[{step:'cancel_navigation'}]},summary:{checks:[],next_step:'检查导航目标'}};
 state.motion_ownership={state:'reserved',record:{task_id:'cleanup-task'}};
 await refresh();buttons();assert($('start').disabled&&!$('ack').hidden,'cleanup failure retains ownership with inspection acknowledgement');
 assert(JSON.parse($('result').textContent).清理异常[0].step==='cancel_navigation','cleanup failure detail is visible');
 state.current.result.wheel_stop_evidence={verified:false,reason:'latest_sample_stale'};
 state.current.result.supervisor_pause_evidence={verified:false,reason:'state_stale'};
 await refresh();assert(JSON.parse($('result').textContent).轮速停车证据.reason==='latest_sample_stale','wheel stop evidence is visible');
 assert(JSON.parse($('result').textContent).监督器暂停证据.reason==='state_stale','pause observation is visible');
 state.motion_ownership.record.task_id='other-task';await refresh();buttons();assert($('ack').hidden,'unrelated ownership is not acknowledged');
 state.motion_ownership={state:'free'};
 state.current=null;await refresh();
 $('ready').checked=true;buttons();assert($('start').disabled,'task status alone cannot substitute runtime observation');
 const runtimeSample={mode:'search',state:'services_started',components:{stack:{pid:123,started_unix_s:42,running:true}},external_processes:[]};
 observeRuntime(runtimeSample);$('ready').checked=true;buttons();assert(!$('start').disabled,'fresh task and runtime observations allow confirmed request');
 runtimeObservedAt=clock-10000;buttons();assert($('start').disabled&&$('ready').disabled&&!$('switchMode').disabled,'stale runtime blocks new motion confirmation but permits service recovery');
 forgetRuntime();observeRuntime(runtimeSample);assert(!$('ready').checked,'fresh runtime requires new confirmation after uncertainty');
 $('ready').checked=true;clock+=6000;await refresh();assert(!$('ready').checked,'resuming a suspended tab cannot revive confirmation on same task identity');
 state.preparation={task_id:'preparing-task',request_id:'test-request',cancel_requested:false};
 await refresh();$('ready').checked=true;buttons();
 assert($('start').disabled&&$('switchMode').disabled&&$('modeCheck').disabled&&!$('cancelPrepare').disabled,'preflight preparation blocks new work and allows cancellation');
 assert($('state').textContent.includes('准备中'),'preparation is shown distinctly from prior task status');
 state.preparation=null;await refresh();assert(!$('ready').checked,'preparation completion invalidates old confirmation');
 clock+=6000;buttons();assert($('start').disabled,'expired status stays disabled after checkbox update');
 connected=false;await refresh();assert(!$('ready').checked,'reconnect invalidates confirmation');
 $('ready').checked=true;state.service_instance_id='instance-b';await refresh();assert(!$('ready').checked,'restart invalidates confirmation');
 let resolveOld;api=path=>path.startsWith('events')?Promise.resolve({events:[]}):new Promise(resolve=>{resolveOld=resolve;});
 const old=refresh();api=async path=>path.startsWith('events')?{events:[]}:state;
 await refresh();resolveOld({...state,current:{id:'old',state:'searching'}});await old;
 assert(current===null,'late response cannot replace newer current task');
 api=async()=>{throw Error('offline');};await refresh();$('ready').checked=true;buttons();
 assert($('start').disabled&&$('switchMode').disabled,'disconnect stays disabled after confirmation');
 // A stale status or a different pending UI request must not remove a
 // best-effort cancellation path for a known, authenticated task.
 token='fake-token';authConfirmed=true;pending=true;connected=false;
 current={id:'known-task',state:'searching'};buttons();
 assert(!$('cancel').disabled,'known task remains cancellable with stale status and pending operation');
 let receipt={id:'known-task',state:'cancelling',cancel_requested:true};
 let sent=[];api=async(path,body)=>{if(path==='cancel'){sent.push(body);return receipt;}if(path.startsWith('events'))return {events:[]};return {...state,current:{id:'known-task',state:'searching'}};};
 await $('cancel').onclick();
 assert(sent.length===1&&sent[0].task_id==='known-task','cancellation targets the known task only');
 assert(pending===true,'cancellation does not release another operation pending state');
 assert($('cancelStatus').textContent.includes('不能据此确认停稳')&&$('cancelStatus').textContent.includes('急停'),'acknowledgement is not a stop proof');
 receipt={id:'known-task',state:'finished',cancel_requested:false};await $('cancel').onclick();
 assert($('cancelStatus').textContent.includes('已结束或中断')&&!$('cancelStatus').textContent.includes('已请求取消'),'terminal task is not reported as newly cancelled');
 receipt={id:'known-task',state:'searching',cancel_requested:false};await $('cancel').onclick();
 assert($('cancelStatus').textContent.includes('结果未确认')&&!$('cancelStatus').textContent.includes('已请求取消'),'unconfirmed cancel is not reported as sent');
 receipt={id:'different-task',state:'cancelling',cancel_requested:true};await $('cancel').onclick();
 assert($('cancelStatus').textContent.includes('不匹配')&&!$('cancelStatus').textContent.includes('已请求取消'),'unrelated task acknowledgement is rejected');
 let sentBeforeGuard=sent.length;
 current=null;buttons();await $('cancel').onclick();assert(sent.length===sentBeforeGuard&&$('cancel').disabled,'unknown task ID cannot send cancellation');
 current={id:'known-task',state:'searching'};authConfirmed=false;buttons();await $('cancel').onclick();
 assert(sent.length===sentBeforeGuard&&$('cancel').disabled,'unconfirmed authentication cannot send cancellation');
 authConfirmed=true;api=async(path)=>{if(path==='cancel')throw Error('timeout');if(path.startsWith('events'))return {events:[]};return {...state,current:{id:'known-task',state:'searching'}};};
 await $('cancel').onclick();assert($('cancelStatus').textContent.includes('取消结果未确认')&&$('cancelStatus').textContent.includes('急停'),'failed cancellation shows unknown outcome and emergency stop');
 // A negative lookup can race a delayed POST that has not yet arrived.
 // Keep the original ID locked until a positive, bound receipt is observed.
 unresolvedRequest='delayed-request';sessionStorage.setItem('robotPendingRequest',unresolvedRequest);
 requestId='delayed-request';mapRequestId='map-original';let lookup={accepted:false};
 state.current=null;api=async path=>path.startsWith('requests/status')?lookup:path.startsWith('events')?{events:[]}:state;
 await $('resolveSubmission').onclick();
 assert(unresolvedRequest==='delayed-request'&&browserStore.robotPendingRequest==='delayed-request'&&requestId==='delayed-request'&&mapRequestId==='map-original','negative lookup must not allow a new request ID before delayed POST arrives');
 assert($('submissionStatus').textContent.includes('迟到')&&$('submissionStatus').textContent.includes('不要重复启动'),'negative lookup explains uncertainty');
 lookup={accepted:true,task_id:''};await $('resolveSubmission').onclick();
 assert(unresolvedRequest==='delayed-request','malformed positive receipt must not release original request');
 lookup={request_id:'different-request',accepted:true,revoked:false,task_id:'late-task'};await $('resolveSubmission').onclick();
 assert(unresolvedRequest==='delayed-request','other request receipt is rejected');
 lookup={request_id:'delayed-request',accepted:true,revoked:false,task_id:'late-task'};await $('resolveSubmission').onclick();
 assert(unresolvedRequest==='delayed-request'&&$('submissionStatus').textContent.includes('无法核对'),'receipt alone cannot release without fresh matching task status');
 state.current={id:'late-task',state:'searching'};await $('resolveSubmission').onclick();
 assert(unresolvedRequest===''&&browserStore.robotPendingRequest===undefined&&$('submissionStatus').textContent.includes('不是停车确认'),'matched accepted task resolves only duplicate barrier');
 $('ready').checked=true;buttons();assert($('start').disabled,'accepted active task still blocks motion submission');
 function holdRequest(){unresolvedRequest='request-to-revoke';sessionStorage.setItem('robotPendingRequest',unresolvedRequest);requestId=unresolvedRequest;mapRequestId='unrelated';showSubmission();}
 holdRequest();assert(!$('submissionStorageNote').hidden&&$('submissionStatus').textContent.includes('本标签页'),'pending request clearly identifies tab-local scope');let calls=[];let revokeResult=null;
 api=async(path,body)=>{if(path==='requests/revoke'){calls.push(body);if(revokeResult instanceof Error)throw revokeResult;return revokeResult;}if(path.startsWith('events'))return {events:[]};return state;};
 confirmationAnswer=false;await $('revokeSubmission').onclick();assert(calls.length===0&&unresolvedRequest==='request-to-revoke','declined confirmation cannot send a revoke');confirmationAnswer=true;
 for(const bad of [null,{}, {request_id:'other',revoked:true,accepted:false,task_id:null},{request_id:'request-to-revoke',revoked:true,accepted:false},{request_id:'request-to-revoke',revoked:true,accepted:true,task_id:null},{request_id:'request-to-revoke',revoked:true,accepted:false,task_id:'task' },new Error('timeout')]){
  revokeResult=bad;await $('revokeSubmission').onclick();assert(unresolvedRequest==='request-to-revoke'&&browserStore.robotPendingRequest==='request-to-revoke','bad revoke response preserves original ID');
 }
 revokeResult={request_id:'request-to-revoke',revoked:false,accepted:true,task_id:'late-task'};state.current=null;await $('revokeSubmission').onclick();
 assert(unresolvedRequest==='request-to-revoke'&&$('submissionStatus').textContent.includes('无法核对'),'accepted receipt without fresh matching task stays locked');
 state.current={id:'late-task',state:'searching'};await $('revokeSubmission').onclick();
 assert(unresolvedRequest===''&&$('submissionStatus').textContent.includes('不是停车确认'),'accepted receipt resolves only with matching current task');
 $('ready').checked=true;buttons();assert($('start').disabled&&!$('cancel').disabled,'active accepted task allows cancellation but prevents new task');
 holdRequest();revokeResult={request_id:'request-to-revoke',revoked:true,accepted:false,task_id:null};state.current=null;
 await $('revokeSubmission').onclick();assert(unresolvedRequest===''&&browserStore.robotPendingRequest===undefined&&requestId===null&&mapRequestId==='unrelated','only exact durable revoke clears matching request ID');
 assert($('submissionStatus').textContent.includes('不是车辆停车确认')&&!$('ready').checked&&$('submissionStorageNote').hidden,'revoke cannot assert stopped or preserve confirmation');
 assert(calls.every(x=>x.request_id==='request-to-revoke'&&Object.keys(x).length===1),'revoke sends exact request only');
 print('UI state checks passed; mocked DOM/network only');
}
checks().catch(e=>{printerr(e.stack);imports.system.exit(1);});
