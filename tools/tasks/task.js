let token=new URLSearchParams(location.hash.slice(1)).get('token')||sessionStorage.getItem('robotToken')||'';
if(token)sessionStorage.setItem('robotToken',token);history.replaceState(null,'',location.pathname);
const $=id=>document.getElementById(id);let current=null,sequence=0,pending=false,requestId=null,imageUrl=null,eventRows=[],canRecover=false;
let maintenanceRequired=false,maintenanceMessage='',taskStateStale=false,connected=false,lastStatusAt=0,statusSerial=0,acceptedStatusSerial=0,serviceInstance=null,confirmationGeneration=0,eventFetchPending=false,ownershipBlocking=false,ownershipTaskId=null,preparationActive=false,authConfirmed=false,cancelPending=false;
function statusFresh(){const age=performance.now()-lastStatusAt;return connected&&age>=0&&age<5000;}
function invalidateConfirmation(){ confirmationGeneration++;$('ready').checked=false;voiceIntent=null;$('voiceConfirm').disabled=true; }

// Display-side invalidation only; server preflight remains authoritative.
let runtimeObservation=null,runtimeSerial=0,runtimeObservedAt=null;
function runtimeFresh(){const age=performance.now()-runtimeObservedAt;return runtimeObservation!==null&&runtimeObservedAt!==null&&age>=0&&age<10000;}
function runtimeObservationKey(d){if(!d||typeof d.mode!=='string'||typeof d.state!=='string'||!d.components||typeof d.components!=='object'||Array.isArray(d.components)||!Array.isArray(d.external_processes))throw Error('运行状态格式无效');const parts=Object.entries(d.components).sort(([a],[b])=>a.localeCompare(b)).map(([name,c])=>{if(!c||typeof c.running!=='boolean'||!Number.isInteger(c.pid)||c.pid<=0||!Number.isFinite(c.started_unix_s))throw Error('组件身份不可确认');return [name,c.pid,c.started_unix_s,c.running];});const external=d.external_processes.map(c=>{if(!c||typeof c.name!=='string'||!Number.isInteger(c.pid)||c.pid<=0)throw Error('外部进程身份不可确认');return [c.name,c.pid];}).sort((a,b)=>JSON.stringify(a).localeCompare(JSON.stringify(b)));return JSON.stringify([d.mode,d.state,parts,external]);}
function observeRuntime(d){const key=runtimeObservationKey(d);if(key!==runtimeObservation||!runtimeFresh()){invalidateConfirmation();runtimeObservation=key;}runtimeObservedAt=performance.now();return key;}
function forgetRuntime(){runtimeObservation=null;runtimeObservedAt=null;invalidateConfirmation();}

$('preview').href='http://'+location.hostname+':8082';
async function api(path,body,timeout=15000){let r=await fetch('/api/v1/'+path,{method:body?'POST':'GET',headers:{'Authorization':'Bearer '+token,...(body?{'Content-Type':'application/json'}:{})},body:body?JSON.stringify(body):undefined,signal:AbortSignal.timeout(timeout)});if(r.status===401)authConfirmed=false;else if(token)authConfirmed=true;let d=await r.json();if(!r.ok){let e=Error(d.error||r.status);e.status=r.status;throw e;}return d;}
let unresolvedRequest=sessionStorage.getItem('robotPendingRequest')||'',submissionRecoveryPending=false;
function showSubmission(){for(const id of ['resolveSubmission','revokeSubmission']){$(id).hidden=!unresolvedRequest;$(id).disabled=submissionRecoveryPending;}$('submissionStorageNote').hidden=!unresolvedRequest; $('submissionStatus').textContent=unresolvedRequest?'提交结果尚未确认，原请求编号已保留在本标签页；请核对现场停车与服务端记录，不要重复启动。':''; }
function acceptedRequestMessage(d,expected){return d?.request_id===expected&&d.accepted===true&&d.revoked===false&&typeof d.task_id==='string'&&d.task_id.trim()!==''&&d.task_id.length<=128?'服务已接收原请求，任务编号：'+d.task_id+'；请查看该任务，必要时请求取消，并确认车辆停稳。':null;}
async function reconcileAcceptedRequest(d,expected){
 const message=acceptedRequestMessage(d,expected);if(!message)return false;
 $('ready').checked=false;await refresh();
 if(unresolvedRequest!==expected)return true;
 if(!statusFresh()||taskStateStale||maintenanceRequired||current?.id!==d.task_id){$('submissionStatus').textContent=message+'当前任务状态无法核对，原请求编号继续保留。';return true;}
 if(requestId===expected)requestId=null;if(mapRequestId===expected)mapRequestId=null;
 unresolvedRequest='';sessionStorage.removeItem('robotPendingRequest');showSubmission();
 $('submissionStatus').textContent=message+'这不是停车确认；开始新任务仍需检查任务状态、所有权和现场停车。';return true;
}
async function submitTask(payload){if(typeof payload?.request_id!=='string'||!payload.request_id)throw Error('请求编号无效');if(unresolvedRequest&&unresolvedRequest!==payload.request_id)throw Error('已有结果未知的请求，请先核对原请求，不要重复启动');unresolvedRequest=payload.request_id;sessionStorage.setItem('robotPendingRequest',unresolvedRequest);showSubmission();let r=await api('tasks',payload,60000);if(unresolvedRequest!==payload.request_id)throw Error('请求状态已发生变化，回执不能用于自动启动或确认停车');if(typeof r?.id!=='string'||!r.id.trim()||r.id.length>128)throw Error('任务回执无有效编号，结果未知；请核对现场停车与服务端记录');unresolvedRequest='';sessionStorage.removeItem('robotPendingRequest');showSubmission();return r;}
$('resolveSubmission').onclick=async()=>{
 if(!unresolvedRequest||submissionRecoveryPending)return;const expected=unresolvedRequest;submissionRecoveryPending=true;showSubmission();
 try{let d=await api('requests/status?id='+encodeURIComponent(expected),null,60000);if(unresolvedRequest!==expected)return;
  if(!await reconcileAcceptedRequest(d,expected))$('submissionStatus').textContent='仍无法确认原请求是否会迟到或已经启动；继续保留原编号，不要重复启动。请现场确认停车并检查服务端任务记录。';
 }catch(e){if(unresolvedRequest===expected)$('submissionStatus').textContent='仍无法确认：'+e.message+'。不要重复启动任务，请现场确认停车并检查服务端记录。';}
 finally{submissionRecoveryPending=false;$('resolveSubmission').disabled=false;$('revokeSubmission').disabled=false;buttons();}
};
$('revokeSubmission').onclick=async()=>{
 if(!unresolvedRequest||submissionRecoveryPending)return;
 if(!confirm('只撤销尚未接收的原请求，防止迟到后执行；这不是取消已启动任务，也不是停车确认。继续吗？'))return;
 const expected=unresolvedRequest;submissionRecoveryPending=true;showSubmission();
 try{const d=await api('requests/revoke',{request_id:expected},60000);if(unresolvedRequest!==expected)return;
  if(d?.request_id===expected&&d.revoked===true&&d.accepted===false&&d.task_id===null){
   if(requestId===expected)requestId=null;if(mapRequestId===expected)mapRequestId=null;
   unresolvedRequest='';sessionStorage.removeItem('robotPendingRequest');showSubmission();$('ready').checked=false;
   $('submissionStatus').textContent='原请求已撤销，迟到的同一请求不会启动；这不是车辆停车确认。请检查现场与任务状态后再操作。';
  }else if(!await reconcileAcceptedRequest(d,expected))$('submissionStatus').textContent='撤销结果无法确认；原请求编号继续保留，请勿重复启动，现场确认停车。';
 }catch(e){if(unresolvedRequest===expected)$('submissionStatus').textContent='撤销结果无法确认：'+e.message+'；原请求编号继续保留，请勿重复启动，现场确认停车。';}
 finally{submissionRecoveryPending=false;$('resolveSubmission').disabled=false;$('revokeSubmission').disabled=false;buttons();}
};
showSubmission();
function knownTaskId(){return typeof current?.id==='string'&&current.id.trim()!=='';}
function canRequestCancel(){let active=current&&!['finished','interrupted'].includes(current.state);return !!token&&authConfirmed&&knownTaskId()&&!cancelPending&&(active||!statusFresh()||taskStateStale);}
function buttons(){let active=current&&!['finished','interrupted'].includes(current.state);let offline=!statusFresh();let stopUnknown=!!current&&current.state==='finished'&&current?.result?.stopped_verified!==true&&!current?.operator_stop_ack;let ownerNeedsAck=ownershipBlocking&&current?.state==='finished'&&ownershipTaskId===current?.id&&!current?.operator_stop_ack;let blocked=maintenanceRequired||offline||!!unresolvedRequest||current?.state==='interrupted'||stopUnknown||ownershipBlocking||preparationActive;$('switchMode').disabled=pending||active||blocked;$('selectMap').disabled=pending||active||blocked;$('modeCheck').disabled=maintenanceRequired||offline||pending||active||preparationActive;$('check').disabled=maintenanceRequired||offline||pending||active||preparationActive;$('ack').hidden=!(current?.state==='interrupted'||stopUnknown||ownerNeedsAck);$('ready').disabled=!runtimeFresh();$('start').disabled=pending||active||blocked||!runtimeFresh()||!$('ready').checked;$('cancel').disabled=!canRequestCancel();$('cancelPrepare').disabled=false;$('ack').disabled=maintenanceRequired||offline||pending||preparationActive;$('mapstart').disabled=$('start').disabled;let recoverable=canRecover;$('useMap').disabled=pending||active||blocked||current?.task!=='map_room'||!current?.result?.saved||!current?.result?.stopped_verified;$('resume').disabled=$('start').disabled||!recoverable;$('returnHome').disabled=$('resume').disabled;}
let voiceIntent=null,voiceTime=0,mapRequestId=null,voiceTaskId=null;
async function refreshSpeech(){try{const d=await api('voice/info'),s=d.speech_output;$('speechStatus').textContent=!s?'播报状态不可用':!s.enabled?'语音播报未启用':s.error?'语音播报异常：'+s.error+'（'+(s.error_code||'未知')+'）':!s.worker_running?'播报服务未运行':'任务播报已启用，状态：'+({idle:'空闲',synthesizing:'合成中',playing:'播放中',cooldown:'播放后冷却'}[s.phase]||'未知')+'；声音仍需现场确认。';}catch(e){$('speechStatus').textContent='播报状态不可用：'+e.message;}}
refreshSpeech();setInterval(refreshSpeech,10000);
$('listen').onclick=async()=>{const generation=confirmationGeneration,recordingTaskId=current?.id;voiceIntent=null;$('voiceConfirm').disabled=true;$('listen').disabled=true;$('transcript').textContent='正在录音6秒，请说一个任务，随后等待识别…';try{let d=await api('voice/listen',{},28000);if(generation!==confirmationGeneration||!statusFresh()){ $('transcript').textContent='录音期间连接或任务发生变化，请重新确认状态后录音；未提交任务';return;}voiceIntent=d.intent;voiceTime=performance.now();voiceTaskId=recordingTaskId;$('transcript').textContent='识别：'+(d.text||'未听到有效文字')+'；'+d.intent.message;$('voiceConfirm').disabled=d.intent.action==='unknown';}catch(e){$('transcript').textContent='语音失败：'+e.message;}finally{$('listen').disabled=false;}};
function voiceIntentFresh(){const age=performance.now()-voiceTime;return Number.isFinite(age)&&age>=0&&age<30000;}
function taskStatusText(task,stale){return maintenanceRequired?(maintenanceMessage||'任务记录需要维护'):stale?'任务状态暂未更新，请查看现场与日志':(task?.message||'空闲：尚未启动任务');}
$('voiceConfirm').onclick=async()=>{if(!voiceIntent)return;if(!voiceIntentFresh()){$('transcript').textContent='指令已过期，请重新录音';$('voiceConfirm').disabled=true;return;}if(!statusFresh()){ $('transcript').textContent='当前连接状态未确认，请等待状态恢复后重新录音';invalidateConfirmation();return;}const confirmedGeneration=confirmationGeneration;let confirmedIntent=voiceIntent;let confirmedTaskId=voiceTaskId;let action=confirmedIntent.action;if(action==='map_room'){await refresh();if(confirmedGeneration!==confirmationGeneration||!voiceIntentFresh()||$('mapstart').disabled){$('error').textContent='请先确认现场条件并结束当前任务';return;}$('mapstart').click();}else if(action==='find_bottle'||action==='find_object'){await refresh();if(confirmedGeneration!==confirmationGeneration||!voiceIntentFresh()||$('start').disabled){$('error').textContent='请先确认现场条件、定位和设备就绪，且没有活动任务';return;}$('target').value=confirmedIntent.target||'bottle';$('start').click();}else if(action==='cancel'){await refresh();if(current?.id!==confirmedTaskId){$('error').textContent='当前任务已变化，请重新确认要取消的任务';return;}if($('cancel').disabled){$('error').textContent='没有可取消的网页任务或连接异常';return;}$('cancel').click();}else if(action==='status'){await refresh();$('transcript').textContent=!statusFresh()?'状态未更新，无法确认任务进度或停车':taskStatusText(current,taskStateStale);}voiceIntent=null;$('voiceConfirm').disabled=true;};
$('mapstart').onclick=async()=>{if(!confirm('以当前停车点作为新起点建图，旧地图保留。整房模式请关门。管理器会关闭它启动的旧服务；其他终端的服务请先正常退出。是否开始？'))return;pending=true;buttons();mapRequestId=mapRequestId||('map-'+Date.now()+'-'+Math.random());try{await submitTask({task:'map_room',allow_motion:true,new_map_confirmed:true,request_id:mapRequestId,mapping:{mode:$('mapmode').value,forward:Number($('forward').value),left:Number($('left').value),right:Number($('right').value)}});mapRequestId=null;$('ready').checked=false;$('error').textContent='';}catch(e){$('error').textContent=e.message;}finally{pending=false;await refresh();}};
$('switchMode').onclick=async()=>{invalidateConfirmation();pending=true;buttons();$('switchMode').disabled=true;try{await api('runtime/mode',{mode:$('runtimeMode').value},180000);$('ready').checked=false;$('error').textContent='服务已请求启动，请检查就绪并核对RViz后再确认现场条件';}catch(e){$('error').textContent=e.message;}finally{pending=false;await runtimeRefresh();await refresh();buttons();}};
async function runtimeRefresh(){const serial=++runtimeSerial;try{let d=await api('runtime');if(serial!==runtimeSerial)return;observeRuntime(d);$('modeReadiness').textContent=d.readiness?.message||'请检查就绪';$('runtimeStatus').textContent='模式：'+d.mode+'\n'+Object.entries(d.components).map(([k,v])=>k+': '+(v.running?'运行中':'已退出 '+v.exit_code)).join('\n')+(d.external_processes.length?'\n其他终端进程：'+d.external_processes.map(x=>x.name+'('+x.pid+')').join(', '):'')+(d.error?'\n'+d.error:'')+'\n'+d.note+'\n'+(d.mode==='search'?'寻物模式保留导航和视觉；任务结束后仍运行。可切换到定位导航以关闭视觉，或切换待机停止本管理器的设备服务。':d.mode==='localization'?'定位导航运行，管理器启动的视觉已关闭。':d.mode==='mapping'?'建图模式：管理器启动的导航与视觉已释放。':'')+serviceVersionText(d.service_identity);}catch(e){if(serial!==runtimeSerial)return;forgetRuntime();$('runtimeStatus').textContent=e.message;}finally{buttons();}}
(async function runtimePoll(){await runtimeRefresh();setTimeout(runtimePoll,3000)})();
$('useMap').onclick=async()=>{if(!current||!confirm('小车是否仍保持本轮结束时的位置和朝向？只在未搬动时确认；将加载本轮地图并启动暂停定位。'))return;invalidateConfirmation();pending=true;buttons();try{let d=await api('environment/use-completed-map',{task_id:current.id,same_pose_confirmed:true},60000);$('error').textContent=d.message;$('ready').checked=false;}catch(e){$('error').textContent=e.message;}finally{pending=false;await refresh();}};
$('ready').onchange=buttons;
$('modeCheck').onclick=async()=>{pending=true;buttons();try{$('modeReadiness').textContent='正在读取设备数据，不会行驶…';let d=await api('runtime/check',{});if(d.ready!==true)invalidateConfirmation();showTiming(d);try{showSensorHealth((await api('world')).sensor_health);}catch(_){}$('readiness').textContent=d.ready?'当前模式检查通过，请核对RViz':d.issues.join('\n');}catch(e){invalidateConfirmation();$('readiness').textContent=e.message;}finally{pending=false;await runtimeRefresh();buttons();}};
$('exportReport').onclick=async()=>{try{let d=await api('diagnostic-report');let u=URL.createObjectURL(new Blob([JSON.stringify(d,null,2)],{type:'application/json'}));let a=document.createElement('a');a.href=u;a.download='robot-diagnostic-'+new Date().toISOString().replaceAll(':','-')+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(u),1000);}catch(e){$('error').textContent=e.message;}};
$('check').onclick=async()=>{pending=true;buttons();try{$('readiness').textContent='正在检查（不行驶）…';let d=await api('preflight',{task:'find_bottle'});if(d.ready!==true)invalidateConfirmation();showTiming(d);try{showSensorHealth((await api('world')).sensor_health);}catch(_){}$('readiness').textContent=d.ready?'设备数据就绪；启动任务时仍会重新检查':d.issues.join('\n');}catch(e){invalidateConfirmation();$('readiness').textContent=e.message;}finally{pending=false;buttons();}};
async function recover(task){if(!current||!confirm('确认当前地图与激光对齐、现场可看护？沿用上次出发点，重新检查安全门控；不会清除底盘故障。'))return;pending=true;buttons();try{await submitTask({task,allow_motion:true,recovery_confirmed:true,parent_task_id:current.id,request_id:task+'-'+Date.now()});$('ready').checked=false;$('error').textContent='';}catch(e){$('error').textContent=e.message;}finally{pending=false;await refresh();}}
$('resume').onclick=()=>recover('resume_search');$('returnHome').onclick=()=>recover('return_home');
$('ack').onclick=async()=>{if(!current||!confirm('请确认小车已停稳，旧任务进程已退出，导航目标已结束且暂停状态已检查。此操作不会清除故障或把任务改为成功。'))return;try{await api('acknowledge-stop',{task_id:current.id,stopped_confirmed:true,handoff_inspected:true});await refresh();}catch(e){$('error').textContent=e.message;}};
$('start').onclick=async()=>{pending=true;buttons();requestId=requestId||globalThis.crypto?.randomUUID?.()||Date.now()+'-'+Math.random();try{await submitTask({task:'find_object',target:$('target').value,allow_motion:true,request_id:requestId});requestId=null;$('ready').checked=false;$('error').textContent='';}catch(e){$('error').textContent=e.message;}finally{pending=false;await refresh();}};
$('cancel').onclick=async()=>{if(!canRequestCancel())return;const taskId=current.id;cancelPending=true;buttons();$('cancelStatus').textContent='正在请求取消任务；是否停稳未知，紧急时请现场急停。';try{let receipt=await api('cancel',{task_id:taskId},5000);if(receipt?.id!==taskId)$('cancelStatus').textContent='取消回执与任务不匹配，结果未知；请现场确认，紧急时立即急停。';else if(['finished','interrupted'].includes(receipt.state))$('cancelStatus').textContent='任务 '+taskId+' 已结束或中断；是否停稳仍需现场确认，紧急时立即急停。';else if(receipt.cancel_requested===true)$('cancelStatus').textContent='已请求取消任务 '+taskId+'；不能据此确认停稳，请现场确认，紧急时立即急停。';else $('cancelStatus').textContent='取消请求结果未确认；请现场确认，紧急时立即急停，可稍后重试。';}catch(e){$('cancelStatus').textContent='取消结果未确认：'+e.message+'；请现场确认，紧急时立即急停，可稍后重试。';}finally{cancelPending=false;buttons();await refresh();}};
$('cancelPrepare').onclick=async()=>{try{let d=await api('preparation/cancel',{});$('error').textContent=(d.task_preparation_cancel_requested||d.runtime_preparation_cancel_requested)?'已请求取消准备，请等待组件状态更新；这不是停车确认。':'当前没有可取消的准备过程；如任务已启动，请取消任务并确认停车。';}catch(e){$('error').textContent=e.message;}};
function showPhotoCrop(image,box){
 $('photoDetail').hidden=true;
 if(!Array.isArray(box)||box.length!==4||!box.every(Number.isFinite))return;
 let [x1,y1,x2,y2]=box,w=image.naturalWidth,h=image.naturalHeight;
 if(x2<=x1||y2<=y1||x2<=0||y2<=0||x1>=w||y1>=h)return;
 let pad=Math.max(12,(x2-x1)*.75,(y2-y1)*.75);
 let left=Math.max(0,Math.floor(x1-pad)),top=Math.max(0,Math.floor(y1-pad));
 let right=Math.min(w,Math.ceil(x2+pad)),bottom=Math.min(h,Math.ceil(y2+pad));
 let cw=right-left,ch=bottom-top;if(cw<=0||ch<=0)return;
 let scale=Math.min(4,500/Math.max(cw,ch)),canvas=$('photoCrop');
 canvas.width=Math.max(1,Math.round(cw*scale));canvas.height=Math.max(1,Math.round(ch*scale));
 canvas.getContext('2d').drawImage(image,left,top,cw,ch,0,0,canvas.width,canvas.height);
 $('photoDetail').hidden=false;
}
$('photo').onclick=async()=>{try{
 let taskId=current?.id,box=current?.result?.photo?.target?.box_xyxy;
 let r=await fetch('/api/v1/photo',{headers:{Authorization:'Bearer '+token}});if(!r.ok)throw Error('本轮尚无可用照片');
 let blob=await r.blob();if(current?.id!==taskId)throw Error('任务已变化，请重新查看照片');
 if(imageUrl)URL.revokeObjectURL(imageUrl);imageUrl=URL.createObjectURL(blob);
 $('photoDetail').hidden=true;let img=$('image');
 img.onload=()=>{if(current?.id===taskId)showPhotoCrop(img,box);};img.src=imageUrl;img.hidden=false;
 }catch(e){$('photoDetail').hidden=true;$('error').textContent=e.message;}};
async function refresh(){
 const serial=++statusSerial;
 try{
  const d=await api('status');
  if(serial<acceptedStatusSerial)return;
  if(!Number.isInteger(d.last_sequence)||!(d.current===null||(typeof d.current==='object'&&!Array.isArray(d.current)&&typeof d.current.id==='string'&&typeof d.current.state==='string')))throw Error('任务状态格式无效');
  acceptedStatusSerial=serial;
  const instanceChanged=serviceInstance!==null&&d.service_instance_id!==serviceInstance;
  const taskChanged=current?.id!==d.current?.id;
  const newPreparation=!!d.preparation;
  if(newPreparation!==preparationActive)invalidateConfirmation();
  preparationActive=newPreparation;
  if(instanceChanged||!statusFresh()){invalidateConfirmation();}
  if(instanceChanged||d.last_sequence<sequence){sequence=0;eventRows=[];}
  serviceInstance=d.service_instance_id||null;
  maintenanceRequired=d.maintenance_required===true;maintenanceMessage=d.recovery_error?.message||'';if(maintenanceRequired)invalidateConfirmation();
  connected=true;lastStatusAt=performance.now();taskStateStale=d.status_stale===true;
  $('connectionStatus').textContent='服务已连接 · '+new Date().toLocaleTimeString()+(instanceChanged?'；服务已重启，请重新核对现场条件':'');
  if(taskChanged){
   invalidateConfirmation();$('image').hidden=true;$('photoDetail').hidden=true;
   if(imageUrl){URL.revokeObjectURL(imageUrl);imageUrl=null;}
  }
  current=d.current;renderTaskSummary(maintenanceRequired?null:current?.summary);if(maintenanceRequired)$('nextStep').textContent='维护中：请现场确认车辆停车，并检查任务记录及运动所有权；不要依据旧结果启动新任务。';canRecover=d.recoverable===true;ownershipBlocking=!!d.motion_ownership&&d.motion_ownership.state!=='free';ownershipTaskId=d.motion_ownership?.record?.task_id??null;
  $('message').textContent=maintenanceRequired?taskStatusText(current,taskStateStale):preparationActive?'任务正在准备；尚不能认定已启动或停车。':taskStatusText(current,taskStateStale);
  $('state').textContent=maintenanceRequired?'任务记录维护中；停车状态需现场核对':preparationActive?'任务准备中'+(d.preparation.cancel_requested?'；已请求取消':''):(current?'任务 '+current.id+' · '+current.state:'请先准备所需模式并核对定位')+(ownershipBlocking?'；运动所有权尚未释放':'');
  const recognition=current?.recognition_progress;
  const recognitionReasons={TARGET_FIRST_FRAME:'已看到一帧，等待第二帧',TARGET_TWO_FRAMES_CONFIRMED:'两帧已确认',ALREADY_CONFIRMED:'两帧已确认',FRAME_STALE:'图像已过期',DUPLICATE_FRAME:'重复图像不计数',OUT_OF_ORDER_FRAME:'图像顺序异常',WINDOW_EXPIRED:'等待第二帧超时',INVALID_BOX:'目标框无效',NO_QUALIFYING_DETECTION:'目标未达到检测门槛',WRONG_TARGET_CLASS:'当前画面没有目标类别',STREAM_INVALID:'识别数据无效',STREAM_STALE:'识别数据中断'};
  $('recognitionProgress').textContent=!maintenanceRequired&&!taskStateStale&&recognition?.task_id===current?.id&&Number.isInteger(recognition?.candidate_frames)?'本轮目标识别：'+recognition.candidate_frames+'/2 帧'+(recognitionReasons[recognition.reason]?'；'+recognitionReasons[recognition.reason]:'')+'（实时进度，非最终结果）':'';
  $('result').textContent=maintenanceRequired?'任务记录未确认，旧结果暂不展示；停车状态未知，请现场核对。':current?.result?JSON.stringify({结果:current.outcome?.message,目标确认:current.result.capabilities_result?.target_confirmed,深度可用:current.result.capabilities_result?.depth_available,地图坐标确认:current.result.capabilities_result?.map_position_confirmed,坐标不可用原因:current.result.photo?.position_unavailable_reason,照片已保存:current.result.capabilities_result?.photo_saved,已返航:current.result.returned,停止已确认:current.result.stopped_verified,轮速停车证据:current.result.wheel_stop_evidence||current.result.mapping_result?.wheel_stop_evidence,监督器暂停证据:current.result.supervisor_pause_evidence,建图交接证据:current.result.mapping_result?.handoff_evidence,照片:current.result.photo?.saved,地图:current.result.map_prefix,建图完整:current.result.mapping_complete,观察覆盖说明:current.result.observation_summary?.note,轮速故障证据:current.result.wheel_fault_evidence?.path,照片诊断:current.result.capture_warning,故障类别:current.summary?.failure?.code||current.result.failure?.code,底盘故障:current.result.base_fault_evidence?.name,导航终止状态:current.result.navigation_result?.status,清理异常:current.result.cleanup_errors,处理建议:current.summary?.next_step||current.result.failure?.message,原始错误:current.summary?.raw_error||current.result.error},null,2):'本轮尚无最终结果';
  buttons();
  // Do not let slow history requests block the independent status heartbeat.
  refreshEvents(serviceInstance);

 }catch(e){
  if(serial<acceptedStatusSerial)return;
  acceptedStatusSerial=serial;connected=false;invalidateConfirmation();
  $('connectionStatus').textContent='连接中断：页面保留的是旧状态，不能据此确认车辆已停车';
  $('recognitionProgress').textContent='';
  $('error').textContent='连接异常：'+e.message;buttons();
 }
}
async function refreshEvents(instance){
 if(eventFetchPending)return;
 eventFetchPending=true;
 try{
  const e=await api('events?after='+sequence);
  if(instance!==serviceInstance||!statusFresh())return;
  if(!Array.isArray(e.events))throw Error('事件格式无效');
  const newer=e.events.filter(x=>Number.isInteger(x.sequence)&&x.sequence>sequence);
  if(newer.length){sequence=Math.max(sequence,...newer.map(x=>x.sequence));eventRows=eventRows.concat(newer).slice(-200);}
  $('events').textContent=eventRows.filter(x=>x.task_id===current?.id).slice(-20).map(x=>new Date(x.unix_s*1000).toLocaleTimeString()+' '+x.text).join('\n')||'暂无本轮事件，当前状态见上方；不代表任务成功或失败';
 }catch(e){if(instance===serviceInstance)$('events').textContent='事件记录暂不可用：'+e.message+'；当前任务状态见上方';}
 finally{eventFetchPending=false;}
}
// A hung request must not leave cached controls enabled indefinitely.
setInterval(()=>{if(runtimeObservation!==null&&!runtimeFresh()){forgetRuntime();$('runtimeStatus').textContent='运行模式状态超过10秒未更新，请等待恢复后重新核对；不能据此确认停车';buttons();}if(connected&&!statusFresh()){connected=false;invalidateConfirmation();$('recognitionProgress').textContent='';$('connectionStatus').textContent='状态超过5秒未更新，请等待连接恢复；不能据此确认停车';buttons();}},1000);
window.addEventListener('offline',()=>{connected=false;invalidateConfirmation();buttons();$('connectionStatus').textContent='浏览器离线；车辆是否停止需现场确认';});

function taskLiveText(value){if(!value)return '任务接收状态：暂不可用（并非故障结论）';const labels={state:'门控',scan:'雷达',wheels:'轮反馈',camera:'识别'};return '任务接收状态：'+Object.entries(labels).map(([key,label])=>label+' '+({recent:'近期有接收',stale:'已过期',unavailable:'无数据'}[value.streams?.[key]?.receipt_state]||'无数据')).join('；')+'。不代表定位准确或可运动';}
async function healthPoll(){try{let d=await api('system');$('systemStatus').textContent='可用内存 '+d.memory_available_mib+' MiB / '+d.memory_total_mib+' MiB；磁盘剩余 '+d.disk_free_gib+' GiB\n'+d.warnings.join('\n')+'\n'+resourceTrendText(d.trend);let w=await api('world');showSensorHealth(w.sensor_health);let p=current?.power||w.power||{};$('worldStatus').textContent='所选地图：'+(w.selected_environment.map_prefix||'沿用既有配置（请检查定位）')+'\n'+(w.observation_stale?'上次定位检查已过期，不能据此确认定位':'最近只读检查已更新；实车位置仍需RViz核对')+'\n'+taskLiveText(w.task_live_telemetry)+'\n'+(typeof p.voltage_v==='number'?'电机母线：'+p.voltage_v.toFixed(2)+' V；':'')+(p.message||'电机母线诊断未取得；不能判断电池余量');}catch(e){$('sensorHealth').textContent='无法取得最新检查证据，请勿使用旧显示判断就绪';$('systemStatus').textContent='系统状态暂不可用：'+e.message;$('worldStatus').textContent='地图与实时定位状态暂不可用，请勿依据此前显示确认就绪';}setTimeout(healthPoll,5000);}healthPoll();
function renderTaskSummary(s){$('taskChecks').replaceChildren();if(!s){$('nextStep').textContent='';return;}for(let item of s.checks){let row=document.createElement('p');row.textContent=item.name+'：'+item.status;$('taskChecks').append(row);}if(s.lifecycle?.operator_stop_ack){let ack=document.createElement('p');ack.textContent='人工停车确认：已记录（不替代自动停车验收）';$('taskChecks').append(ack);}$('nextStep').textContent=(s.mapping_finish_description?'探索结束原因：'+s.mapping_finish_description+'。 ':'')+(s.explanation?'情况说明：'+s.explanation+' ':'')+'下一步：'+s.next_step;}
async function historyRefresh(){try{let d=await api('history');let expanded=new Set([...$('history').querySelectorAll('details[open]')].map(x=>x.dataset.task));$('history').replaceChildren();for(let t of d.tasks){let detail=document.createElement('details'),title=document.createElement('summary'),body=document.createElement('pre');detail.dataset.task=t.id;detail.open=expanded.has(t.id);title.textContent=new Date(t.started_unix_s*1000).toLocaleString()+' · '+(t.message||t.state);body.textContent=JSON.stringify({任务:t.id,类型:t.task,目标:t.target,结果:t.summary,地图:t.result?.map_prefix,照片:t.result?.photo?.saved},null,2);detail.append(title,body);$('history').append(detail);}if(!d.tasks.length)$('history').textContent='暂无历史任务';}catch(e){$('history').textContent='历史记录暂不可用：'+e.message;}setTimeout(historyRefresh,10000);}historyRefresh();
(async function poll(){await refresh();setTimeout(poll,1000)})();

let mapRows=[],mapImageUrl=null;
async function loadMaps(){try{let d=await api('maps');let previous=$('maps').value;mapRows=d.maps;$('maps').replaceChildren(new Option('请选择地图',''));for(let m of mapRows){let label=new Date(m.saved_unix_s*1000).toLocaleString()+' · '+(m.favorite?'★ ':'')+(m.label||m.name)+' · '+(m.complete?'建图完整':'部分地图')+(m.available?'':' · 文件缺失');$('maps').add(new Option(label,m.id));}if(mapRows.some(m=>m.id===previous))$('maps').value=previous;showMap();}catch(e){$('mapMessage').textContent=e.message;}}
function showMap(){let m=mapRows.find(m=>m.id===$('maps').value);$('mapLabel').value=m?.label||'';$('mapNote').value=m?.note||'';$('mapFavorite').checked=m?.favorite===true;$('mapInfo').textContent=m?JSON.stringify({范围:m.mode==='room'?'整房':m.rectangle,已返航:m.returned,文件齐全:m.available,历史起点:m.start_pose,历史停车点:m.last_pose,说明:'历史位姿仅供参考；缩略图不含当前车辆位置'},null,2):'';$('poseConfirmed').checked=false;$('mapImage').hidden=true;for(let id of ['poseX','poseY','poseYaw'])$(id).value='';if(mapImageUrl){URL.revokeObjectURL(mapImageUrl);mapImageUrl=null;}}
$('maps').onchange=showMap;$('refreshMaps').onclick=loadMaps;
$('mapPreview').onclick=async()=>{try{if(!$('maps').value)throw Error('请先选择地图');let r=await fetch('/api/v1/maps/preview?id='+encodeURIComponent($('maps').value),{headers:{Authorization:'Bearer '+token}});if(!r.ok){let d=await r.json();throw Error(d.error);}if(mapImageUrl)URL.revokeObjectURL(mapImageUrl);mapImageUrl=URL.createObjectURL(await r.blob());$('mapImage').src=mapImageUrl;$('mapImage').hidden=false;}catch(e){$('mapMessage').textContent=e.message;}};
$('selectMap').onclick=async()=>{try{if(!['poseX','poseY','poseYaw'].every(id=>$(id).value!==''&&Number.isFinite(Number($(id).value))))throw Error('请填写当前位置的X、Y和朝向');if(!$('poseConfirmed').checked)throw Error('请确认定位初值');invalidateConfirmation();pending=true;buttons();let d=await api('environment/select-map',{map_id:$('maps').value,initial_pose:[Number($('poseX').value),Number($('poseY').value),Number($('poseYaw').value)*Math.PI/180],pose_confirmed:true},45000);$('mapMessage').textContent=d.message;$('ready').checked=false;$('readiness').textContent='地图已更换，需要重新启动定位并核对RViz';}catch(e){$('mapMessage').textContent=e.message;}finally{pending=false;buttons();}};
loadMaps();
(async function loadPolicy(){try{let d=await api('policy');let p=d.configuration.policy;let effective=d.configuration.effective_search;let chosen=$('target').value;$('target').replaceChildren();for(let [value,label] of Object.entries(p.search.supported_targets))$('target').add(new Option(label,value));$('target').value=Object.hasOwn(p.search.supported_targets,chosen)?chosen:p.search.default_target;$('policyInfo').textContent=JSON.stringify({可选目标:p.search.supported_targets,检测阈值:p.search.confirmation_confidence,识别模式:effective.mode,确认帧数:effective.required_frames,确认时间窗口秒:effective.confirmation_window_s,需要深度:effective.require_depth,需要居中:effective.require_centering,需要目标地图坐标:effective.require_target_map_position,搜索时间上限秒:p.search.max_seconds,返航预留秒:p.search.return_reserve_s,使用历史目标:p.search.use_historical_targets,开机自动运动:p.ownership.automatic_motion_on_boot,自动清故障:p.ownership.automatic_fault_clear,配置指纹:d.configuration.sha256,说明:d.note},null,2);}catch(e){$('policyInfo').textContent='配置读取失败：'+e.message;}})();
$('target').onchange=()=>{invalidateConfirmation();requestId=null;buttons();};
for(const id of ['mapmode','forward','left','right','runtimeMode'])$(id).onchange=()=>{invalidateConfirmation();buttons();};

$('saveMapLabel').onclick=async()=>{try{if(!$('maps').value)throw Error('请先选择地图');$('saveMapLabel').disabled=true;await api('maps/annotations',{map_id:$('maps').value,label:$('mapLabel').value,note:$('mapNote').value,favorite:$('mapFavorite').checked});await loadMaps();$('mapMessage').textContent='名称和备注已保存；地图文件、坐标与当前定位未改变。';}catch(e){$('mapMessage').textContent=e.message;}finally{$('saveMapLabel').disabled=false;}};
$('storageCheck').onclick=async()=>{$('storageCheck').disabled=true;try{let d=await api('storage');$('storageInfo').textContent=d.directories.map(r=>r.directory+'：'+r.allocated_mib+' MiB，'+r.files_counted+' 个文件'+(r.complete?'':'（统计不完整，仅为下限）')).join('\n')+'\n统计时间：'+new Date(d.checked_unix_s*1000).toLocaleString()+'\n'+d.note;}catch(e){$('storageInfo').textContent=e.message;}finally{$('storageCheck').disabled=false;}};

function showTiming(d){$('streamTiming').textContent='检查时间：'+new Date(d.checked_unix_s*1000).toLocaleString()+'\n'+JSON.stringify({门控检查时接收年龄:d.receipt_at_gate,数据:d.telemetry,TF诊断:d.tf_diagnostic},null,2)+'\n短窗口接收频率不代表传感器长期频率；消息时间到接收时间包含处理、排队、传输及钟差，不可单独当作网络延迟。';}

function showSensorHealth(h){
 if(!h){$('sensorHealth').textContent='当前服务没有设备观测摘要';return;}
 const labels={recent:'近期收到',stale:'检查证据已过期',unavailable:'没有可用证据'};
 const visionLabels={recent:'近期收到',stale:'该路接收已过期',unavailable:'没有可用接收证据'};
 const sourceLabels={recent:'时间戳近期',stale:'时间戳已过期',unavailable:'没有源时间戳',future_at_check:'检查时源时间戳超前'};
 let vision=h.vision||{};let lines=Object.values(h.streams||{}).map(r=>r.label+'：'+(labels[r.receipt_state]||'未知')+(r.receive_age_s!=null?'；距最后接收约'+r.receive_age_s.toFixed(1)+'秒':'')+'；'+(sourceLabels[r.source_state]||'未知'));
 if(vision.state==='recent'||vision.state==='stale'){let data=vision.state==='recent'?vision.streams:vision.last_sample;lines.push(vision.state==='recent'?'视觉细分：最近一次检查':'视觉细分：上次检查（已过期 '+vision.receive_age_s+' 秒）');for(const [key,label] of [['color','相机彩色'],['depth','相机深度'],['result','识别结果']]){let v=data?.[key]||{};lines.push(label+'：'+(visionLabels[v.receipt_state]||'未知')+(typeof v.receive_age_s==='number'?'；距最后接收至少'+v.receive_age_s.toFixed(1)+'秒':'')+'；检查窗口频率 '+(typeof v.rate_hz==='number'?v.rate_hz.toFixed(1)+' Hz':'未知'));}let r=data?.result||{};lines.push('检查窗口：有框 '+(r.frames_with_detections??'未知')+' 帧；有效深度 '+(r.frames_with_valid_depth??'未知')+' 帧；有框无有效深度 '+(r.frames_with_detections_but_no_depth??'未知')+' 帧');lines.push(...(vision.state==='recent'?(vision.messages||[]):(vision.messages_at_check||[])));if(vision.diagnostic_messages_omitted)lines.push('部分未知诊断内容未显示，请查看本机日志');if(vision.age_is_lower_bound)lines.push('接收年龄仅为估计下限，不证明采集新鲜；'+(vision.source_stamp_available?'已计入来源时间估计':'来源时间不可用，传输延迟未知'));if(vision.state==='stale')lines.push(vision.message);}
 else lines.push('视觉细分：'+(vision.message||'暂无记录'));
 $('sensorHealth').textContent=lines.join('\n')+'\n'+h.note;
}

function serviceVersionText(s){
 if(!s)return '\n服务版本证据：当前服务尚未提供';
 const messages={unchanged:'受监控文件与启动时一致',changed:'文件已修改，当前服务未自动重启；修改不能视为已部署',incomplete:'部分版本文件不可读，无法确认一致性'};
 return '\n服务实例：'+s.instance_id.slice(0,8)+'；'+(messages[s.comparison]||'版本状态未知')+'\n此信息仅对应任务网页服务，不证明底盘、导航或视觉已加载同版代码。';
}

$('configurationSources').onclick=async()=>{
 $('configurationSources').disabled=true;
 try{const d=await api('configuration/sources');$('configurationInfo').textContent=d.groups.map(g=>g.name+'：'+g.loading_note+'\n'+g.sources.map(f=>'  '+f.path+'\n  '+(f.read_error?'读取失败：'+f.read_error:'SHA256：'+f.sha256)).join('\n')).join('\n\n')+'\n'+d.note;}
 catch(e){$('configurationInfo').textContent='配置来源暂不可用：'+e.message;}
 finally{$('configurationSources').disabled=false;}
};

$('taskMetrics').onclick=async()=>{
 $('taskMetrics').disabled=true;
 try{const d=await api('task-metrics');$('taskMetricsInfo').textContent=JSON.stringify({终态记录数:d.terminal_records,活动任务未计入:d.active_excluded,中断记录:d.interrupted_records,按任务类型:d.by_task_type,按结果代码:d.by_outcome,返航事实:d.facts.returned,自动停车事实:d.facts.stopped_verified,说明:d.note,范围:'当前任务及最近20份可读取历史记录，按任务ID去重；不是全部历史'},null,2);}
 catch(e){$('taskMetricsInfo').textContent='统计暂不可用：'+e.message;}
 finally{$('taskMetrics').disabled=false;}
};

function resourceTrendText(t){
 if(!t?.samples?.length)return '暂无资源趋势样本';
 const rows=t.samples,first=rows[0],last=rows.at(-1);
 const displayMemory=x=>Number.isFinite(x)?x+' MiB':'未知';
 const temperatures=rows.map(x=>x.max_temperature_c).filter(Number.isFinite);
 const highest=temperatures.length?Math.max(...temperatures)+'℃':'未知';
 return '本服务资源样本：'+rows.length+'条；可用内存 '+displayMemory(first.memory_available_mib)+' → '+displayMemory(last.memory_available_mib)+'；最高记录温度 '+highest+'。'+t.note;
}
